"""Forecast F2: every model (5 baselines, AutoETS / Theta / AutoARIMA, 2 experimental) behind one interface and
through one backtest. Shared rules checked for every model: one finite non-negative point per future day,
deterministic, no look-ahead, 0 on declared closed weekdays, missing data never turned into 0."""

from datetime import date

import numpy as np
import pandas as pd
import pytest

from contracts.results import ForecastResult
from engines.base import RunContext
from engines.forecast.backtest import HORIZON_DAYS, plan_origins, run_backtest, summarize
from engines.forecast.baselines import ModelError, drift, naive, rolling_average
from engines.forecast.candidates import MAX_FILLED_SHARE, regular_series
from engines.forecast.closures import BranchMeta
from engines.forecast.engine import ForecastEngine
from engines.forecast.models import BASELINES, CANDIDATES, EXPERIMENTAL, SERVED_MODEL, STATISTICAL, ForecastModel
from tests.synthetic_coffee_chain import needs_real_demo_data

CUT = pd.Timestamp("2023-06-30")
H = HORIZON_DAYS


def _history(days: int = 150, seed: int = 0, trend: float = 2.0) -> pd.Series:
    idx = pd.date_range(end=CUT, periods=days, freq="D")
    rng = np.random.default_rng(seed)
    base = 1000 + trend * np.arange(days) + 150 * np.sin(2 * np.pi * idx.day_of_week / 7)
    return pd.Series(base * rng.uniform(0.95, 1.05, days), index=idx)


def _frame(values: pd.Series) -> pd.DataFrame:
    v = values.to_numpy(dtype=float)
    return pd.DataFrame(
        {
            "value": v,
            "lines": np.where(np.isnan(v), 0.0, 10.0),
            "positive_amount": np.nan_to_num(v.clip(0)),
            "negative_amount": 0.0,
            "first_hour": 8.0,
            "last_hour": 20.0,
        },
        index=values.index,
    )


ALL = list(CANDIDATES.values())
IDS = [m.name for m in ALL]


# ---------------------------------------------------------------- registry
def test_registry_has_the_mandatory_baselines_and_the_f2_candidates():
    assert {m.name for m in BASELINES} == {"naive", "seasonal_naive", "rolling_average_7d", "drift", "weekday_mean_4w"}
    assert {m.name for m in STATISTICAL} == {"auto_ets", "theta", "auto_arima"}
    assert {m.name for m in EXPERIMENTAL} == {"lightgbm_detrended", "ridge_fourier"}
    assert {m.kind for m in BASELINES} == {"baseline"} and {m.kind for m in STATISTICAL} == {"candidate"}
    assert {m.kind for m in EXPERIMENTAL} == {"experimental"}
    assert len(CANDIDATES) == len(BASELINES) + len(STATISTICAL) + len(EXPERIMENTAL)  # names are unique
    assert SERVED_MODEL.name == "seasonal_naive"
    assert all(m.min_history_days >= 56 for m in (*STATISTICAL, *EXPERIMENTAL))


# ---------------------------------------------------------------- shared rules, every model
@pytest.mark.parametrize("model", ALL, ids=IDS)
def test_one_finite_non_negative_point_per_future_day(model: ForecastModel):
    fc = model.forecast(_history(), [], CUT, H)
    assert list(fc.index) == list(pd.date_range(CUT + pd.Timedelta(days=1), periods=H))
    assert np.isfinite(fc["point"]).all() and (fc["point"] >= 0).all()
    assert fc["point"].between(500, 2500).all()  # sane on a ~1,000-1,450 series, not an accuracy claim


@pytest.mark.parametrize("model", ALL, ids=IDS)
def test_deterministic(model: ForecastModel):
    a = model.forecast(_history(), [], CUT, H)
    b = model.forecast(_history(), [], CUT, H)
    pd.testing.assert_frame_equal(a, b)


