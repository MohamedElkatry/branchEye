"""Step 8: cold start (engines/forecast/cold_start.py, BE_FORECAST_COLD_START=1, off by default).

SYNTHETIC data: these check the mechanics (profile, level, point in time, the tenant gate), not accuracy."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from engines.forecast import cold_start as cs

WEEKLY = np.array([0.8, 0.9, 1.0, 1.0, 1.3, 1.5, 0.5])


def _series(level: float, start: str, end: str, seed: int = 0, shape: np.ndarray = WEEKLY) -> pd.Series:
    days = pd.date_range(start, end)
    rng = np.random.default_rng(seed)
    return pd.Series(level * shape[days.day_of_week] * rng.normal(1, 0.03, len(days)), index=days)


def _donors(n: int = 5, end: str = "2024-06-30") -> dict[str, pd.Series]:
    return {f"d{i}": _series(100 + 20 * i, "2023-06-01", end, seed=i) for i in range(n)}


def test_off_by_default() -> None:
    assert cs.enabled({}) is False and cs.enabled({"BE_FORECAST_COLD_START": "1"}) is True


def test_profile_is_the_donors_weekday_shape_and_point_in_time() -> None:
    donors = _donors()
    cutoff = pd.Timestamp("2024-03-31")
    shape, n = cs.profile(donors, cutoff)
    assert n == 5
    np.testing.assert_allclose(shape, WEEKLY / WEEKLY.mean(), rtol=0.03)
    # a change after the cutoff cannot move the profile
    late = {k: v.where(v.index <= cutoff, v * 10) for k, v in donors.items()}
    np.testing.assert_allclose(cs.profile(late, cutoff)[0], shape)


def test_donors_with_too_little_history_do_not_count() -> None:
    donors = {"young": _series(100, "2024-03-01", "2024-03-31"), **_donors(2)}
    assert cs.profile(donors, pd.Timestamp("2024-03-31"))[1] == 2
    assert cs.profile({"young": donors["young"]}, pd.Timestamp("2024-03-31")) is None


def test_forecast_is_own_level_times_the_profile() -> None:
    donors = _donors()
    new = _series(300, "2024-03-11", "2024-03-31", seed=9)  # 21 days, 3x the donors' first level
    cutoff = pd.Timestamp("2024-03-31")
    shape, _ = cs.profile(donors, cutoff)
    out = cs.forecast(new, shape, cutoff, 14, closed=[])
    expect = 300 * WEEKLY[out.index.day_of_week]
    np.testing.assert_allclose(out["point"].to_numpy(), expect, rtol=0.06)
    assert out.index[0] == cutoff + pd.Timedelta(days=1)


def test_declared_closed_weekday_is_zero() -> None:
    donors, cutoff = _donors(), pd.Timestamp("2024-03-31")
    shape, _ = cs.profile(donors, cutoff)
    out = cs.forecast(_series(300, "2024-03-11", "2024-03-31"), shape, cutoff, 14, closed=[6])
    assert (out.loc[out.index.day_of_week == 6, "point"] == 0).all()


def test_gate_serves_cold_start_when_donors_share_a_shape() -> None:
    donors, cutoff = _donors(), pd.Timestamp("2024-06-30")
    gate = cs.tenant_gate(donors, cutoff, history_days=21)
    assert gate.passed and gate.ratio < 1 and gate.donors >= 2


def test_gate_refuses_when_shapes_disagree() -> None:
    """Each donor has its own weekday shape: the median profile fits none, seasonal naive wins."""
    rng = np.random.default_rng(1)
    donors = {
        f"d{i}": _series(100, "2023-06-01", "2024-06-30", seed=i, shape=rng.permutation(WEEKLY) * 3 ** rng.random(7))
        for i in range(6)
    }
    gate = cs.tenant_gate(donors, pd.Timestamp("2024-06-30"), history_days=21)
    assert not gate.passed and "seasonal naive" in gate.describe()


def test_gate_needs_donors() -> None:
    gate = cs.tenant_gate({}, pd.Timestamp("2024-06-30"), history_days=21)
    assert not gate.passed and gate.donors == 0


def test_too_few_own_days_is_no_cold_start() -> None:
    donors, cutoff = _donors(), pd.Timestamp("2024-03-31")
    shape, _ = cs.profile(donors, cutoff)
    with pytest.raises(cs.InsufficientHistory):
        cs.forecast(_series(300, "2024-03-27", "2024-03-31"), shape, cutoff, 14, closed=[])


def test_engine_reports_cold_start_on_every_short_history_branch(mock_http, monkeypatch) -> None:
    """Demo tenant (proves the code, not accuracy): with the switch on, each short-history branch either serves
    the cold start (no intervals, the reason names the profile) or says why it did not."""
    pytest.importorskip("statsmodels")
    from clients.dotnet_client import DotNetClient
    from data.snapshot import build_snapshot
    from engines.base import RunContext
    from engines.forecast.engine import ForecastEngine

    multi = build_snapshot(
        DotNetClient("http://mock", "multi-pos-token", page_size=20000, http=mock_http, tenant_id="demo-multi-pos")
    )
    monkeypatch.setattr(ForecastEngine, "use_cold_start", True)
    result = ForecastEngine().run(RunContext(run_id="run_cs", snapshot=multi, outputs={})).result
    assert result is not None
    short = [b for b in result["branches"] if b["status"] == "short_history"]
    assert short
    for b in short:
        assert "cold start" in b["selection"]["reason"]
        if b["model"] == cs.NAME:
            assert b["selection"]["served"] == cs.NAME and not b["intervals"]["accepted"]
            assert "other branches" in b["selection"]["reason"]


def test_engine_serves_the_cold_start_when_the_gate_passes(snapshot, monkeypatch) -> None:
    """A gate that passes serves cold_start_profile with its own points; the switch off changes nothing."""
    pytest.importorskip("statsmodels")
    from engines.base import RunContext
    from engines.forecast import data_checks
    from engines.forecast.engine import ForecastEngine

    monkeypatch.setattr(ForecastEngine, "use_cold_start", True)
    monkeypatch.setattr(cs, "tenant_gate", lambda donors, cutoff, history_days: cs.Gate(True, 0.5, 2, 28))
    real = data_checks.check_branch

    def young(frame, window_end, meta):  # every branch looks young, so each one takes the cold-start path
        c = real(frame, window_end, meta)
        return data_checks.BranchCheck("short_history", c.checks, c.day_class, ["young"], c.warnings)

    monkeypatch.setattr(data_checks, "check_branch", young)  # safe_check_branch (A1) calls it from there
    result = ForecastEngine().run(RunContext(run_id="run_cs2", snapshot=snapshot, outputs={})).result
    assert result is not None
    served = {b["branch_id"]: b["model"] for b in result["branches"]}
    assert set(served.values()) == {cs.NAME}
    assert all(p["lower"] is None for p in result["points"])


# ---------------------------------------------------------------- review fixes
def _without_weekday(y: pd.Series, wd: int) -> pd.Series:
    return y[y.index.day_of_week != wd]  # a declared closed weekday is not usable: no value that day


def test_donors_closed_on_a_weekday_still_give_a_profile_and_closed_days_stay_zero() -> None:
    """Review: a declared closed weekday used to reject every donor, so cold start never ran for such a chain."""
    donors = {k: _without_weekday(v, 4) for k, v in _donors().items()}  # every donor closed on Fridays
    cutoff = pd.Timestamp("2024-03-31")
    prof = cs.profile(donors, cutoff)
    assert prof is not None and prof[1] == 5 and np.isnan(prof[0][4])
    out = cs.forecast(_without_weekday(_series(300, "2024-03-11", "2024-03-31"), 4), prof[0], cutoff, 14, closed=[4])
    assert (out.loc[out.index.day_of_week == 4, "point"] == 0).all() and (out["point"] > 0).sum() == 12
    assert cs.tenant_gate(donors, pd.Timestamp("2024-06-30"), history_days=21).donors == 5


def test_a_weekday_without_a_profile_and_not_declared_closed_is_no_cold_start() -> None:
    donors = {k: _without_weekday(v, 4) for k, v in _donors().items()}
    shape, _ = cs.profile(donors, pd.Timestamp("2024-03-31"))
    with pytest.raises(cs.InsufficientHistory, match="weekday"):
        cs.forecast(_series(300, "2024-03-11", "2024-03-31"), shape, pd.Timestamp("2024-03-31"), 14, closed=[])


def test_a_zero_weekday_in_the_profile_never_breaks_the_run() -> None:
    """Review: donors with zero sales on a weekday gave level = 0/0 and a ModelError that failed the tenant."""
    donors = {k: v.where(v.index.day_of_week != 4, 0.0) for k, v in _donors().items()}
    cutoff = pd.Timestamp("2024-06-30")
    gate = cs.tenant_gate(donors, cutoff, history_days=21)  # must not raise
    assert gate.donors >= 2
    young = _series(300, "2024-06-10", "2024-06-30").where(lambda s: s.index.day_of_week != 4, 0.0)
    frames = {
        b: pd.DataFrame({"value": y, "lines": 10.0, "positive_amount": y, "negative_amount": 0.0}).assign(
            first_hour=8.0, last_hour=20.0
        )
        for b, y in {**donors, "young": young}.items()
    }
    out, why = cs.ColdStart(frames, {}).for_branch("young", young, cutoff, [], 14)  # must not raise
    assert out is None or np.isfinite(out["point"]).all()


def test_gate_replays_the_young_branchs_calendar_span() -> None:
    """Review: the gate cut donors to the number of usable days, not to the young branch's calendar span."""
    seen: list[int] = []
    real = cs.tenant_gate

    def spy(donors, cutoff, history_days):
        seen.append(history_days)
        return real(donors, cutoff, history_days)

    young = _without_weekday(_series(300, "2024-06-03", "2024-06-30"), 4)  # 28 calendar days, 24 usable
    frames = {b: pd.DataFrame({"value": y, "lines": 10.0, "positive_amount": y, "negative_amount": 0.0,
                               "first_hour": 8.0, "last_hour": 20.0}) for b, y in _donors().items()}  # fmt: skip
    import engines.forecast.cold_start as mod

    orig = mod.tenant_gate
    mod.tenant_gate = spy
    try:
        cs.ColdStart(frames, {}).for_branch("young", young, pd.Timestamp("2024-06-30"), [4], 14)
    finally:
        mod.tenant_gate = orig
    assert seen == [28]
