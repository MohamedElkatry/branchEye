"""Forecast plan step 2b: data cleaning from canonical data, point in time. Flagged days are not used for training
(nor for the engine's own selection scoring), and are reported; the benchmark still scores every real day."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from engines.forecast import data_checks as dc
from engines.forecast.closures import BranchMeta

END = pd.Timestamp("2023-06-30")


@pytest.fixture(autouse=True)
def cleaning_on(monkeypatch):
    """Cleaning is off by default (it failed the accuracy bar); these tests check what it does when switched on."""
    monkeypatch.setattr(dc, "CLEANING", True)


def _frame(values: pd.Series, discount: pd.Series | None = None) -> pd.DataFrame:
    f = pd.DataFrame(
        {
            "value": values,
            "lines": 10.0,
            "positive_amount": values.clip(lower=0),
            "negative_amount": 0.0,
            "first_hour": np.nan,
            "last_hour": np.nan,
        },
        index=values.index,
    )
    if discount is not None:
        f["discount"] = discount
    return f


def _series(days: int = 140, seed: int = 0) -> pd.Series:
    idx = pd.date_range(end=END, periods=days, freq="D")
    rng = np.random.default_rng(seed)
    week = np.array([1.0, 0.9, 0.95, 1.0, 1.2, 1.5, 1.3])
    return pd.Series(1000 * week[idx.day_of_week] * rng.uniform(0.95, 1.05, days), index=idx)


def _classes(values: pd.Series, **kw) -> pd.Series:
    return dc.classify_days(_frame(values, **kw), END.date(), BranchMeta())


def test_a_spike_is_an_outlier_and_not_used_for_training():
    s = _series()
    spike = s.index[-20]
    s[spike] *= 3
    cls = _classes(s)
    assert cls[spike] == "outlier"
    assert spike not in dc.usable_values(_frame(s), cls).index


def test_a_drop_with_sales_is_an_outlier_too():
    s = _series()
    drop = s.index[-30]
    s[drop] *= 0.2
    assert _classes(s)[drop] == "outlier"


def test_ordinary_noise_is_not_flagged():
    cls = _classes(_series())
    assert (cls == "normal").all()


def test_days_before_a_lasting_level_shift_are_not_used_when_enough_history_follows():
    s = _series(200)
    shift = s.index[-80]
    s[s.index >= shift] *= 1.7  # a reopening after a renovation: sales 70% higher for 80 days
    cls = _classes(s)
    assert (cls[cls.index < shift] == "pre_shift").all()
    assert (cls[cls.index >= shift] == "normal").sum() >= 75


def test_a_recent_shift_with_too_little_history_after_it_changes_nothing():
    s = _series(200)
    s[s.index >= s.index[-30]] *= 1.7  # only 30 days after the shift: under 56, keep the history
    assert "pre_shift" not in set(_classes(s))


def test_flags_are_point_in_time():
    """The class of a day never depends on data after it (or after the as-of date)."""
    s = _series(160)
    day = s.index[100]
    s[day] *= 3
    a = dc.classify_days(_frame(s[s.index <= s.index[110]]), s.index[110].date(), BranchMeta())
    s2 = s.copy()
    s2[s2.index > s.index[110]] *= 5
    b = dc.classify_days(_frame(s2[s2.index <= s2.index[110]]), s2.index[110].date(), BranchMeta())
    assert a[day] == b[day] == "outlier"


def test_promotion_days_are_flagged_only_when_the_source_carries_discounts():
    s = _series()
    disc = pd.Series(0.02 * s.to_numpy(), index=s.index)
    promo = s.index[-15]
    disc[promo] = 0.4 * s[promo]
    assert _classes(s, discount=disc)[promo] == "promotion"
    assert "promotion" not in set(_classes(s))  # no discount data: nothing inferred


def test_cleaning_is_off_by_default_and_can_be_switched_off(monkeypatch):
    assert dc.cleaning_enabled({}) is False
    monkeypatch.setattr(dc, "CLEANING", False)
    s = _series()
    s[s.index[-20]] *= 3
    assert (_classes(s) == "normal").all()


@pytest.mark.parametrize("cls", ["outlier", "pre_shift", "promotion"])
def test_new_classes_are_counted_in_the_report(cls):
    assert cls in dc.DAY_CLASSES and cls not in dc.USABLE


def test_steady_growth_is_not_a_level_shift():
    """Sales doubling over six months (the coffee demo's trend) is growth, not a shift: no history is cut."""
    s = _series(200)
    s = s * np.linspace(1.0, 2.0, len(s))
    assert "pre_shift" not in set(_classes(s))


# ------------------------------------------------- code review (step 2b)
def _meta():
    return BranchMeta(opens_hour=8, closes_hour=20, data_until=END.date())


def test_a_lasting_drop_does_not_exclude_the_branch():
    s = _series(150)
    s[s.index >= s.index[-20]] *= 0.6  # e.g. Ramadan starts or a competitor opens
    check = dc.check_branch(_frame(s), END.date(), _meta())
    assert check.status != "excluded"


def test_flagged_days_are_reported_and_warned_about():
    s = _series()
    s[s.index[-1]] *= 3
    check = dc.check_branch(_frame(s), END.date(), BranchMeta())
    assert END.date() in check.checks.outlier_dates
    assert any("left out of training" in w for w in check.warnings)


def test_a_flagged_last_day_does_not_move_the_training_cutoff():
    s = _series()
    s[s.index[-1]] *= 3
    cls = dc.classify_days(_frame(s), END.date(), BranchMeta())
    assert dc.trained_cutoff(cls, END.date()) == END.date()


def test_discounts_from_sales_lines_reach_the_branch_frame():
    days = pd.date_range(end=END, periods=3)
    daily = pd.DataFrame({"business_date": days, "branch_id": "b", "net_sales": [100.0, 100.0, 100.0]})
    sales = pd.DataFrame(
        {"business_date": days.repeat(2), "branch_id": "b", "net_amount": 50.0, "discount": [0, 0, 0, 0, 30, 10]}
    )
    f = dc.branch_frame(daily, sales, "b")
    assert f["discount"].tolist() == [0.0, 0.0, 40.0]


def test_cleaning_parts_are_validated():
    assert dc.parse_cleaning_parts("outlier, shift") == ("outlier", "shift")
    with pytest.raises(ValueError, match="unknown"):
        dc.parse_cleaning_parts("outliers")


def test_cleaning_switch_reads_only_an_explicit_1():
    assert dc.cleaning_enabled({}) is False and dc.cleaning_enabled({"BE_FORECAST_CLEANING": "1"}) is True