@pytest.mark.parametrize("model", ALL, ids=IDS)
def test_no_look_ahead(model: ForecastModel):
    h = _history(170)
    cutoff = CUT - pd.Timedelta(days=20)
    before = model.forecast(h, [], cutoff, H)
    changed = h.copy()
    changed[changed.index > cutoff] = 1e7
    pd.testing.assert_frame_equal(model.forecast(changed, [], cutoff, H), before)


@pytest.mark.parametrize("model", ALL, ids=IDS)
def test_declared_closed_weekday_is_zero(model: ForecastModel):
    h = _history()
    h = h[h.index.day_of_week != 6]  # declared closed on Sundays: no usable Sundays
    fc = model.forecast(h, [6], CUT, H)
    assert (fc.loc[fc.index.day_of_week == 6, "point"] == 0).all()
    assert (fc.loc[fc.index.day_of_week != 6, "point"] > 0).all()


# ---------------------------------------------------------------- mandatory baselines, by hand
def test_naive_rolling_average_and_drift_by_hand():
    idx = pd.date_range(end=CUT, periods=10, freq="D")
    h = pd.Series(np.arange(100.0, 200.0, 10.0), index=idx)  # 100, 110, ..., 190
    assert (naive(h, [], CUT, 3)["point"] == 190.0).all()
    assert (rolling_average(h, [], CUT, 3)["point"] == np.mean([130, 140, 150, 160, 170, 180, 190])).all()
    assert list(drift(h, [], CUT, 3)["point"]) == [200.0, 210.0, 220.0]  # +10 per day


def test_drift_counts_days_from_the_last_usable_day():
    idx = pd.date_range(end=CUT - pd.Timedelta(days=2), periods=10, freq="D")
    h = pd.Series(np.arange(100.0, 200.0, 10.0), index=idx)  # last usable day is 2 days before the cutoff
    assert list(drift(h, [], CUT, 2)["point"]) == [220.0, 230.0]


# ---------------------------------------------------------------- regular series for statistical models
def test_gaps_get_the_last_same_weekday_value_never_zero():
    h = _history(70)
    gap = h.index[-10]
    y = regular_series(h.drop(gap), [], CUT)
    assert y[gap] == h[gap - pd.Timedelta(days=7)] and y[gap] > 0
    assert y.index.freq == "D" and y.index[-1] == CUT


def test_declared_closed_weekdays_are_true_zeros_in_the_series():
    h = _history(70)
    y = regular_series(h[h.index.day_of_week != 6], [6], CUT)
    assert (y[y.index.day_of_week == 6] == 0).all()


def test_too_many_gaps_is_a_model_error():
    h = _history(70)
    keep = np.arange(len(h)) % 3 != 0  # a third of the days missing
    assert 1 - keep.mean() > MAX_FILLED_SHARE
    with pytest.raises(ModelError, match="no usable value"):
        regular_series(h[keep], [], CUT)


def test_auto_arima_rebuilds_sales_from_weekly_differences():
    """On a clean weekly pattern the forecast must be that pattern (in sales, not in weekly differences)."""
    idx = pd.date_range(end=CUT, periods=120, freq="D")
    pattern = pd.Series(1000.0 + 100.0 * idx.day_of_week, index=idx)
    noisy = pattern * np.random.default_rng(1).uniform(0.99, 1.01, 120)
    fc = CANDIDATES["auto_arima"].forecast(noisy, [], CUT, 7)
    expected = 1000.0 + 100.0 * fc.index.day_of_week
    assert np.allclose(fc["point"], expected, rtol=0.03)


# ---------------------------------------------------------------- one evaluation interface
def test_every_model_goes_through_the_same_backtest():
    h = _history(181)
    plan = plan_origins(h.index[0], h.index[-1])
    errors = run_backtest(_frame(h), BranchMeta(), ALL, plan)
    scores = {b.method: b for b in summarize(errors, plan)}
    assert set(scores) == set(CANDIDATES)
    assert all(scores[m.name].model_kind == m.kind and scores[m.name].failed_folds == 0 for m in ALL)
    folds = {name: set(map(tuple, g[["split", "origin", "date"]].to_numpy())) for name, g in errors.groupby("method")}
    same = [m.name for m in ALL if m.min_history_days <= 56]
    assert len({frozenset(folds[n]) for n in same}) == 1  # same history need -> exactly the same folds
    lgbm = scores["lightgbm_detrended"]
    assert lgbm.folds_holdout == scores["seasonal_naive"].folds_holdout
    assert lgbm.folds_selection < scores["seasonal_naive"].folds_selection  # needs 98 days: later folds only


