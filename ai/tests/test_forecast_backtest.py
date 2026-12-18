"""Forecast F1: the rolling-origin backtest. Origins, holdout separation, cutoff protection, no leakage,
correct WAPE / MASE, reproducibility."""

from datetime import date

import numpy as np
import pandas as pd
import pytest

from contracts.results import ForecastResult
from engines.base import RunContext
from engines.forecast.backtest import (
    BacktestPlan,
    HORIZON_DAYS,
    MIN_TRAIN_DAYS,
    plan_origins,
    run_backtest,
    summarize,
)
from engines.forecast.closures import BranchMeta, Closure
from engines.forecast.baselines import seasonal_naive
from engines.forecast.metrics import mase_scale
from engines.forecast.models import BASELINES, SEASONAL_NAIVE, ForecastModel
from engines.forecast.engine import ForecastEngine

FIRST, LAST = pd.Timestamp("2023-01-01"), pd.Timestamp("2023-06-30")


@pytest.fixture(scope="module", autouse=True)
def _fast_engine():
    """Engine runs here check F0/F1 behaviour; the two original baselines keep them fast. Every model is run
    by the engine in tests/test_forecast_models.py."""
    from engines.forecast.models import SEASONAL_NAIVE, WEEKDAY_MEAN_4W

    saved = ForecastEngine.evaluated_models
    ForecastEngine.evaluated_models = (SEASONAL_NAIVE, WEEKDAY_MEAN_4W)
    yield
    ForecastEngine.evaluated_models = saved


def _frame(values: np.ndarray, start=FIRST) -> pd.DataFrame:
    idx = pd.date_range(start, periods=len(values), freq="D")
    v = values.astype(float)
    return pd.DataFrame(
        {
            "value": v,
            "lines": np.where(np.isnan(v), 0.0, 10.0),
            "positive_amount": np.nan_to_num(v.clip(0)),
            "negative_amount": 0.0,
            "first_hour": 8.0,
            "last_hour": 20.0,
        },
        index=idx,
    )


def _weekly(days: int = 181) -> np.ndarray:
    idx = pd.date_range(FIRST, periods=days, freq="D")
    return 1000.0 + 100.0 * np.asarray(idx.day_of_week, dtype=float)


# ---------------------------------------------------------------- origins
def test_origins_are_weekly_expanding_and_the_holdout_is_separate():
    plan = plan_origins(FIRST, LAST)
    assert plan is not None
    sel, hold = plan.selection_origins, plan.holdout_origins
    assert all((b - a).days == 7 for a, b in zip(sel, sel[1:], strict=False))
    assert all((b - a).days == 7 for a, b in zip(hold, hold[1:], strict=False))
    assert sel[0] >= FIRST + pd.Timedelta(days=MIN_TRAIN_DAYS - 1)  # enough training before the 1st
    assert len(hold) == 6  # a long history gets the bigger holdout
    assert plan.holdout_start == LAST - pd.Timedelta(days=HORIZON_DAYS + 7 * (len(hold) - 1) - 1)
    # no selection forecast window touches the holdout; every holdout window fits in the data
    assert all(o + pd.Timedelta(days=HORIZON_DAYS) < plan.holdout_start for o in sel)
    assert all(o >= plan.holdout_start - pd.Timedelta(days=1) for o in hold)
    assert all(o + pd.Timedelta(days=HORIZON_DAYS) <= LAST for o in hold)
    assert (len(sel), len(hold)) == (9, 6)


def test_too_short_history_has_no_backtest():
    assert plan_origins(FIRST, FIRST + pd.Timedelta(days=60)) is None


# ---------------------------------------------------------------- scoring
def test_a_perfect_weekly_pattern_scores_zero_error():
    frame = _frame(_weekly())
    plan = plan_origins(FIRST, LAST)
    errors = run_backtest(frame, BranchMeta(), [SEASONAL_NAIVE], plan)
    assert errors["abs_error"].max() == 0
    bt = summarize(errors, plan)[0]
    assert bt.selection_wape == bt.holdout_wape == 0.0


