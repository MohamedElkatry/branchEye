"""Holdout gate (Mohamed, 17 Dec 2026). 0.7.8 decided on up to 6 holdout periods instead of 3 and ranked the fallback
baselines on the holdout. The 0.7.8 code review found that ranking tunes on the holdout (CLAUDE.md rule 7) and could
serve an unstable baseline, so 0.7.9 ranks the fallback on the selection folds (stable baselines only) and keeps the
holdout as pass/fail. The long holdout needs at least 8 selection folds left. Tests failed first."""

from __future__ import annotations

import pandas as pd

from engines.forecast.backtest import plan_origins
from engines.forecast.selection import select_model

KINDS = {
    "seasonal_naive": "baseline",
    "weekday_mean_4w": "baseline",
    "rolling_average_7d": "baseline",
    "naive": "baseline",
    "auto_ets": "candidate",
}


def _errors(selection: dict[str, float], holdout: dict[str, float], folds: int = 6, hold: int = 6) -> pd.DataFrame:
    rows = []
    for method, err in selection.items():
        for k in range(folds):
            o = pd.Timestamp("2023-01-01") + pd.Timedelta(days=7 * k)
            rows.append((method, "selection", o, o + pd.Timedelta(days=1), 1, 100.0, 100.0 + err, err, 10.0))
    for method, err in holdout.items():
        for k in range(hold):
            o = pd.Timestamp("2023-05-01") + pd.Timedelta(days=7 * k)
            rows.append((method, "holdout", o, o + pd.Timedelta(days=1), 1, 100.0, 100.0 + err, err, 10.0))
    cols = ["method", "split", "origin", "date", "horizon", "actual", "forecast", "abs_error", "scale"]
    e = pd.DataFrame(rows, columns=cols)
    e.attrs["failed"] = []
    return e


def test_the_holdout_never_ranks_the_fallback():
    """auto_ets fails the gate; the best baseline on the selection folds (rolling average) fails it too. weekday_mean_4w
    is better than seasonal naive on the holdout, but picking it there would tune on the holdout: seasonal naive."""
    sel = select_model(
        _errors(
            {"auto_ets": 5, "rolling_average_7d": 6, "weekday_mean_4w": 7, "seasonal_naive": 10},
            {"auto_ets": 12, "rolling_average_7d": 11, "weekday_mean_4w": 8, "seasonal_naive": 10},
        ),
        KINDS,
    )
    assert sel.served == "seasonal_naive" and sel.decision == "seasonal_naive"


def test_a_failed_gate_falls_back_to_the_best_stable_baseline_on_the_selection_folds():
    sel = select_model(
        _errors(
            {"auto_ets": 5, "rolling_average_7d": 6, "weekday_mean_4w": 7, "seasonal_naive": 10},
            {"auto_ets": 12, "rolling_average_7d": 9, "weekday_mean_4w": 8, "seasonal_naive": 10},
        ),
        KINDS,
    )
    assert sel.served == "rolling_average_7d" and sel.decision == "fallback_baseline"


def test_an_unstable_baseline_is_never_served():
    """naive loses to seasonal naive on every selection fold (unstable); winning the holdout must not serve it."""
    sel = select_model(
        _errors({"auto_ets": 7, "naive": 12, "seasonal_naive": 10}, {"auto_ets": 12, "naive": 9, "seasonal_naive": 10}),
        KINDS,
    )
    assert sel.served == "seasonal_naive"


def test_seasonal_naive_is_served_when_it_is_the_best_baseline_on_the_holdout():
    sel = select_model(
        _errors(
            {"auto_ets": 5, "weekday_mean_4w": 7, "seasonal_naive": 10},
            {"auto_ets": 12, "weekday_mean_4w": 11, "seasonal_naive": 10},
        ),
        KINDS,
    )
    assert sel.served == "seasonal_naive"


def test_a_long_history_gets_six_holdout_periods():
    first, last = pd.Timestamp("2022-01-01"), pd.Timestamp("2023-06-30")
    plan = plan_origins(first, last)
    assert len(plan.holdout_origins) == 6
    assert all(o + pd.Timedelta(days=14) <= last for o in plan.holdout_origins)
    assert all(o + pd.Timedelta(days=14) < plan.holdout_start for o in plan.selection_origins)


def test_a_young_branch_uses_as_many_holdout_periods_as_history_allows():
    """A bigger holdout must leave at least 8 selection folds (room for skipped folds above MIN_SHARED_FOLDS);
    otherwise the 3-fold holdout, as before 0.7.8, so a branch of 150-165 days keeps its selection folds."""
    first = pd.Timestamp("2023-01-01")
    for days, expected in ((98, 3), (126, 3), (150, 3), (160, 3), (165, 5), (170, 6), (200, 6)):
        plan = plan_origins(first, first + pd.Timedelta(days=days - 1))
        assert plan is not None and len(plan.holdout_origins) == expected, (days, len(plan.holdout_origins))


def test_the_smallest_holdout_scales_with_the_horizon():
    first = pd.Timestamp("2023-01-01")
    plan = plan_origins(first, first + pd.Timedelta(days=159), horizon=35)
    assert plan is not None and len(plan.holdout_origins) == 3
