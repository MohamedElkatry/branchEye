"""Forecast accuracy metrics, shared by the backtest (F1), model selection (F3) and intervals (F4).

errors frame: one row per scored forecast day with `actual`, `abs_error` and `scale` (the MASE denominator of
that fold's training data).
"""

from __future__ import annotations

import numpy as np
import pandas as pd

SEASON = 7


def mase_scale(trusted: pd.Series, season: int = SEASON) -> float | None:
    """Mean absolute error of seasonal naive on the training data (pairs of usable days `season` apart)."""
    lagged = trusted.reindex(trusted.index - pd.Timedelta(days=season))
    diffs = np.abs(trusted.to_numpy() - lagged.to_numpy())
    diffs = diffs[~np.isnan(diffs)]
    scale = float(diffs.mean()) if diffs.size else 0.0
    return scale if scale > 0 else None


def wape(errors: pd.DataFrame) -> float | None:
    """Weighted absolute percentage error, in %: sum |error| / sum |actual|. None when every actual is 0."""
    denom = float(errors["actual"].abs().sum())
    return round(float(errors["abs_error"].sum()) / denom * 100, 2) if denom > 0 else None


def mase(errors: pd.DataFrame) -> float | None:
    """Mean of |error| / scale over rows whose fold has a scale (seasonal naive = 1.0 on the training data)."""
    s = errors.dropna(subset=["scale"])
    return round(float((s["abs_error"] / s["scale"]).mean()), 3) if len(s) else None
