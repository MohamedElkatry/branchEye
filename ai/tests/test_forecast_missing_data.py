"""Forecast plan step 2: a missing day is unknown, never zero, and nothing is back-filled (CLAUDE.md rule 6)."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from engines.forecast.backtest import score_origins
from engines.forecast.baselines import InsufficientHistory, ModelError
from engines.forecast.candidates import regular_series
from engines.forecast.closures import BranchMeta
from engines.forecast.data_checks import classify_days, usable_values
from engines.forecast.models import STATISTICAL

CUT = pd.Timestamp("2023-06-30")


def _history(days: int = 120) -> pd.Series:  # unique, fixed values (the property test matches them exactly)
    idx = pd.date_range(end=CUT, periods=days, freq="D")
    return pd.Series(1000.0 + 10 * idx.day_of_week + np.arange(days), index=idx)


def _backtest_frame(h: pd.Series) -> pd.DataFrame:
    frame = pd.DataFrame(
        {"value": h, "lines": 5.0, "positive_amount": h, "negative_amount": 0.0, "first_hour": 8.0, "last_hour": 20.0}
    ).reindex(pd.date_range(h.index.min(), CUT))
    frame["lines"] = frame["lines"].fillna(0.0)
    return frame


def test_regular_series_never_back_fills_a_weekday_that_starts_late():
    """The first Monday of the window has no value: it is not filled from a LATER Monday."""
    h = _history()
    first_monday = h.index[h.index.day_of_week == 0][0]
    y = regular_series(h.drop(first_monday), [], CUT)
    assert first_monday not in y.index  # the series starts after it instead
    later = h[(h.index > first_monday) & (h.index.day_of_week == 0)]
    assert y.index.min() > first_monday and all(y[d] == later[d] for d in later.index if d in y.index)


def test_regular_series_starts_where_every_weekday_can_be_filled_from_the_past():
    h = _history()
    gap = h.index[:10]  # the first ten days are missing
    y = regular_series(h.drop(gap), [], CUT)
    assert y.index.min() == h.index[10]


def test_a_series_too_short_after_trimming_is_a_model_error():
    h = _history(120)
    sparse = h.drop(h.index[h.index.day_of_week == 2][:-1])  # Wednesdays only on the last week
    with pytest.raises(ModelError, match="fewer than 56 days"):
        regular_series(sparse, [], CUT)


@settings(max_examples=80, deadline=None)
@given(
    days=st.integers(min_value=60, max_value=400),
    max_days=st.sampled_from([84, 365]),
    missing=st.lists(st.integers(min_value=0, max_value=399), max_size=20, unique=True),
    closed=st.sets(st.integers(min_value=0, max_value=6), max_size=1),
)
def test_no_model_input_comes_from_a_later_date(days, max_days, missing, closed):
    """Property: every value of the regular series equals the same day's value, a 0 for a declared closed weekday,
    or an EARLIER same-weekday value: never anything from after that date."""
    h = _history(days)
    h = h.drop([h.index[i] for i in missing if i < days])
    h = h[~h.index.day_of_week.isin(list(closed))]
    try:
        y = regular_series(h, sorted(closed), CUT, max_days=max_days, min_days=56)
    except ModelError:
        return
    for d, v in y.items():
        if d.day_of_week in closed:
            assert v == 0.0
            continue
        allowed = h[(h.index <= d) & (h.index.day_of_week == d.day_of_week)]
        assert v in set(allowed.to_numpy())


def test_a_missing_day_is_never_a_usable_zero():
    """Only a confirmed genuine zero (declared open, source complete) is a usable 0; a missing day is not usable."""
    idx = pd.date_range("2023-01-01", periods=21, freq="D")
    frame = pd.DataFrame(
        {"value": 100.0, "lines": 5.0, "positive_amount": 100.0, "negative_amount": 0.0, "first_hour": 8.0}
        | {"last_hour": 20.0},
        index=idx,
    )
    frame.loc[idx[10], ["value", "lines", "positive_amount"]] = [np.nan, 0.0, 0.0]  # no data that day
    cls = classify_days(frame, idx[-1].date(), BranchMeta())
    assert cls[idx[10]] == "missing"
    assert idx[10] not in usable_values(frame, cls).index


# ---------------------------------------------------------------- code review (step 2)
def test_a_trimmed_series_must_still_meet_the_models_minimum():
    h = _history(120)
    mondays = h.index[h.index.day_of_week == 0][:15]  # no Monday known for the first 15 weeks
    with pytest.raises(ModelError, match="56"):
        regular_series(h.drop(mondays), [], CUT)


def test_the_filled_share_is_measured_on_the_series_the_model_trains_on():
    h = _history(200)
    mondays = list(h.index[h.index.day_of_week == 0][:20])
    late = [d for d in h.index[-60:] if d.day_of_week != 0][::4][:15]  # 15 spread gaps (25%) in the last 60 days
    with pytest.raises(ModelError, match="days the model trains on"):
        regular_series(h.drop(mondays + late), [], CUT)


def test_a_gap_at_the_window_start_takes_the_earlier_value_from_before_the_window():
    """Two years of history, ridge's 84-day window: the Tuesday at cutoff-83 is missing; the Tuesday a week before
    the window is usable, so it is a valid FORWARD fill and nothing is cut."""
    h = _history(730)
    start = CUT - pd.Timedelta(days=83)
    tuesday = next(d for d in pd.date_range(start, periods=7) if d.day_of_week == 1)
    y = regular_series(h.drop(tuesday), [], CUT, max_days=84)
    assert y.index.min() == start
    assert y[tuesday] == h[tuesday - pd.Timedelta(days=7)]


def test_regular_series_returns_a_series_for_ordinary_gappy_input():
    """The property test above skips inputs that raise ModelError; this pins that ordinary input still succeeds."""
    h = _history(150)
    y = regular_series(h.drop(h.index[[20, 55, 90, 130]]), [], CUT)
    assert len(y) == 150 and y.notna().all()


# ---------------------------------------------------------------- second review pass (step 2)
def test_too_little_regular_history_is_a_skip_not_a_failed_fold():
    """58 usable days, the first two of one weekday missing: the trimmed series is under 56 days. The model is
    skipped at that origin (like any short history), not counted as failed, which would disqualify it for good."""
    h = _history(60)
    first = h.index[0]
    h = h.drop([first, first + pd.Timedelta(days=7)])
    with pytest.raises(InsufficientHistory):
        regular_series(h, [], CUT)
    frame = _backtest_frame(h)
    errors = score_origins(frame, BranchMeta(), STATISTICAL[:1], [("selection", [CUT])], 14)
    assert errors.attrs["failed"] == []


def test_a_weekday_with_no_own_value_in_the_window_is_a_failed_fold():
    """900 days, no Monday in the last year: Mondays are not a year-long run of one old value (as v0.7.1)."""
    h = _history(900)
    h = h.drop(h.index[(h.index > CUT - pd.Timedelta(days=365)) & (h.index.day_of_week == 0)])
    with pytest.raises(ModelError, match="no usable value at all"):
        regular_series(h, [], CUT)
    short_gap = _history(200)
    mondays = short_gap.index[short_gap.index.day_of_week == 0][-5:-1]  # 4 Mondays in a row missing: filled
    y = regular_series(short_gap.drop(mondays), [], CUT)
    assert y[mondays[-1]] == short_gap[mondays[0] - pd.Timedelta(days=7)]


def test_a_long_gap_in_the_middle_never_cuts_the_history_before_it():
    """Five Fridays missing 40 days before the cutoff: they take the last earlier Friday (as in v0.7.1); the series
    keeps its full window instead of starting after the gap."""
    h = _history(365)
    fridays = h.index[(h.index.day_of_week == 4) & (h.index < CUT - pd.Timedelta(days=40))][-5:]
    y = regular_series(h.drop(fridays), [], CUT)
    assert len(y) == 365 and y[fridays[-1]] == h[fridays[0] - pd.Timedelta(days=7)]


def test_the_skip_path_is_really_reached_in_the_backtest():
    """The model is called (enough usable days), raises InsufficientHistory and is skipped: no rows, not failed,
    although actuals after the origin exist (so a fitted model WOULD have produced rows)."""
    h = _history(74)
    origin = CUT - pd.Timedelta(days=14)
    first = h.index[0]
    h = h.drop([first, first + pd.Timedelta(days=7)])
    known = h[h.index <= origin]
    assert len(known) >= STATISTICAL[0].min_history_days  # so forecast() is called
    with pytest.raises(InsufficientHistory):
        regular_series(known, [], origin)
    frame = _backtest_frame(h)
    errors = score_origins(frame, BranchMeta(), STATISTICAL[:1], [("selection", [origin])], 14)
    assert errors.attrs["failed"] == [] and errors.empty


# ---------------------------------------------------------------- fifth review pass (step 2)
def test_an_undeclared_never_traded_weekday_is_a_failed_fold_not_a_silent_skip():
    """Closed every Friday without declaring it: as in v0.7.1, the model fails there ('no usable value at all'); it
    is not skipped at every origin with a misleading 'too little history' reason."""
    h = _history(400)
    h = h[h.index.day_of_week != 4]
    with pytest.raises(ModelError, match="no usable value at all") as e:
        regular_series(h, [], CUT)
    assert not isinstance(e.value, InsufficientHistory)


def test_seeding_from_before_the_window_matches_a_full_history_fill():
    """The window is seeded with the last value per weekday before it: same output as filling the whole history."""
    h = _history(900)
    gaps = h.index[(h.index >= CUT - pd.Timedelta(days=370)) & (h.index <= CUT - pd.Timedelta(days=355))]
    y = regular_series(h.drop(gaps), [], CUT)
    start = CUT - pd.Timedelta(days=364)
    for d in pd.date_range(start, start + pd.Timedelta(days=6)):
        if d in gaps:
            prev = h[(h.index < d) & (h.index.day_of_week == d.day_of_week) & ~h.index.isin(gaps)].iloc[-1]
            assert y[d] == prev