def test_wape_and_mase_match_a_hand_calculation():
    vals = _weekly()
    vals[-7:] += 100.0  # the last week is 100 higher than the pattern
    frame = _frame(vals)
    plan = plan_origins(FIRST, LAST)
    errors = run_backtest(frame, BranchMeta(), [SEASONAL_NAIVE], plan)
    hold = errors[errors["split"] == "holdout"]
    expected_wape = hold["abs_error"].sum() / hold["actual"].abs().sum() * 100
    bt = summarize(errors, plan)[0]
    assert bt.holdout_wape == pytest.approx(round(expected_wape, 2))
    # only the last holdout origin (16 June) forecasts the final week, and misses each of its 7 days by 100
    assert hold["abs_error"].sum() == pytest.approx(100.0 * 7)
    # per horizon: one score per horizon and split
    assert {(h.split, h.horizon_days) for h in bt.horizons} == {
        (s, h) for s in ("selection", "holdout") for h in range(1, HORIZON_DAYS + 1)
    }


def test_mase_scale_is_the_in_sample_weekly_naive_error():
    s = pd.Series(
        [10.0, 20, 30, 40, 50, 60, 70, 13, 22, 30, 40, 50, 60, 70],
        index=pd.date_range("2023-01-02", periods=14, freq="D"),
    )
    assert mase_scale(s) == pytest.approx((3 + 2) / 7)
    assert mase_scale(pd.Series([5.0] * 14, index=s.index)) is None  # no error: undefined


def test_unusable_actual_days_are_not_scored():
    vals = _weekly()
    vals[170] = np.nan  # a missing day inside the holdout
    vals[171] = 0.0  # a zero-sales day
    frame = _frame(vals)
    plan = plan_origins(FIRST, LAST)
    errors = run_backtest(frame, BranchMeta(), [SEASONAL_NAIVE], plan)
    scored = set(errors["date"])
    assert frame.index[170] not in scored and frame.index[171] not in scored


# ---------------------------------------------------------------- leakage
def test_future_data_cannot_change_a_fold():
    """Changing data after an origin must not change that origin's forecasts."""
    rng = np.random.default_rng(1)
    vals = _weekly() * rng.uniform(0.85, 1.15, 181)
    plan = plan_origins(FIRST, LAST)
    base = run_backtest(_frame(vals), BranchMeta(), BASELINES, plan)
    origin = plan.selection_origins[3]
    changed = vals.copy()
    changed[(pd.date_range(FIRST, periods=181) > origin)] *= 3  # rewrite the future
    after = run_backtest(_frame(changed), BranchMeta(), BASELINES, plan)
    key = ["method", "split", "origin", "date"]
    a = base[base["origin"] == origin].set_index(key)["forecast"]
    b = after[after["origin"] == origin].set_index(key)["forecast"]
    pd.testing.assert_series_equal(a, b)


def test_a_forecaster_that_peeks_is_rejected():
    def cheat(trusted, closed, cutoff, horizon):  # returns a day at the cutoff: leakage
        idx = pd.date_range(cutoff, periods=horizon, freq="D")
        return pd.DataFrame({"point": 1.0}, index=idx)

    plan = plan_origins(FIRST, LAST)
    with pytest.raises(AssertionError, match="at or before its origin"):
        run_backtest(_frame(_weekly()), BranchMeta(), [ForecastModel("cheat", cheat)], plan)


def test_forecasters_only_receive_history_up_to_the_origin():
    seen = []

    def spy(trusted, closed, cutoff, horizon):
        seen.append((trusted.index.max(), cutoff))
        return seasonal_naive(trusted, closed, cutoff, horizon)

    plan = plan_origins(FIRST, LAST)
    run_backtest(_frame(_weekly()), BranchMeta(), [ForecastModel("spy", spy)], plan)
    assert len(seen) == len(plan.selection_origins) + len(plan.holdout_origins)
    assert all(last_seen <= cutoff for last_seen, cutoff in seen)


