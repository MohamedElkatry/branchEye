"""Accuracy round 2 (A): daily-weekly reconciliation of the served forecast (BE_FORECAST_THIEF=1, off by default).

The served daily points of forecast week k (k = 1: horizons 1-7, k = 2: 8-14) are scaled so that the week sums to

    target_k = w_k x W_k + (1 - w_k) x D_k

    D_k       the sum of the served daily points of week k (after the bias correction)
    W_k       a weekly forecast: a level per open day x the open days of week k (days whose daily point is > 0, so
              declared closures stay 0). The level is one of WEEKLY candidates, each the mean of the branch's usable
              values in the last N days up to the origin (at least MIN_DAYS of them): "last_week" (7 days) or
              "last_4_weeks" (28 days)
    selection the weekly candidate with the smallest absolute error of weekly totals on the branch's SELECTION folds
              (the same folds that select the daily model; never the holdout); its W at each selection origin uses
              only usable values up to that origin
    w_k       the least-squares weight of W_k against D_k for week k's actual totals on those folds, clipped to
              [0, 1]; D_k there is the served model's own selection-fold forecast. Fewer than MIN_FOLDS folds with
              both weeks scored: no reconciliation (the branch keeps its daily points)
    scale     target_k / D_k, capped to [1 - CAP, 1 + CAP]; D_k <= 0: week k unchanged

A selection-fold week counts only its scored days (usable actuals): D, W and the actual total are summed over the same
days. The holdout gate (rule 7) judges the unreconciled candidates, as for the bias correction; published intervals are
relative to the point, so they move with it. Parameters fixed before the first run, not tuned.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass

import numpy as np
import pandas as pd

NAME = "thief"
WEEKLY: dict[str, int] = {"last_week": 7, "last_4_weeks": 28}  # candidate -> days in its level window
MIN_DAYS = 4
MIN_FOLDS = 4
CAP = 0.25
WEEK = 7


def enabled(env: Mapping[str, str]) -> bool:
    return env.get("BE_FORECAST_THIEF", "0") == "1"


# OFF by default (accuracy round 2, CHANGELOG)
ENABLED = enabled(os.environ)


def config() -> dict[str, object]:
    return {"WEEKLY": WEEKLY, "MIN_DAYS": MIN_DAYS, "MIN_FOLDS": MIN_FOLDS, "CAP": CAP}


def level(usable: pd.Series, origin: pd.Timestamp, days: int) -> float | None:
    """Mean usable value in the `days` days up to `origin` (None with fewer than MIN_DAYS usable values)."""
    w = usable[(usable.index > origin - pd.Timedelta(days=days)) & (usable.index <= origin)].dropna()
    return float(w.mean()) if len(w) >= MIN_DAYS else None


def _week(horizon: pd.Series | np.ndarray) -> np.ndarray:
    return (np.asarray(horizon) - 1) // WEEK + 1


@dataclass(frozen=True)
class Reconciliation:
    candidate: str | None
    weights: dict[int, float]
    folds: int

    def describe(self) -> str:
        if self.candidate is None:
            return f"weekly reconciliation not used (only {self.folds} selection folds; need {MIN_FOLDS})"
        w = ", ".join(f"week {k} {v:.2f}" for k, v in sorted(self.weights.items()))
        return f"weekly reconciliation with {self.candidate} over {self.folds} selection folds (weights {w})"


def fit(errors: pd.DataFrame, method: str, usable: pd.Series) -> Reconciliation:
    """Pick the weekly candidate and the weights from the served model's selection-fold rows (see module doc)."""
    rows = errors[(errors["method"] == method) & (errors["split"] == "selection")]
    rows = rows.assign(week=_week(rows["horizon"]), open=(rows["forecast"] > 0).astype(int))
    g = rows.groupby(["origin", "week"]).agg(actual=("actual", "sum"), daily=("forecast", "sum"), open=("open", "sum"))
    g = g[g["open"] > 0].reset_index()
    for name, days in WEEKLY.items():
        lv = {o: level(usable, pd.Timestamp(o), days) for o in g["origin"].unique()}
        g[name] = g["origin"].map(lv).astype(float) * g["open"]
    g = g.dropna(subset=list(WEEKLY))
    complete = g.groupby("origin")["week"].nunique()
    g = g[g["origin"].isin(complete[complete == 2].index)]
    folds = int(g["origin"].nunique())
    if folds < MIN_FOLDS:
        return Reconciliation(None, {}, folds)
    candidate = min(WEEKLY, key=lambda c: float((g[c] - g["actual"]).abs().sum()))
    weights: dict[int, float] = {}
    for k, wk in g.groupby("week"):
        d = (wk[candidate] - wk["daily"]).to_numpy()
        r = (wk["actual"] - wk["daily"]).to_numpy()
        den = float(d @ d)
        weights[int(k)] = float(np.clip(d @ r / den, 0.0, 1.0)) if den > 0 else 0.0
    return Reconciliation(candidate, weights, folds)


def apply(forecast: pd.DataFrame, rec: Reconciliation, usable: pd.Series, cutoff: pd.Timestamp) -> pd.DataFrame:
    """Scale each forecast week of `forecast` (index = days after `cutoff`, column point) to its target."""
    if rec.candidate is None:
        return forecast
    lv = level(usable, pd.Timestamp(cutoff), WEEKLY[rec.candidate])
    if lv is None:
        return forecast
    point = forecast["point"].to_numpy(dtype=float).copy()
    horizon = (forecast.index - pd.Timestamp(cutoff)).days.to_numpy()
    week = _week(horizon)
    for k, w in rec.weights.items():
        sel = week == k
        daily = float(point[sel].sum())
        if daily <= 0:
            continue
        target = w * lv * int((point[sel] > 0).sum()) + (1 - w) * daily
        point[sel] *= min(max(target / daily, 1 - CAP), 1 + CAP)
    return forecast.assign(point=point)
