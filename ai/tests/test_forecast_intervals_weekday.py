"""Step 6: intervals per day class (intervals.py, BE_FORECAST_INTERVALS_WEEKDAY=1, off by default).

SYNTHETIC scores: these check the keys, the low-history fallback and the rolling coverage check, not accuracy."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from engines.forecast import intervals as iv


def _rows(origins: int, start: str = "2024-01-01", seg: str = "normal", sat_error: float = 0.5, seed: int = 0):
    """Rows of one model at weekly origins (Mondays): relative error ~ U(0, 0.1), Saturdays ~ U(0, sat_error)."""
    rng = np.random.default_rng(seed)
    out = []
    for k in range(origins):
        origin = pd.Timestamp(start) + pd.Timedelta(days=7 * k)
        for h in range(1, 15):
            day = origin + pd.Timedelta(days=h)
            err = rng.uniform(0, sat_error if day.day_of_week == 5 else 0.1)
            out.append((origin, day, h, 100.0 * (1 + err * rng.choice([-1, 1])), 100.0, seg))
    return pd.DataFrame(out, columns=["origin", "date", "horizon", "actual", "forecast", "segment"])


def _live(cutoff: str = "2024-06-02", segments: dict[int, str] | None = None) -> pd.DataFrame:
    days = pd.date_range(pd.Timestamp(cutoff) + pd.Timedelta(days=1), periods=14)
    seg = [(segments or {}).get(h, "normal") for h in range(1, 15)]
    return pd.DataFrame({"horizon": range(1, 15), "date": days, "segment": seg})


def test_on_by_default_and_can_be_switched_off() -> None:
    assert iv.weekday_enabled({}) is True
    assert iv.weekday_enabled({"BE_FORECAST_INTERVALS_WEEKDAY": "0"}) is False


def test_key_is_forecast_week_and_weekday() -> None:
    days = pd.Series(pd.to_datetime(["2024-01-06", "2024-01-13"]))  # both Saturdays
    assert iv.keys(pd.Series([6, 13]), days).tolist() == [(1, 5), (2, 5)]


def test_a_noisy_weekday_gets_a_wider_interval_than_a_quiet_one() -> None:
    cal = _rows(12)
    out = iv.weekday_quantiles(iv.relative_scores(cal), _live())
    sat = [h for h, d in zip(out["horizon"], out["date"], strict=True) if d.day_of_week == 5]
    tue = [h for h, d in zip(out["horizon"], out["date"], strict=True) if d.day_of_week == 1]
    q = dict(zip(out["horizon"], out["quantile"], strict=True))
    assert min(q[h] for h in sat) > 2 * max(q[h] for h in tue)
    assert (out["basis"] == "normal").all()


def test_an_event_day_without_enough_history_is_wider_and_marked_low_history() -> None:
    cal = _rows(12)
    live = _live(segments={3: "holiday_week"})
    out = iv.weekday_quantiles(iv.relative_scores(cal), live).set_index("horizon")
    assert out.loc[3, "basis"] == "low_history"
    normal = iv.weekday_quantiles(iv.relative_scores(cal), _live()).set_index("horizon")
    assert out.loc[3, "quantile"] >= normal.loc[3, "quantile"]  # the 0.95 quantile: wider, never narrower


def test_an_event_with_enough_scores_gets_its_own_key() -> None:
    cal = pd.concat([_rows(12), _rows(3, start="2023-01-02", seg="holiday_week", sat_error=0.9, seed=1)])
    assert (cal["segment"] == "holiday_week").sum() >= iv.EVENT_MIN_SCORES
    out = iv.weekday_quantiles(iv.relative_scores(cal), _live(segments={3: "holiday_week"})).set_index("horizon")
    assert out.loc[3, "basis"] == "holiday_week"


def test_too_few_scores_for_a_key_and_its_fallback_gives_no_quantile() -> None:
    out = iv.weekday_quantiles(iv.relative_scores(_rows(1).head(2)), _live())  # 2 scores: no rank-80% score
    assert out["quantile"].isna().all()


def test_rolling_check_accepts_a_calibrated_branch() -> None:
    cal, val = _rows(12), _rows(10, start="2024-04-01", seed=3)
    ok, reason, stats = iv.rolling_check(iv.relative_scores(cal), val)
    assert ok, reason
    assert 0.7 <= stats["coverage"] <= 0.9 and stats["points"] == len(val)


def test_rolling_check_rejects_a_weekday_below_its_floor() -> None:
    cal = _rows(12, sat_error=0.1)  # calibrated as if Saturday were quiet
    val = _rows(10, start="2024-04-01", seed=3, sat_error=2.0)  # ... but it is not
    ok, reason, _ = iv.rolling_check(iv.relative_scores(cal), val)
    assert not ok and "Saturday" in reason


def test_low_history_rows_are_left_out_of_the_coverage_figure() -> None:
    cal = _rows(12)
    val = pd.concat([_rows(10, start="2024-04-01", seed=3), _rows(1, start="2024-08-05", seg="eid_1_3")])
    ok, _, stats = iv.rolling_check(iv.relative_scores(cal), val)
    assert stats["low_history_points"] == 14 and stats["points"] == len(val) - 14


def test_too_few_validation_rows_is_no_interval() -> None:
    ok, reason, _ = iv.rolling_check(iv.relative_scores(_rows(12)), _rows(1, start="2024-04-01"))
    assert not ok and "validate" in reason


@pytest.mark.parametrize("on", [False, True])
def test_config_records_the_switch(on: bool, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(iv, "WEEKDAY", on)
    cfg = iv.config()
    assert ("WEEKDAY" in cfg) is on  # off: the 0.12.0 settings exactly, so the default config hash does not move
    assert cfg["METHOD"] == iv.METHOD


def test_engine_with_the_switch_publishes_per_weekday_intervals(snapshot, monkeypatch: pytest.MonkeyPatch) -> None:
    """Demo data (proves the code, not accuracy): every branch reports the v2 method, a quantile per live horizon,
    and points carry an interval only where the rolling check accepted it."""
    pytest.importorskip("statsmodels")
    from engines.base import RunContext
    from engines.forecast.engine import ForecastEngine

    monkeypatch.setattr(iv, "WEEKDAY", True)
    out = ForecastEngine().run(RunContext(run_id="run_iv", snapshot=snapshot, outputs={}))
    result = out.result
    assert result is not None
    branches = [b for b in result["branches"] if b["status"] != "excluded"]
    assert branches and all(b["intervals"]["method"] == iv.METHOD_WEEKDAY for b in branches)
    for b in branches:
        pts = [p for p in result["points"] if p["branch_id"] == b["branch_id"]]
        has = [p["lower"] is not None for p in pts if p.get("point", 0) > 0]
        assert all(has) if b["intervals"]["accepted"] else not any(has)
        if b["intervals"]["accepted"]:
            assert len(b["intervals"]["quantiles"]) == 14
