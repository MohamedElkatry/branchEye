"""Recipe / BOM (C-069): expected ingredient use per branch for the next HORIZON_DAYS, from the net-sales forecast and
the branch's own recipes, and a waste risk for short shelf-life items, published to POST /ai/results/item-demand.

    BE_RECIPE_BOM   "1": on. Default "0": skipped (.NET does not send the BOM, items, stock counts or purchases yet).

Item demand (`basis: sales_intensity`): over the branch's own trading days in the last WINDOW_DAYS final days, each item's
use implied by sales x recipe (data/marts.py theoretical usage) per unit of the branch's net sales, times the net sales
the forecast expects. An item with more returned than sold in the window: left out, nothing can be read from it. The
forecast publishes net sales per branch-day, not per product, so the product mix of the window is carried forward:
an estimate, said so in `basis`. Products sold with no BOM line are not exploded; their share of sales is published
(`products_without_recipe_pct`) so the reader knows how much is not covered.
Waste risk: an item with a shelf life whose stock on hand (engines/inventory/stock.py) is more than the forecast use
over that shelf life: the excess is `waste_risk_qty`. No count, no shelf life: nothing is said about waste. Days of
sales missing since the count are taken as days of usual use, so no risk is said about stock that may be gone.
The inventory engine reads `data["item_demand"]`. Cost = expected quantity x the item's price in force on the last
day (item prices, else the item's base unit cost); unknown stays null.
"""

from __future__ import annotations

import os

import pandas as pd

from connect.text import clean_text
from contracts.common import Period
from contracts.planned_results import ItemDemand, RecipeBomResult
from contracts.results import EngineRun
from engines.base import Engine, EngineOutput, RunContext
from engines.inventory.stock import KEY, item_info, positions
from engines.rounding import UNIT_COST_DP
from engines.rounding import r as _round

WINDOW_DAYS = 28
HORIZON_DAYS = 7


def enabled() -> bool:
    return os.environ.get("BE_RECIPE_BOM", "0").strip() == "1"


def forecast_sales(ctx: RunContext) -> pd.DataFrame | None:
    """branch_id, date, point: the net-sales forecast's first HORIZON_DAYS days, or None."""
    fc = ctx.upstream("forecast")
    daily = fc.data.get("daily") if fc is not None else None
    if daily is None or daily.empty:
        return None
    d = daily.assign(branch_id=daily["branch_id"].astype(str), date=pd.to_datetime(daily["date"]))
    if "target" in d:
        d = d[d["target"].astype(str) == "net_sales"]
    if "horizon_days" in d:
        d = d[d["horizon_days"] <= HORIZON_DAYS]
    return d[["branch_id", "date", "point"]]