# ---------------------------------------------------------------- reproducibility + engine
def test_backtest_is_reproducible():
    rng = np.random.default_rng(7)
    frame = _frame(_weekly() * rng.uniform(0.8, 1.2, 181))
    plan = plan_origins(FIRST, LAST)
    first = summarize(run_backtest(frame, BranchMeta(), BASELINES, plan), plan)
    again = summarize(run_backtest(frame.copy(), BranchMeta(), BASELINES, plan), plan)
    assert [b.model_dump() for b in first] == [b.model_dump() for b in again]


def test_engine_attaches_backtests_on_the_demo_chain(snapshot):
    out = ForecastEngine().run(RunContext(run_id="r", snapshot=snapshot, outputs={}))
    res = ForecastResult.model_validate(out.result)
    assert res.evaluation_status == "backtested"
    for b in res.branches:
        methods = {bt.method: bt for bt in b.backtests}
        assert set(methods) == {"seasonal_naive", "weekday_mean_4w"}
        sn = methods["seasonal_naive"]
        assert sn.folds_selection == 9 and sn.folds_holdout == 6
        assert sn.first_origin is not None and sn.last_origin is not None and sn.last_origin < date(2023, 6, 30)
        assert 0 < (sn.selection_wape or 0) < 40 and 0 < (sn.holdout_wape or 0) < 40  # sane, not a claim


def test_folds_without_enough_usable_history_are_skipped_not_fatal():
    vals = _weekly()
    vals[0] = 0.0  # a zero-total test order on day one ...
    vals[1:70] = np.nan  # ... then 69 days without sales
    plan = plan_origins(FIRST, LAST)
    errors = run_backtest(_frame(vals), BranchMeta(), BASELINES, plan)
    bt = summarize(errors, plan)[0]
    assert errors["origin"].min() > FIRST + pd.Timedelta(days=70)
    assert bt.folds_selection < len(plan.selection_origins) and bt.folds_holdout == len(plan.holdout_origins)


def test_mase_is_the_mean_scaled_error_per_fold():
    rng = np.random.default_rng(3)
    vals = _weekly() * rng.uniform(0.9, 1.1, 181)
    plan = plan_origins(FIRST, LAST)
    errors = run_backtest(_frame(vals), BranchMeta(), [SEASONAL_NAIVE], plan)
    one = errors[errors["origin"] == plan.selection_origins[0]]
    train = pd.Series(vals, index=pd.date_range(FIRST, periods=181))
    train = train[train.index <= plan.selection_origins[0]]
    assert one["scale"].iloc[0] == pytest.approx(mase_scale(train))
    expected = float((errors["abs_error"] / errors["scale"])[errors["split"] == "holdout"].mean())
    assert summarize(errors, plan)[0].holdout_mase == pytest.approx(round(expected, 3))


def test_horizon_is_the_distance_from_the_origin():
    plan = plan_origins(FIRST, LAST)
    errors = run_backtest(_frame(_weekly()), BranchMeta(), [SEASONAL_NAIVE], plan)
    assert ((errors["date"] - errors["origin"]).dt.days == errors["horizon"]).all()
    assert errors["horizon"].between(1, HORIZON_DAYS).all()


def test_a_selection_window_reaching_the_holdout_is_rejected():
    good = plan_origins(FIRST, LAST)
    bad = BacktestPlan(
        (good.holdout_start - pd.Timedelta(days=5),), good.holdout_origins, good.holdout_start, good.horizon
    )
    with pytest.raises(AssertionError, match="reaches into the holdout"):
        run_backtest(_frame(_weekly()), BranchMeta(), BASELINES, bad)


