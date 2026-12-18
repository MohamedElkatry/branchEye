"""Step 7b: an equal-weight ensemble candidate, `ensemble` (behind BE_FORECAST_ENSEMBLE=1, off by default).

The mean of one member per group, each group's member chosen POINT IN TIME:

    statistical   the best of auto_ets / theta / auto_arima
    pooled        pooled_lightgbm (pooled.py), when it is a candidate
    foundation    the best of chronos3 / tirex2 (foundation.py), when they are candidates

"Best" at an origin = the lowest mean scaled error (|error| / MASE scale) over the branch's backtest rows whose day is
on or before that origin (their actuals were known then), from its last CHOICE_ORIGINS origins, on the rows every
compared member has. So a holdout origin's choice uses only days before it. With fewer than two groups present the
ensemble does not exist; an origin where a member is missing or no choice can be made is skipped (no rows).

In the backtest the ensemble's rows are built from the members' rows already scored at the same origin (the same
forecasts, closures applied, the same scored days); no member is fitted twice. For the calibration folds and the
live forecast, `model` fits the chosen members at that cutoff. It is one more candidate in the branch's selection,
through the same holdout gate (rule 7).
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from typing import Any

import numpy as np
import pandas as pd

from engines.forecast.baselines import InsufficientHistory, finish
from engines.forecast.foundation import MODELS as FOUNDATION_MODELS
from engines.forecast.pooled import NAME as POOLED

NAME = "ensemble"
STATISTICAL = ("auto_ets", "theta", "auto_arima")
FOUNDATION = tuple(FOUNDATION_MODELS)
CHOICE_ORIGINS = 8
SPLITS = ("selection", "holdout")


def enabled(env: Mapping[str, str]) -> bool:
    return env.get("BE_FORECAST_ENSEMBLE", "0") == "1"


# OFF by default (CHANGELOG, engine 0.10.0)
ENABLED = enabled(os.environ)


def config() -> dict[str, object] | bool:
    if not ENABLED:
        return False
    return {"groups": [list(STATISTICAL), [POOLED], list(FOUNDATION)], "CHOICE_ORIGINS": CHOICE_ORIGINS}


def groups(methods: set[str]) -> list[tuple[str, ...]]:
    """The groups present among the scored methods; [] when the ensemble would have fewer than two members."""
    present = [tuple(m for m in g if m in methods) for g in (STATISTICAL, (POOLED,), FOUNDATION)]
    out = [g for g in present if g]
    return out if len(out) >= 2 and present[0] else []


def best(errors: pd.DataFrame, group: tuple[str, ...], origin: pd.Timestamp) -> str | None:
    """The group's member with the lowest mean scaled error on rows dated on or before `origin` (see module doc)."""
    if len(group) == 1:
        return group[0]
    rows = errors[errors["method"].isin(group) & errors["split"].isin(SPLITS) & (errors["date"] <= origin)]
    if rows.empty:
        return None
    rows = rows[rows["origin"].isin(sorted(rows["origin"].unique())[-CHOICE_ORIGINS:])]
    e = rows.assign(e=rows["abs_error"] / rows["scale"])
    e = e.pivot_table(index=["origin", "date"], columns="method", values="e")
    counts = e.notna().sum()
    e = e[counts.index[counts == counts.max()]].dropna()
    if e.empty:
        return None
    return min(e.columns, key=lambda m: (float(e[m].mean()), m))


def add_rows(errors: pd.DataFrame) -> pd.DataFrame:
    """The backtest rows plus the ensemble's, built from its members' rows at each origin."""
    gs = groups(set(errors["method"]))
    if not gs:
        return errors
    parts = []
    scored = errors[errors["split"].isin(SPLITS)]
    for (_, origin), g in scored.groupby(["split", "origin"]):
        members = [best(errors, grp, origin) for grp in gs]
        if any(m is None for m in members):
            continue
        sub = g[g["method"].isin(members)]
        fc = sub.pivot(index="date", columns="method", values="forecast")
        if set(fc.columns) != set(members):
            continue
        fc = fc.dropna()
        base = sub[sub["method"] == members[0]].set_index("date").loc[fc.index]
        point = fc[members].mean(axis=1)
        parts.append(
            base.assign(method=NAME, forecast=point, abs_error=(base["actual"] - point).abs()).reset_index()[
                errors.columns
            ]
        )
    out = pd.concat([errors, *parts], ignore_index=True) if parts else errors.copy()
    out.attrs = {**errors.attrs, "kinds": {**errors.attrs.get("kinds", {}), NAME: "candidate"}}
    out.attrs.setdefault("failed", [])
    return out


def model(errors: pd.DataFrame, members: Mapping[str, Any]) -> Any:
    """The ensemble as a ForecastModel for the calibration folds and the live forecast: the members chosen at the
    cutoff from the backtest rows (point in time) are fitted there and averaged."""
    from engines.forecast.models import ForecastModel

    gs = groups(set(errors["method"]))

    def forecaster(
        usable: pd.Series, closed: list[int], cutoff: pd.Timestamp, horizon: int, calendar: pd.DataFrame | None = None
    ) -> pd.DataFrame:
        chosen = [best(errors, grp, pd.Timestamp(cutoff)) for grp in gs]
        names = [m for m in chosen if m is not None]
        if not gs or len(names) < len(gs):
            raise InsufficientHistory("no ensemble member can be chosen at this cutoff")
        paths = [members[m].forecast(usable, closed, cutoff, horizon, calendar)["point"].to_numpy() for m in names]
        return finish(np.mean(paths, axis=0), pd.Timestamp(cutoff), horizon, closed)

    return ForecastModel(NAME, forecaster, "candidate", min(m.min_history_days for m in members.values()), True)
