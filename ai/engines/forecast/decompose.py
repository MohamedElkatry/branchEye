"""Step 5a: net sales as orders x AOV, `orders_x_aov` (docs/plans/FORECAST_COMPLETE.md, step 5 detailed plan).

One more net_sales candidate, built from two forecasts made separately per branch and origin:

    orders  the step 7 pooled LightGBM (pooled.py, same settings and switches) fitted on the tenant's ORDERS, with
            its own fits cached per origin, like the net_sales pooled model
    AOV     net_sales / orders on the branch's days where both are usable and orders > 0 (a day with no orders has
            no AOV: unknown, never 0 or inf; rule 6), point in time; each future day = the mean of the last
            AOV_WEEKS same-weekday values (baselines.weekday_mean)
    point   orders x AOV; baselines.finish (finite, >= 0, declared closures 0)

It goes through the same backtest, selection and holdout gate as every other candidate, so it is served only where
it beats seasonal naive on the holdout (rule 7). These choices were fixed before the first benchmark run, not tuned.

BE_FORECAST_ORDERS_AOV=1 turns it on. OFF by default (CHANGELOG, engine 0.12.0). It needs an `orders` column in
branch_daily; a branch without orders is skipped (InsufficientHistory), not failed. Publishing orders and AOV as
their own results is step 5b (contract C-002), not this module.
"""

from __future__ import annotations

import os
from collections.abc import Mapping

import numpy as np
import pandas as pd

from engines.forecast.baselines import InsufficientHistory, weekday_mean
from engines.forecast.closures import BranchMeta
from engines.forecast import pooled
from engines.forecast.pooled import OPTIONS, PooledLightGBM, PooledOptions, usable_at

NAME = "orders_x_aov"
AOV_WEEKS = 4


def enabled(env: Mapping[str, str]) -> bool:
    return env.get("BE_FORECAST_ORDERS_AOV", "0") == "1"


ENABLED = enabled(os.environ)


def config() -> dict[str, object] | bool:
    """For the config hash (versioning.py): off, it changes nothing. On, it records the orders model's settings too,
    whatever BE_FORECAST_POOLED_LGBM says."""
    return {"AOV_WEEKS": AOV_WEEKS, "orders_model": pooled.settings()} if ENABLED else False


def aov_history(orders: pd.DataFrame, sales: pd.DataFrame, meta: BranchMeta, origin: pd.Timestamp) -> pd.Series:
    """date -> AOV on the days known at the origin with usable net sales and usable orders > 0."""
    o, s = usable_at(orders, meta, origin), usable_at(sales, meta, origin)
    o = o[o > 0]
    days = o.index.intersection(s.index)
    return (s[days] / o[days]).sort_index()


class OrdersTimesAOV(PooledLightGBM):
    """The pooled model over the ORDERS frames (fits, cache and preload inherited), plus each branch's net_sales
    frame for AOV. The inherited model_for gives the net_sales candidate; only its points differ."""

    name = NAME

    def __init__(
        self,
        orders: Mapping[str, pd.DataFrame],
        sales: Mapping[str, pd.DataFrame],
        metas: Mapping[str, BranchMeta],
        options: PooledOptions = OPTIONS,
    ) -> None:
        super().__init__(orders, metas, options)
        self.sales = dict(sales)

    def branch_points(self, branch_id: str, meta: BranchMeta, cutoff: pd.Timestamp, horizon: int) -> np.ndarray:
        if branch_id not in self.frames or branch_id not in self.sales:
            raise InsufficientHistory(f"{NAME}: no orders for this branch")
        aov = aov_history(self.frames[branch_id], self.sales[branch_id], meta, cutoff)
        if aov.empty:
            raise InsufficientHistory(f"{NAME}: no day with known AOV before {cutoff.date()}")
        try:
            orders = self.points(branch_id, cutoff)[:horizon]
        except InsufficientHistory as exc:
            raise InsufficientHistory(f"{NAME}: no orders forecast for this branch at {cutoff.date()}") from exc
        return orders * weekday_mean(aov, [], cutoff, horizon, AOV_WEEKS)["point"].to_numpy()
