"""Per-branch bias correction (FORECAST_COMPLETE.md, brought forward from the intervals step; engine 0.11.0).

Behind BE_FORECAST_BIAS (see ENABLED for the default). After selection, the served model's point forecast is
multiplied by one factor per branch:

    rows      the served model's own backtest rows (selection and holdout) of the last WINDOW_ORIGINS origins whose
              forecast days are all on or before the cutoff: residuals known at the cutoff, nothing later
    raw       sum(actual) / sum(forecast) over those rows (rows with forecast <= 0 left out)
    shrunk    1 + (raw - 1) * n / (n + SHRINK_ORIGINS), n = the origins used: a young branch stays near 1.0
    factor    shrunk, capped to [1 - CAP, 1 + CAP]; fewer than MIN_ORIGINS origins -> 1.0 (no correction)

The factor applies to whatever candidate is served (also seasonal naive after a live-fit failure, from its own
rows). It never changes which model is served: the holdout gate (rule 7) judges the uncorrected candidates.
Declared closures stay 0 (0 x factor). The published conformal intervals are relative to the point, so they move
with it. The parameters were fixed before any run and are not tuned on any window.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass

import pandas as pd

WINDOW_ORIGINS = 8
SHRINK_ORIGINS = 4
MIN_ORIGINS = 2
CAP = 0.10


def enabled(env: Mapping[str, str]) -> bool:
    return env.get("BE_FORECAST_BIAS", "1") == "1"


# ON by default since engine 0.14.0 (Mohamed, 19 Dec 2026, with the foundation models; added off in 0.11.0;
# CHANGELOG). BE_FORECAST_BIAS=0 restores 0.13.0.
ENABLED = enabled(os.environ)


def config() -> dict[str, object] | bool:
    if not ENABLED:
        return False
    return {"WINDOW_ORIGINS": WINDOW_ORIGINS, "SHRINK_ORIGINS": SHRINK_ORIGINS, "MIN_ORIGINS": MIN_ORIGINS, "CAP": CAP}


@dataclass(frozen=True)
class Correction:
    factor: float
    origins: int
    raw: float | None

    def describe(self) -> str:
        if self.raw is None:
            return f"bias factor 1.0 (only {self.origins} past origins; need {MIN_ORIGINS})"
        return f"bias factor {self.factor:.3f} (raw {self.raw:.3f} over {self.origins} past origins)"


def factor(errors: pd.DataFrame, method: str, cutoff: pd.Timestamp) -> Correction:
    """The served model's correction from its backtest rows known at `cutoff` (see module doc)."""
    rows = errors[(errors["method"] == method) & (errors["forecast"] > 0)]
    if rows.empty:
        return Correction(1.0, 0, None)
    last_day = rows.groupby("origin")["date"].max()
    origins = sorted(last_day[last_day <= cutoff].index)[-WINDOW_ORIGINS:]  # whole windows known at the cutoff
    n = len(origins)
    if n < MIN_ORIGINS:
        return Correction(1.0, n, None)
    used = rows[rows["origin"].isin(origins)]
    raw = float(used["actual"].sum() / used["forecast"].sum())
    shrunk = 1.0 + (raw - 1.0) * n / (n + SHRINK_ORIGINS)
    return Correction(min(max(shrunk, 1.0 - CAP), 1.0 + CAP), n, raw)


def apply(forecast: pd.DataFrame, correction: Correction) -> pd.DataFrame:
    if correction.factor == 1.0:
        return forecast
    return forecast.assign(point=forecast["point"] * correction.factor)
