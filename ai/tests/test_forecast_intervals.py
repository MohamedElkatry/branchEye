"""Forecast F4: split-conformal 80% intervals per horizon, calibrated on dedicated folds, validated on the
untouched holdout, published only when coverage is within tolerance."""

import numpy as np
import pandas as pd
import pytest

from contracts.results import ForecastResult
from engines.base import RunContext
from engines.forecast import intervals as iv
from engines.forecast.backtest import plan_origins, run_backtest
from engines.forecast.baselines import finish
from engines.forecast.closures import BranchMeta
from engines.forecast.engine import ForecastEngine
from engines.forecast.intervals import (
    LEVEL,
    TOLERANCE,
    calibrate,
    calibration_origins,
    conformal_quantile,
    covered,
)
from engines.forecast.models import SEASONAL_NAIVE, ForecastModel

DAYS = pd.date_range("2023-01-01", periods=202, freq="D")
_PLAN = plan_origins(DAYS[0], DAYS[-1])
assert _PLAN is not None
HOLDOUT_START = _PLAN.holdout_start  # 6 holdout folds on this history
PATTERN = pd.Series(1000.0 + 100.0 * DAYS.day_of_week, index=DAYS)


def _frame(values: pd.Series) -> pd.DataFrame:
    v = values.to_numpy(dtype=float)
    return pd.DataFrame(
        {"value": v, "lines": 10.0, "positive_amount": v, "negative_amount": 0.0, "first_hour": 8.0, "last_hour": 20.0},
        index=values.index,
    )


def _truth_model(drift_per_h: float = 0.0) -> ForecastModel:
    """Forecasts the noiseless weekly pattern (optionally off by drift_per_h * h), never looking past the cutoff."""

    def f(trusted, closed, cutoff, horizon):
        days = pd.date_range(cutoff + pd.Timedelta(days=1), periods=horizon)
        return finish(
            (1000.0 + 100.0 * days.day_of_week) * (1 + drift_per_h * np.arange(1, horizon + 1)), cutoff, horizon, closed
        )

    return ForecastModel("truth", f, "candidate")


def _run(values: pd.Series, model: ForecastModel):
    plan = plan_origins(DAYS[0], DAYS[-1])
    assert plan is not None
    frame = _frame(values)
    errors = run_backtest(frame, BranchMeta(), [model], plan)
    return calibrate(frame, BranchMeta(), model, plan, DAYS[0], errors), plan


def _noisy(low: float, high: float, seed: int, holdout_low=None, holdout_high=None) -> pd.Series:
    rng = np.random.default_rng(seed)
    noise = rng.uniform(low, high, len(DAYS))
    if holdout_low is not None:
        tail = DAYS >= HOLDOUT_START
        noise[tail] = rng.uniform(holdout_low, holdout_high, tail.sum())
    return PATTERN * noise


# ---------------------------------------------------------------- conformal mechanics
def test_conformal_quantile_is_the_finite_sample_rank():
    assert conformal_quantile([float(x) for x in range(1, 13)]) == 11.0  # ceil(13 * 0.8) = 11th of 12
    assert conformal_quantile([1.0, 2.0, 3.0]) is None  # rank 4 of 3: no interval
    assert conformal_quantile([float(x) for x in range(1, 13)], level=0.5) == 7.0


def test_coverage_counts_actuals_inside_the_interval_of_their_horizon():
    rows = pd.DataFrame(
        {"horizon": [1, 1, 2, 3], "forecast": [100.0, 100.0, 100.0, 100.0], "actual": [119.0, 125.0, 85.0, 100.0]}
    )
    assert covered(rows, {1: 0.2, 2: 0.1}).tolist() == [True, False, False, False]  # h3 has no quantile


def test_calibration_folds_are_dedicated_and_end_before_the_holdout():
    plan = plan_origins(DAYS[0], DAYS[-1])
    assert plan is not None
    cal = calibration_origins(plan, DAYS[0])
    assert cal and not set(cal) & (set(plan.selection_origins) | set(plan.holdout_origins))
    assert all(o + pd.Timedelta(days=plan.horizon) < plan.holdout_start for o in cal)
    assert all((o - DAYS[0]).days + 1 >= 56 for o in cal)


# ---------------------------------------------------------------- calibration and acceptance
def test_a_well_calibrated_model_is_accepted_with_intervals_per_horizon():
    (report, q), _ = _run(_noisy(0.85, 1.15, seed=4), _truth_model())
    assert report.accepted and report.method == iv.METHOD and report.level == LEVEL
    assert LEVEL - TOLERANCE <= (report.holdout_coverage or 0) <= LEVEL + TOLERANCE
    assert set(q) == set(range(1, 15)) and all(0 < v < 0.2 for v in q.values())
    assert report.holdout_points >= iv.MIN_HOLDOUT_POINTS and report.calibration_folds >= 10


