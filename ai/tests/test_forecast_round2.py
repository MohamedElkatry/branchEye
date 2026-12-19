"""Accuracy round 2: daily-weekly reconciliation (BE_FORECAST_THIEF) and intervals calibrated on the served points
(BE_FORECAST_INTERVALS_SERVED), both off by default; foundation (mean point) and bias on by default since 0.14.0.

SYNTHETIC data: these check the mechanics (point in time, weights, caps, closures, the default config), not accuracy."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from engines.forecast import bias, foundation, intervals, thief
from engines.forecast.baselines import finish

DAY = pd.Timedelta(days=1)


def _errors(n_origins: int, actual: float, forecast: float, start: str = "2024-01-07") -> pd.DataFrame:
    rows = []
    for j in range(n_origins):
        o = pd.Timestamp(start) + pd.Timedelta(weeks=j)
        for h in range(1, 15):
            rows.append(("m", "selection", o, o + h * DAY, h, actual, forecast))
    cols = ["method", "split", "origin", "date", "horizon", "actual", "forecast"]
    return pd.DataFrame(rows, columns=cols)


def _usable(value: float, end: str = "2024-06-30") -> pd.Series:
    days = pd.date_range("2023-10-01", end)
    return pd.Series(value, index=days)


def test_defaults_since_0_14_0_and_round_2_switches_off() -> None:
    from engines.forecast import versioning

    assert foundation.enabled({}) and foundation.point_method({}) == "mean" and bias.enabled({})
    assert not foundation.enabled({"BE_FORECAST_FOUNDATION": "0"})
    assert not thief.enabled({}) and not intervals.served_enabled({})
    assert thief.enabled({"BE_FORECAST_THIEF": "1"}) and intervals.served_enabled({"BE_FORECAST_INTERVALS_SERVED": "1"})
    cfg = versioning.config()
    assert "thief" not in cfg and "SERVED" not in cfg["intervals"]


def test_weekly_level_beats_a_low_daily_sum_so_the_week_moves_to_it() -> None:
    usable = _usable(100.0)
    rec = thief.fit(_errors(6, actual=100.0, forecast=80.0), "m", usable)
    assert rec.candidate in thief.WEEKLY and rec.folds == 6
    assert rec.weights == pytest.approx({1: 1.0, 2: 1.0})
    cutoff = pd.Timestamp("2024-06-30")
    live = finish(np.full(14, 90.0), cutoff, 14, [])
    out = thief.apply(live, rec, usable, cutoff)
    assert out["point"].to_numpy() == pytest.approx(np.full(14, 100.0))


def test_too_few_folds_leaves_the_points_unchanged() -> None:
    usable = _usable(100.0)
    rec = thief.fit(_errors(thief.MIN_FOLDS - 1, 100.0, 80.0), "m", usable)
    assert rec.candidate is None and "not used" in rec.describe()
    cutoff = pd.Timestamp("2024-06-30")
    live = finish(np.full(14, 90.0), cutoff, 14, [])
    pd.testing.assert_frame_equal(thief.apply(live, rec, usable, cutoff), live)


def test_scale_is_capped_and_declared_closures_stay_zero() -> None:
    usable = _usable(100.0)
    rec = thief.fit(_errors(6, 100.0, 80.0), "m", usable)
    cutoff = pd.Timestamp("2024-06-30")  # a Sunday
    live = finish(np.full(14, 10.0), cutoff, 14, [4])  # Fridays closed, points far below the level
    out = thief.apply(live, rec, usable, cutoff)
    fridays = out.index.day_of_week == 4
    assert (out.loc[fridays, "point"] == 0).all()
    assert out.loc[~fridays, "point"].to_numpy() == pytest.approx(10.0 * (1 + thief.CAP))


def test_weights_use_only_values_up_to_each_origin() -> None:
    errors = _errors(6, 100.0, 80.0)
    last = errors["origin"].max()
    usable = _usable(100.0)
    later = usable.copy()
    later[later.index > last] = 5000.0  # anything after the last selection origin
    a, b = thief.fit(errors, "m", usable), thief.fit(errors, "m", later)
    assert a == b


def test_served_adjust_applies_the_factor_known_at_each_origin() -> None:
    from engines.forecast.engine import _bias_adjust

    errors = _errors(6, actual=110.0, forecast=100.0)
    adjust = _bias_adjust(errors, "m")
    out = adjust(errors)
    for o, g in out.groupby("origin"):
        f = bias.factor(errors, "m", pd.Timestamp(o)).factor
        assert g["forecast"].to_numpy() == pytest.approx(100.0 * f)
    first = errors["origin"].min()
    assert (out.loc[out["origin"] == first, "forecast"] == 100.0).all()  # nothing known yet: factor 1.0
    assert out["forecast"].max() > 100.0


@pytest.mark.parametrize("switch", ["thief", "served"])
def test_engine_runs_with_each_round_2_switch(snapshot, monkeypatch: pytest.MonkeyPatch, switch: str) -> None:
    pytest.importorskip("statsmodels")
    from engines.base import RunContext
    from engines.forecast.engine import ForecastEngine

    if switch == "thief":
        monkeypatch.setattr(thief, "ENABLED", True)
    else:
        monkeypatch.setattr(intervals, "SERVED", True)
    out = ForecastEngine().run(RunContext(run_id="run_x", snapshot=snapshot, outputs={}))
    assert out.result is not None
    served = [b for b in out.result["branches"] if b["status"] != "excluded"]
    assert served
    if switch == "thief":
        assert any("weekly reconciliation" in (b["selection"] or {}).get("reason", "") for b in served)


def test_calibration_level_defaults_to_the_published_level_and_only_widens(monkeypatch: pytest.MonkeyPatch) -> None:
    assert intervals.calibration_level({}) == intervals.LEVEL
    assert intervals.calibration_level({"BE_FORECAST_INTERVALS_CALIBRATION_LEVEL": "0.81"}) == 0.81
    for bad in ("0.7", "0.95"):
        with pytest.raises(ValueError):
            intervals.calibration_level({"BE_FORECAST_INTERVALS_CALIBRATION_LEVEL": bad})
    rng = np.random.default_rng(0)
    scores = pd.DataFrame(
        {"horizon": np.tile(np.arange(1, 15), 30), "segment": "normal", "score": rng.uniform(0, 1, 420)}
    )
    scores["date"] = pd.Timestamp("2024-01-01") + pd.to_timedelta(scores.index % 70, unit="D")
    days = pd.DataFrame({"horizon": [1, 8], "date": pd.to_datetime(["2024-03-04", "2024-03-11"]), "segment": "normal"})
    base = intervals.weekday_quantiles(scores, days)["quantile"]
    monkeypatch.setattr(intervals, "CALIBRATION_LEVEL", 0.81)
    wider = intervals.weekday_quantiles(scores, days)["quantile"]
    assert (wider >= base).all() and (wider > base).any()
    assert intervals.config()["CALIBRATION_LEVEL"] == 0.81
