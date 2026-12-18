"""Step 4: the calendar in the models (engines/forecast/calendar_features.py, candidates.py).

The Ramadan proof uses a SYNTHETIC series with a known Ramadan and Eid effect: it shows the models can recover a
calendar effect, not that they do on real sales."""

from __future__ import annotations

from datetime import date

import numpy as np
import pandas as pd
import pytest

from data import calendar as cal
from engines.forecast import calendar_features as cf
from engines.forecast.backtest import score_origins
from engines.forecast.baselines import seasonal_naive
from engines.forecast.closures import BranchMeta
from engines.forecast.models import CANDIDATES

pytest.importorskip("statsmodels")


@pytest.fixture(autouse=True)
def _calendar_on(monkeypatch: pytest.MonkeyPatch) -> None:
    """The calendar is off by default (failed the accuracy bar); these tests check it when turned on."""
    monkeypatch.setattr(cf, "CALENDAR", True)


def test_off_by_default() -> None:
    assert cf.calendar_enabled({}) is False and cf.calendar_enabled({"BE_FORECAST_CALENDAR": "1"}) is True


SA = BranchMeta(country="SA", city="Riyadh", payday_day=27)
RAMADAN_2024 = (pd.Timestamp("2024-03-11"), pd.Timestamp("2024-04-09"))  # Umm al-Qura, 1445
EID_FITR_2024 = pd.Timestamp("2024-04-10")
RAMADAN_EFFECT, EID_EFFECT = 0.7, 1.6


def test_saudi_features() -> None:
    f = cf.features_for(SA, pd.Timestamp("2024-01-01"), pd.Timestamp("2024-12-31"), as_of=None)
    assert f is not None and list(f.columns) == list(cf.EVENT_COLUMNS)
    ramadan = f.index[f["ramadan"] == 1]
    assert (ramadan.min(), ramadan.max()) == RAMADAN_2024
    assert f.loc[EID_FITR_2024, "eid_1_3"] == 1 and f.loc[EID_FITR_2024 - pd.Timedelta(days=1), "eid_eve"] == 1
    assert f.loc["2024-09-23", "holiday"] == 1 and f.loc["2024-02-22", "holiday"] == 1  # National, Founding Day
    assert f.loc["2024-09-22", "pre_holiday"] == 1 and f.loc["2024-09-24", "post_holiday"] == 1
    assert f.loc["2024-06-15", "eid_eve"] == 1 and f.loc["2024-06-15", "holiday"] == 0  # Arafah = the Eid eve
    assert f.loc["2024-01-25", "payday"] == 1  # the 27th is a Saturday (weekend): moved back to Thursday the 25th
    assert f.loc[EID_FITR_2024, "holiday"] == 0  # Eid days are their own group, not a plain holiday


def test_other_countries_get_only_declared_holidays() -> None:
    us = BranchMeta(country="US", holidays=(date(2012, 7, 4),))
    f = cf.features_for(us, pd.Timestamp("2012-06-01"), pd.Timestamp("2012-12-31"), as_of=None)
    assert f is not None
    assert f.index[f["holiday"] == 1].tolist() == [pd.Timestamp("2012-07-04")]
    assert f[["ramadan", "payday", *cf.EID_GROUPS]].sum().sum() == 0  # no Hijri events, no payday in the US
    assert f.loc["2012-09-23", "holiday"] == 0  # Saudi National Day is not a US holiday


def test_no_calendar_without_country_or_when_off(monkeypatch: pytest.MonkeyPatch) -> None:
    assert cf.features_for(BranchMeta(), pd.Timestamp("2024-01-01"), pd.Timestamp("2024-02-01"), None) is None
    monkeypatch.setattr(cf, "CALENDAR", False)
    assert cf.features_for(SA, pd.Timestamp("2024-01-01"), pd.Timestamp("2024-02-01"), None) is None
    assert cf.config() is False