class RecipeBomEngine(Engine):
    name = "recipe_bom"
    version = "0.2.0"  # use and sales from the same days of the branch; exact per_day for the inventory engine
    depends_on = ("forecast",)
    optional_deps = ()
    requires = ("bom",)
    result_kind = "item-demand"

    def run(self, ctx: RunContext) -> EngineOutput:
        if not enabled():
            return EngineOutput(status="skipped", warnings=["recipe_bom: off (BE_RECIPE_BOM is not 1)"])
        m, snap = ctx.marts, ctx.snapshot
        usage = m.item_usage_daily
        fc = forecast_sales(ctx)
        if usage is None or usage.empty:
            return EngineOutput(status="skipped", warnings=["recipe_bom: no recipe usage (no BOM lines matched sales)"])
        if fc is None or fc.empty:
            return EngineOutput(status="skipped", warnings=["recipe_bom: no net-sales forecast this run"])
        own = m.own_days(WINDOW_DAYS)
        sales = own.groupby("branch_id")["net_sales"].sum()
        days = own.groupby("branch_id").size()
        u = usage.assign(branch_id=usage["branch_id"].astype(str), item_id=usage["item_id"].astype(str),
                         business_date=pd.to_datetime(usage["business_date"]))  # fmt: skip
        u = u.merge(own[["branch_id", "business_date"]]).groupby(KEY, as_index=False)["usage_qty"].sum()
        u = u[u["usage_qty"] >= 0]
        horizon = fc.groupby("branch_id").agg(expected_sales=("point", "sum"), horizon_days=("date", "nunique"))
        u = u[u["branch_id"].isin(horizon.index) & u["branch_id"].isin(sales[sales > 0].index)]
        info = item_info(ctx).set_index("item_id")
        price = self._prices(ctx, info)
        stock = positions(ctx).set_index(KEY)
        items: list[ItemDemand] = []
        exact: list[float] = []
        for row in u.itertuples(index=False):
            b, item = str(row.branch_id), str(row.item_id)
            intensity = row.usage_qty / float(sales[b])
            h = int(horizon.at[b, "horizon_days"])
            expected = intensity * float(horizon.at[b, "expected_sales"])
            per_day = expected / h if h else 0.0
            cost = price.get(item)
            unit = info["unit"].get(item) if item in info.index else None
            shelf_raw = info["shelf_life_days"].get(item) if item in info.index else None
            shelf = None if shelf_raw is None or pd.isna(shelf_raw) else int(shelf_raw)
            at = stock.loc[(b, item)] if (b, item) in stock.index else None
            on_hand = None if at is None else at["on_hand"] - at["missing_days"] * per_day  # the least there can be
            status, risk = "ok", None
            if shelf is None:
                status = "no_shelf_life"
            elif on_hand is not None and pd.notna(on_hand) and on_hand > per_day * shelf:
                status, risk = "waste_risk", on_hand - per_day * shelf
            exact.append(per_day)
            items.append(ItemDemand(
                branch_id=b, item_id=item, unit=clean_text(unit),  # tenant text is plain text (P1-12, P1-4)
                horizon_days=h, expected_qty=_round(expected, 3) or 0.0, per_day=_round(per_day, 3) or 0.0,
                recent_per_day=_round(row.usage_qty / max(int(days[b]), 1), 3) or 0.0,
                unit_cost=_round(cost, UNIT_COST_DP), expected_cost=_round(None if cost is None else cost * expected),
                status=status, waste_risk_qty=_round(risk, 3),
                text_key=f"recipe_bom.{status}",
                params={"item": item, "qty": _round(expected, 1), "days": h,
                        **({"waste_qty": _round(risk, 1), "shelf_life_days": shelf} if risk is not None else {})},
            ))  # fmt: skip
        frame = pd.DataFrame([i.model_dump() for i in items]).assign(per_day=exact)  # not rounded: 0.4 g is a use
        result = RecipeBomResult(
            run=EngineRun(run_id=ctx.run_id, tenant_id=snap.tenant_id, engine_name=self.name,
                          engine_version=self.version, input_snapshot_id=snap.snapshot_id,
                          period=Period(start=snap.window[0], end=snap.window[1])),
            horizon_days=HORIZON_DAYS,
            items=items,
            products_without_recipe_pct=self._uncovered(ctx, own),
            data_origin=snap.capabilities.data_origin or "unknown",
        )  # fmt: skip
        return EngineOutput(data={"item_demand": frame}, result=result.model_dump(mode="json"))

    @staticmethod
    def _prices(ctx: RunContext, info: pd.DataFrame) -> dict[str, float]:
        """The unit cost in force on the snapshot's last day: item prices, else the item's base cost. Unknown: absent."""
        out = {str(k): float(v) for k, v in info["base_unit_cost"].items() if pd.notna(v)}
        wide = ctx.marts.item_price_wide
        if wide is not None and not wide.empty:
            last = wide.ffill().iloc[-1]
            out.update({str(k): float(v) for k, v in last.items() if pd.notna(v)})
        return out

    @staticmethod
    def _uncovered(ctx: RunContext, own: pd.DataFrame) -> float | None:
        s = ctx.marts.sales[["branch_id", "business_date", "product_id", "net_amount"]].astype({"branch_id": str})
        s = s.merge(own[["branch_id", "business_date"]])
        total = float(s["net_amount"].sum())
        if total <= 0:
            return None
        covered = s["product_id"].astype(str).isin({str(p) for p in ctx.marts.recipe_products})
        return _round(float(s.loc[~covered, "net_amount"].sum()) / total * 100, 1)