def test_genuine_zero_days_are_scored():
    vals = _weekly()
    vals[175] = np.nan  # no lines, but declared open and the source is complete
    meta = BranchMeta(opens_hour=8, closes_hour=20, data_until=LAST.date())
    errors = run_backtest(_frame(vals), meta, [SEASONAL_NAIVE], plan_origins(FIRST, LAST))
    zero_day = pd.date_range(FIRST, periods=181)[175]
    scored = errors[errors["date"] == zero_day]
    assert len(scored) and (scored["actual"] == 0).all()


def test_closures_are_used_only_once_declared(monkeypatch):
    """Each fold applies closures as known at ITS origin; a closure announced later changes nothing there."""
    import engines.forecast.backtest as bt
    from engines.forecast.closures import apply_declared_closures

    plan = plan_origins(FIRST, LAST)
    origin = plan.holdout_origins[0]
    shut = (origin + pd.Timedelta(days=3)).date()
    meta = BranchMeta(closures=(Closure(shut, declared_on=(origin + pd.Timedelta(days=1)).date()),))
    seen = []

    def spy(forecast, m, as_of):
        out = apply_declared_closures(forecast, m, as_of)
        seen.append((as_of, float(out.loc[pd.Timestamp(shut), "point"]) if pd.Timestamp(shut) in out.index else None))
        return out

    monkeypatch.setattr(bt, "apply_declared_closures", spy)
    run_backtest(_frame(_weekly()), meta, [SEASONAL_NAIVE], plan)
    by_origin = dict(seen)
    assert set(by_origin) == {o.date() for o in (*plan.selection_origins, *plan.holdout_origins)}
    assert by_origin[origin.date()] is not None and by_origin[origin.date()] > 0  # not declared yet: no help
    declared_meta = BranchMeta(closures=(Closure(shut, declared_on=(origin - pd.Timedelta(days=1)).date()),))
    seen.clear()
    run_backtest(_frame(_weekly()), declared_meta, [SEASONAL_NAIVE], plan)
    assert dict(seen)[origin.date()] == 0.0  # declared before: used


def test_the_final_holdout_cannot_influence_selection_scores():
    """F3 chooses on selection scores only. Rewriting every holdout day must leave them unchanged, and the
    holdout scores must move: the holdout is kept for the final confirmation."""
    rng = np.random.default_rng(5)
    vals = _weekly() * rng.uniform(0.9, 1.1, 181)
    plan = plan_origins(FIRST, LAST)
    before = {b.method: b for b in summarize(run_backtest(_frame(vals), BranchMeta(), BASELINES, plan), plan)}
    changed = vals.copy()
    changed[pd.date_range(FIRST, periods=181) >= plan.holdout_start] *= 2.5
    after = {b.method: b for b in summarize(run_backtest(_frame(changed), BranchMeta(), BASELINES, plan), plan)}
    for name in (m.name for m in BASELINES):
        assert (after[name].selection_wape, after[name].selection_mase) == (
            before[name].selection_wape,
            before[name].selection_mase,
        )
        assert [h for h in after[name].horizons if h.split == "selection"] == [
            h for h in before[name].horizons if h.split == "selection"
        ]
        assert after[name].holdout_wape != before[name].holdout_wape


# ---------------------------------------------------------------- the model interface (ready for F2)
def test_a_model_needing_more_history_skips_early_folds_only_for_itself():
    plan = plan_origins(FIRST, LAST)
    hungry = ForecastModel("hungry", seasonal_naive, kind="experimental", min_history_days=120)
    errors = run_backtest(_frame(_weekly()), BranchMeta(), [SEASONAL_NAIVE, hungry], plan)
    first_hungry = errors[errors["method"] == "hungry"]["origin"].min()
    assert errors[errors["method"] == "seasonal_naive"]["origin"].min() == plan.selection_origins[0]
    assert first_hungry > plan.selection_origins[0]
    assert (first_hungry - pd.Timestamp(FIRST)).days + 1 >= 120