def test_a_failing_model_only_loses_its_own_folds():
    def flaky(trusted, closed, cutoff, horizon):
        if cutoff.day % 2:
            raise ModelError("did not converge")
        return naive(trusted, closed, cutoff, horizon)

    h = _history(181)
    plan = plan_origins(h.index[0], h.index[-1])
    models = [CANDIDATES["seasonal_naive"], ForecastModel("flaky", flaky, "candidate")]
    errors = run_backtest(_frame(h), BranchMeta(), models, plan)
    scores = {b.method: b for b in summarize(errors, plan)}
    all_origins = len(plan.selection_origins) + len(plan.holdout_origins)
    assert scores["seasonal_naive"].failed_folds == 0
    assert scores["seasonal_naive"].folds_selection + scores["seasonal_naive"].folds_holdout == all_origins
    flaky_scored = scores["flaky"].folds_selection + scores["flaky"].folds_holdout
    assert scores["flaky"].failed_folds > 0 and flaky_scored + scores["flaky"].failed_folds == all_origins


def test_a_bug_in_a_model_is_not_hidden():
    def broken(trusted, closed, cutoff, horizon):
        raise KeyError("programming error")

    h = _history(181)
    with pytest.raises(KeyError):
        run_backtest(_frame(h), BranchMeta(), [ForecastModel("broken", broken)], plan_origins(h.index[0], h.index[-1]))


# ---------------------------------------------------------------- the engine, every model, demo chain
@pytest.fixture(scope="module")
def full_run(snapshot):
    return ForecastEngine().run(RunContext(run_id="run_f2", snapshot=snapshot, outputs={}))


def test_engine_scores_every_model_on_every_branch(full_run):
    res = ForecastResult.model_validate(full_run.result)
    assert full_run.status == "completed" and res.evaluation_status == "backtested"
    for b in res.branches:
        scores = {bt.method: bt for bt in b.backtests}
        assert set(scores) == set(CANDIDATES)
        assert all(bt.failed_folds == 0 and bt.selection_mase is not None for bt in b.backtests)
        assert b.selection is not None and b.model == b.selection.served


@needs_real_demo_data  # exact facts of the real demo file
def test_engine_f2_does_not_change_the_f1_baseline_scores(full_run):
    """Adding models must not move any existing score (same folds, same data)."""
    res = ForecastResult.model_validate(full_run.result)
    holdout = {(b.branch_id, bt.method): bt.holdout_wape for b in res.branches for bt in b.backtests}
    got = {(b, m): holdout[(b, m)] for b in ("3", "5", "8") for m in ("seasonal_naive", "weekday_mean_4w")}
    assert got == {  # 6 holdout folds since 0.7.8
        ("3", "seasonal_naive"): 16.63,
        ("3", "weekday_mean_4w"): 14.93,
        ("5", "seasonal_naive"): 16.71,
        ("5", "weekday_mean_4w"): 14.9,
        ("8", "seasonal_naive"): 20.35,
        ("8", "weekday_mean_4w"): 16.64,
    }


def test_engine_with_every_model_is_deterministic(full_run, snapshot):
    again = ForecastEngine().run(RunContext(run_id="run_f2", snapshot=snapshot, outputs={}))
    strip = lambda r: {k: v for k, v in r.items() if k != "run"}  # noqa: E731
    assert strip(again.result) == strip(full_run.result)
    assert date.fromisoformat(full_run.result["points"][0]["date"]) == date(2023, 7, 1)
