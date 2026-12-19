"""Accuracy round 1 (C): a fixed 50/50 blend of the pooled model and the foundation models, `blend_pooled_foundation`.

Behind BE_FORECAST_BLEND=1 (off by default). Per branch and origin:

    blend = WEIGHT x pooled_lightgbm + (1 - WEIGHT) x the mean of the foundation models (foundation.MODELS)

The raw points of each member at the same origin, before baselines.finish (closures, >= 0), which is applied to the
blend. The weight is fixed before any run and never tuned. A branch-origin where any member has no forecast has no
blend (skipped, like a missing member elsewhere). Meant with BE_FORECAST_FOUNDATION_POINT=mean (the point the round
asks for); the point in use is recorded in the config hash. Needs the pooled model on and the foundation extra; the
foundation models are candidates of their own only with BE_FORECAST_FOUNDATION=1.

It is one more candidate in each branch's selection, through the same backtest and holdout gate (rule 7).
"""

from __future__ import annotations

import os
from collections.abc import Mapping, Sequence
from typing import Any

import numpy as np
import pandas as pd

from engines.forecast import foundation
from engines.forecast.baselines import ModelError, finish
from engines.forecast.closures import BranchMeta
from engines.forecast.data_checks import MIN_DAYS_FOR_MODELS
from engines.forecast.foundation import FoundationForecasts
from engines.forecast.pooled import PooledLightGBM

NAME = "blend_pooled_foundation"
WEIGHT = 0.5  # pooled_lightgbm's share; fixed before the first run


def enabled(env: Mapping[str, str]) -> bool:
    return env.get("BE_FORECAST_BLEND", "0") == "1"


# OFF by default (accuracy round 1, CHANGELOG)
ENABLED = enabled(os.environ)


def config() -> dict[str, object]:
    return {
        "WEIGHT": WEIGHT,
        "foundation": {"MODELS": foundation.MODELS, "CONTEXT_DAYS": foundation.CONTEXT_DAYS, "point": foundation.POINT},
    }


class BlendForecasts:
    """The blend over the members' cached fits (each member fits once per origin, shared by every branch)."""

    name = NAME

    def __init__(self, pooled: PooledLightGBM, members: Sequence[FoundationForecasts]) -> None:
        if not members:
            raise ValueError("the blend needs at least one foundation model")
        self.pooled, self.members = pooled, list(members)
        self.metas: dict[str, BranchMeta] = pooled.metas

    @property
    def misses(self) -> int:
        """Origins a foundation member skipped (not preloaded, benchmark workers)."""
        return sum(m.misses for m in self.members)

    def points(self, branch_id: str, origin: pd.Timestamp) -> np.ndarray:
        """Raises InsufficientHistory when a member has no forecast for this branch at this origin."""
        p = self.pooled.points(branch_id, origin)
        f = np.mean([m.points(branch_id, origin)[: len(p)] for m in self.members], axis=0)
        return WEIGHT * p + (1 - WEIGHT) * f

    def model_for(self, branch_id: str, until: pd.Timestamp | None = None) -> Any:
        from engines.forecast.models import ForecastModel

        meta = self.metas.get(branch_id, BranchMeta())

        def forecaster(_usable: pd.Series, closed: list[int], cutoff: pd.Timestamp, horizon: int) -> pd.DataFrame:
            cutoff = pd.Timestamp(cutoff)
            if until is not None and cutoff > pd.Timestamp(until):
                raise AssertionError(f"{NAME} forecast asked at {cutoff} past the allowed origin {until}")
            if horizon > self.pooled.horizon:
                raise ModelError(f"horizon longer than the {NAME} model's")
            pts = self.points(branch_id, cutoff)[:horizon]
            return finish(pts, cutoff, horizon, sorted(set(closed) | set(meta.closed_weekdays)))

        return ForecastModel(NAME, forecaster, "candidate", MIN_DAYS_FOR_MODELS)
