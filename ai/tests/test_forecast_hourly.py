"""Step 9: hourly profile (engines/forecast/hourly.py, BE_FORECAST_HOURLY=1, off by default).

SYNTHETIC data: these check the mechanics (shares, fallbacks, Ramadan/Eid rule, point in time), not accuracy."""

from __future__ import annotations

import numpy as np
import pandas as pd

from engines.forecast import hourly as hr

WEEKDAY_PROFILE = {9: 0.2, 12: 0.5, 18: 0.3}
SATURDAY_PROFILE = {9: 0.1, 12: 0.3, 18: 0.6}


def _history(start: str = "2024-01-01", end: str = "2024-03-31") -> pd.DataFrame:
    rows = []
    for d in pd.date_range(start, end):
        prof = SATURDAY_PROFILE if d.day_of_week == 5 else WEEKDAY_PROFILE
        rows += [(d, h, 1000 * s) for h, s in prof.items()]
    return pd.DataFrame(rows, columns=["date", "hour", "value"])


def test_off_by_default() -> None:
    assert hr.enabled({}) is False and hr.enabled({"BE_FORECAST_HOURLY": "1"}) is True
    assert hr.config() is False


def test_hourly_points_add_up_to_the_daily_point_with_the_weekday_profile() -> None:
    cutoff = pd.Timestamp("2024-03-31")
    daily = pd.Series([500.0, 800.0], index=pd.to_datetime(["2024-04-01", "2024-04-06"]))  # Monday, Saturday
    out, reasons = hr.split(daily, _history(), cutoff)
    assert not reasons
    sums = out.groupby("date")["point"].sum()
    np.testing.assert_allclose(sums.to_numpy(), daily.to_numpy())
    sat = out[out["date"] == pd.Timestamp("2024-04-06")].set_index("hour")["point"]
    assert sat[18] == 800 * 0.6 and (out["basis"] == "weekday").all()


def test_only_history_up_to_the_cutoff_is_used() -> None:
    hist = _history()
    later = hist.copy()
    later.loc[(later["date"] > "2024-03-15") & (later["hour"] == 9), "value"] = 5000.0  # a change after the cutoff
    daily = pd.Series([100.0], index=[pd.Timestamp("2024-03-18")])
    a, _ = hr.split(daily, hist, pd.Timestamp("2024-03-15"))
    b, _ = hr.split(daily, later, pd.Timestamp("2024-03-15"))
    pd.testing.assert_frame_equal(a, b)


def test_a_weekday_with_too_few_days_falls_back_to_all_days() -> None:
    hist = _history("2024-03-20", "2024-03-31")  # 12 days: one or two of each weekday
    out, _ = hr.split(pd.Series([100.0], index=[pd.Timestamp("2024-04-01")]), hist, pd.Timestamp("2024-03-31"))
    assert (out["basis"] == "all_days").all()


def test_ramadan_without_own_history_gets_no_split_with_the_reason() -> None:
    day = pd.Timestamp("2024-04-02")
    out, reasons = hr.split(pd.Series([100.0], index=[day]), _history(), pd.Timestamp("2024-03-31"),
                            segments=pd.Series({day: "ramadan"}))  # fmt: skip
    assert out.empty and "ramadan" in reasons[0]


def test_ramadan_with_own_history_uses_its_own_days() -> None:
    hist = _history()
    ram = pd.date_range("2024-03-11", "2024-03-20")
    hist.loc[hist["date"].isin(ram) & (hist["hour"] == 18), "value"] = 9000.0  # an iftar peak
    seg = pd.Series("ramadan", index=ram.append(pd.DatetimeIndex(["2024-04-02"])))
    out, _ = hr.split(pd.Series([100.0], index=[pd.Timestamp("2024-04-02")]), hist, pd.Timestamp("2024-03-31"), seg)
    by_hour = out.set_index("hour")["point"]
    assert (out["basis"] == "ramadan").all() and by_hour[18] > 0.8 * 100


def test_an_hour_without_sales_on_a_known_day_counts_zero() -> None:
    hist = _history()
    hist = hist[~((hist["hour"] == 9) & (hist["date"].dt.day_of_week == 0))]  # Mondays never sell at 9
    out, _ = hr.split(pd.Series([100.0], index=[pd.Timestamp("2024-04-01")]), hist, pd.Timestamp("2024-03-31"))
    assert 9 not in set(out["hour"]) or out.set_index("hour")["point"].get(9, 0) == 0
    assert out["point"].sum() == 100.0


def test_engine_keeps_the_hourly_split_in_process_and_publishes_nothing_new(snapshot, monkeypatch) -> None:
    """Demo data (proves the code, not accuracy): the hourly rows add up to each daily point; the published result
    has no hourly field (C-004 pending)."""
    import pytest

    pytest.importorskip("statsmodels")
    from engines.base import RunContext
    from engines.forecast.engine import ForecastEngine

    monkeypatch.setattr(ForecastEngine, "use_hourly", True)
    out = ForecastEngine().run(RunContext(run_id="run_h", snapshot=snapshot, outputs={}))
    assert out.result is not None and "hourly" not in out.result
    h, daily = out.data["hourly"], out.data["daily"]
    assert not h.empty and list(h.columns) == hr.COLUMNS
    sums = h.groupby(["branch_id", "date"])["point"].sum()
    d = daily.assign(date=pd.to_datetime(daily["date"])).set_index(["branch_id", "date"])["point"]
    np.testing.assert_allclose(sums.to_numpy(), d.reindex(sums.index).to_numpy(), rtol=1e-9)


def test_engine_learns_shares_from_usable_days_only(snapshot, monkeypatch) -> None:
    """Review: a partial day (sync stopped at noon) must not shift the hour shares toward the morning."""
    import pytest

    pytest.importorskip("statsmodels")
    from engines.base import RunContext
    from engines.forecast import engine as eng
    from engines.forecast.engine import ForecastEngine

    seen: list[set] = []
    real = hr.split

    def spy(daily, hist, cutoff, segments=None):
        seen.append(set(pd.to_datetime(hist["date"])))
        return real(daily, hist, cutoff, segments)

    monkeypatch.setattr(eng.hourly, "split", spy)
    monkeypatch.setattr(ForecastEngine, "use_hourly", True)
    out = ForecastEngine().run(RunContext(run_id="run_h2", snapshot=snapshot, outputs={}))
    from engines.forecast.closures import BranchMeta
    from engines.forecast.pooled import usable_at

    first = out.data["branches"][0]
    frames = {}
    m = RunContext(run_id="x", snapshot=snapshot, outputs={}).marts
    from engines.forecast.data_checks import branch_frame

    frames = branch_frame(m.branch_daily, m.sales, first.branch_id, "net_sales", BranchMeta())
    usable = set(usable_at(frames, BranchMeta(), pd.Timestamp(first.training_cutoff)).index)
    assert seen and seen[0] <= usable