def test_too_wide_intervals_are_rejected_and_not_published():
    """Noisy calibration period, calm holdout: the intervals over-cover, so none are published."""
    (report, q), _ = _run(_noisy(0.7, 1.3, seed=1, holdout_low=0.98, holdout_high=1.02), _truth_model())
    assert not report.accepted and q == {} and (report.holdout_coverage or 0) > LEVEL + TOLERANCE
    assert "outside the accepted" in report.reason


def test_too_narrow_intervals_are_rejected():
    (report, q), _ = _run(_noisy(0.98, 1.02, seed=2, holdout_low=0.6, holdout_high=1.4), _truth_model())
    assert not report.accepted and q == {} and (report.holdout_coverage or 1) < LEVEL - TOLERANCE


def test_each_horizon_gets_its_own_quantile():
    (report, _), _ = _run(_noisy(0.99, 1.01, seed=3), _truth_model(drift_per_h=0.02))
    qs = [x.quantile for x in report.quantiles]
    assert all(x is not None for x in qs) and qs == sorted(qs) and qs[-1] > 3 * qs[0]  # error grows with h


def test_the_holdout_never_changes_the_calibration():
    base = _noisy(0.85, 1.15, seed=4)
    changed = base.copy()
    changed[DAYS >= HOLDOUT_START] *= 3
    (a, _), _ = _run(base, _truth_model())
    (b, _), _ = _run(changed, _truth_model())
    assert a.quantiles == b.quantiles and a.calibration_folds == b.calibration_folds
    assert a.holdout_coverage != b.holdout_coverage


def test_too_few_holdout_days_is_not_accepted():
    plan = plan_origins(DAYS[0], DAYS[-1])
    assert plan is not None
    frame = _frame(_noisy(0.85, 1.15, seed=4))
    model = _truth_model()
    errors = run_backtest(frame, BranchMeta(), [model], plan)
    few = errors[(errors["split"] == "selection") | (errors.index % 5 == 0)]
    report, q = calibrate(frame, BranchMeta(), model, plan, DAYS[0], few)
    assert not report.accepted and q == {} and "holdout days" in report.reason


# ---------------------------------------------------------------- the engine
@pytest.fixture(scope="module")
def fast(snapshot):
    saved = ForecastEngine.evaluated_models
    ForecastEngine.evaluated_models = (SEASONAL_NAIVE,)
    yield snapshot
    ForecastEngine.evaluated_models = saved


def test_every_forecast_branch_reports_its_intervals(fast):
    res = ForecastResult.model_validate(ForecastEngine().run(RunContext("r", fast, {})).result)
    for b in res.branches:
        assert b.intervals is not None and b.intervals.calibration_folds > 0 and len(b.intervals.quantiles) == 14
        if not b.intervals.accepted:
            assert all(p.lower is None and p.upper is None for p in res.points if p.branch_id == b.branch_id)


def test_accepted_intervals_are_attached_to_every_point(fast, monkeypatch):
    monkeypatch.setattr(iv, "TOLERANCE", 0.2)  # a wider band, so the demo branches are accepted
    res = ForecastResult.model_validate(ForecastEngine().run(RunContext("r", fast, {})).result)
    accepted = {b.branch_id: b.intervals for b in res.branches if b.intervals and b.intervals.accepted}
    assert accepted
    for p in res.points:
        if p.branch_id in accepted:
            q = accepted[p.branch_id].quantiles[p.horizon_days - 1].quantile
            assert q is not None and p.lower is not None and p.upper is not None
            assert p.lower <= p.point <= p.upper and p.interval_level == LEVEL
            assert p.upper == pytest.approx(p.point * (1 + q), rel=1e-4)  # report rounds q to 4 places


def test_no_backtest_means_no_intervals(mock_http):
    from clients.dotnet_client import DotNetClient
    from data.snapshot import build_snapshot

    snap = build_snapshot(
        DotNetClient("http://mock", "multi-pos-token", page_size=20000, http=mock_http, tenant_id="demo-multi-pos")
    )
    res = ForecastResult.model_validate(ForecastEngine().run(RunContext("r", snap, {})).result)
    assert all(
        b.intervals is not None and not b.intervals.accepted and "no backtest" in b.intervals.reason
        for b in res.branches
    )
    assert all(p.lower is None for p in res.points)