def test_override_announced_after_the_origin_is_not_used(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Leakage: a moon sighting moving Ramadan 1445 one day later, announced on 10 Mar 2024, must not change what an
    origin on 1 Mar 2024 sees; an origin on 10 Mar 2024 sees it."""
    path = tmp_path / "overrides.csv"
    path.write_text(
        "event,hijri_year,month_start,announced_at,source\nramadan,1445,2024-03-12,2024-03-10T18:00:00,test\n"
    )
    monkeypatch.setattr(cal, "OVERRIDES", path)
    window = (pd.Timestamp("2024-01-01"), pd.Timestamp("2024-03-20"))
    before = cf.features_for(SA, *window, as_of=date(2024, 3, 1))
    after = cf.features_for(SA, *window, as_of=date(2024, 3, 10))
    assert before is not None and after is not None
    assert before.loc["2024-03-11", "ramadan"] == 1 and after.loc["2024-03-11", "ramadan"] == 0


def test_day_class_priority_and_segments() -> None:
    f = cf.features_for(SA, pd.Timestamp("2024-03-01"), pd.Timestamp("2024-04-30"), None)
    assert f is not None
    k, seg = cf.day_class(f), cf.segment(f)
    assert k[EID_FITR_2024] == "eid_1_3" and k[pd.Timestamp("2024-04-02")] == "last_10_nights"
    assert k[pd.Timestamp("2024-03-12")] == "ramadan" and pd.isna(k[pd.Timestamp("2024-03-05")])
    assert seg[EID_FITR_2024] == "eid" and seg[pd.Timestamp("2024-03-12")] == "ramadan"
    assert seg[pd.Timestamp("2024-03-05")] == "normal"


def _synthetic(end: str = "2024-04-30", seed: int = 0) -> pd.Series:
    """SYNTHETIC: weekly pattern x slow trend x Ramadan 0.7 x Eid al-Fitr days 1-3 1.6, 3% noise."""
    days = pd.date_range("2021-06-01", end, freq="D")
    f = cf.features_for(SA, days[0], days[-1], None)
    assert f is not None
    weekly = np.array([1.0, 0.95, 1.0, 1.1, 1.4, 1.3, 0.9])[days.day_of_week]
    trend = 1000 * (1 + 0.0002 * np.arange(len(days)))
    effect = np.where(f["ramadan"] == 1, RAMADAN_EFFECT, 1.0) * np.where(f["eid_1_3"] == 1, EID_EFFECT, 1.0)
    noise = np.random.default_rng(seed).normal(1, 0.03, len(days))
    return pd.Series(weekly * trend * effect * noise, index=days)


def test_event_factors_recover_the_synthetic_effect() -> None:
    y = _synthetic()
    cutoff = pd.Timestamp("2024-03-05")
    f = cf.features_for(SA, y.index[0], cutoff, None)
    assert f is not None
    factors = cf.event_factors(y, cf.day_class(f), cutoff)
    assert factors["ramadan"] == pytest.approx(RAMADAN_EFFECT, abs=0.05)
    assert factors["eid_1_3"] == pytest.approx(EID_EFFECT, abs=0.1)
    one_year = y[y.index >= "2023-05-01"]  # no Ramadan before this cutoff: no factor, never guessed
    assert "ramadan" not in cf.event_factors(one_year, cf.day_class(f), cutoff)


@pytest.mark.parametrize("name", ["auto_ets", "theta", "auto_arima"])
def test_calendar_models_beat_seasonal_naive_on_synthetic_ramadan(name: str) -> None:
    """SYNTHETIC proof: an origin just before Ramadan 2024; on the Ramadan days of the horizon the calendar-aware
    model is closer than seasonal naive (which copies the week before Ramadan) and than itself without a calendar."""
    y = _synthetic()
    cutoff, horizon = pd.Timestamp("2024-03-05"), 14
    f = cf.features_for(SA, y.index[0], cutoff + pd.Timedelta(days=horizon), as_of=cutoff.date())
    model = CANDIDATES[name]
    trusted = y[y.index <= cutoff]
    with_cal = model.forecast(trusted, [], cutoff, horizon, f)["point"]
    without = model.forecast(trusted, [], cutoff, horizon)["point"]
    sn = seasonal_naive(trusted, [], cutoff, horizon)["point"]
    ramadan = with_cal.index[with_cal.index >= RAMADAN_2024[0]]
    actual = y[ramadan]
    err = lambda fc: float((fc[ramadan] - actual).abs().mean())  # noqa: E731
    assert err(with_cal) < 0.5 * err(sn)
    assert err(with_cal) < 0.5 * err(without)


def test_backtest_rows_carry_segments_and_baselines_ignore_the_calendar() -> None:
    y = _synthetic()
    frame = pd.DataFrame(
        {"value": y, "lines": 10.0, "positive_amount": y, "negative_amount": 0.0, "first_hour": 8.0, "last_hour": 20.0}
    )
    origins = [pd.Timestamp("2024-03-05"), pd.Timestamp("2024-03-26")]
    models = [CANDIDATES["seasonal_naive"], CANDIDATES["theta"]]
    rows = score_origins(frame, SA, models, (("selection", origins),), 14)
    assert {"ramadan", "eid", "normal"} <= set(rows["segment"])
    plain = score_origins(frame, BranchMeta(), models, (("selection", origins),), 14)
    assert set(plain["segment"]) == {"normal"}
    sn = lambda r: r[r["method"] == "seasonal_naive"]["forecast"].to_numpy()  # noqa: E731
    np.testing.assert_array_equal(sn(rows), sn(plain))
    special = rows["segment"].ne("normal").to_numpy()  # same rows in the same order, segment from the calendar
    mae = lambda r: r[special & r["method"].eq("theta").to_numpy()]["abs_error"].mean()  # noqa: E731
    assert mae(rows) < mae(plain)
