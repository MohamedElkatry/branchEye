"""Inventory (C-068): stock position, days of cover, reorder point and a suggested order quantity per branch and item,
published to POST /ai/results/inventory. A suggestion list: nothing is ordered (a purchase request stays a draft a
person confirms in .NET).

    BE_INVENTORY   "1": on. Default "0": skipped (.NET does not send stock counts, purchases, items or the BOM yet).

Per branch and item with a stock count or an open order:
  daily demand    the recipe_bom engine's forecast use when it ran (`demand_basis: forecast`), else the average use per day
                  implied by sales x recipe on the branch's own trading days in the last WINDOW_DAYS (`recent_usage`)
  safety stock    Z x the standard deviation of daily use x sqrt(lead time): about 95% of lead times covered
  reorder point   daily demand x lead time + safety stock
  suggested qty   max(0, daily demand x (lead time + REVIEW_DAYS) + safety stock - (on hand + on order)), capped so the
                  stock does not outlive the item's shelf life
  status          no_count (never counted, or the use is unknown: nothing invented), no_demand (in a recipe, not used in
                  the window), stockout_risk (nothing on hand, or not enough to last the lead time, and nothing on order),
                  reorder_now (position at or below the reorder point), over_stock (more on hand than the shelf life lets
                  it sell), else ok
Unknown use, the `text_key` says why: `no_sales` (the branch sent no complete day in the window), `no_recipe` (no recipe of
what the branch sells uses the item), `count_again` (days of sales are missing since the count, `params.missing_days`: they
used between nothing and the usual, and the two ends give different statuses; the same status: published).
A supplier without a lead time: DEFAULT_LEAD_DAYS is used and `params.lead_time_assumed` says so.
Signals: `stockout_risk` (high) and `over_ordering` (medium) per branch and item, for the Insight Builder.
"""

from __future__ import annotations

import math
import os
from typing import Any

import pandas as pd

from connect.text import clean_text
from contracts.common import Period, Scope
from contracts.planned_results import InventoryResult, StockPosition
from contracts.results import EngineRun
from contracts.signals import Signal
from engines.base import Engine, EngineOutput, RunContext
from engines.inventory.stock import KEY, item_info, positions
from engines.rounding import r as _round

WINDOW_DAYS = 28
REVIEW_DAYS = 7  # the order covers the lead time and one week after it
Z = 1.65  # about 95% of lead times without a stockout
DEFAULT_LEAD_DAYS = 2


def enabled() -> bool:
    return os.environ.get("BE_INVENTORY", "0").strip() == "1"


class InventoryEngine(Engine):
    name = "inventory"
    version = "0.2.0"  # demand per own trading day; days missing since the count are unknown, not unused
    depends_on = ()  # recent usage is enough; the forecast reaches it through recipe_bom when that ran
    optional_deps = ("recipe_bom",)
    requires = ("inventory", "bom")
    result_kind = "inventory"

    def run(self, ctx: RunContext) -> EngineOutput:
        if not enabled():
            return EngineOutput(status="skipped", warnings=["inventory: off (BE_INVENTORY is not 1)"])
        snap = ctx.snapshot
        stock = positions(ctx)
        if stock.empty:
            return EngineOutput(status="skipped", warnings=["inventory: no stock counts and no open orders"])
        demand = self._demand(ctx)
        sent = set(ctx.marts.own_days(WINDOW_DAYS)["branch_id"])
        cooks = {b for b, _ in demand}  # branches with a recipe for something they sold
        bom = snap.tables.get("bom")
        in_recipe = set() if bom is None or bom.empty else set(bom["item_id"].astype(str))
        info = item_info(ctx).set_index("item_id")
        period = Period(start=snap.window[0], end=snap.window[1])
        items: list[StockPosition] = []
        signals: list[Signal] = []
        for row in stock.itertuples(index=False):
            b, item = str(row.branch_id), str(row.item_id)
            d = demand.get((b, item), (0.0 if b in cooks and item in in_recipe else None, None, "recent_usage"))
            pos = self._position(b, item, row.on_hand, float(row.on_order), int(row.missing_days), d, info)
            if d[0] is None and pos.on_hand is not None:  # used since the count, nobody knows how much
                left = pos.on_hand if row.count_date >= pd.Timestamp(snap.window[1]) else None
                why = "no_recipe" if b in sent else "no_sales"
                pos = pos.model_copy(update={"on_hand": left, "text_key": f"inventory.{why}"})
            items.append(pos)
            if pos.status in ("stockout_risk", "over_stock"):
                kind = "stockout_risk" if pos.status == "stockout_risk" else "over_ordering"
                signals.append(Signal(
                    type=kind, engine=self.name, engine_version=self.version, tenant_id=snap.tenant_id,
                    scope=Scope(branch_id=b, item_id=item), period=period, metric="days_of_cover",
                    observed=pos.days_of_cover, expected=pos.lead_time_days if kind == "stockout_risk" else pos.shelf_life_days,
                    severity="high" if kind == "stockout_risk" else "medium",
                    confidence=0.8 if pos.on_order is not None else 0.5,  # stock may already be on order (P2-6)
                    details={"on_hand": pos.on_hand, "daily_demand": pos.daily_demand, "suggested_qty": pos.suggested_qty,
                             **{k: True for k in ("on_order_unknown", "safety_stock_unknown") if pos.params.get(k)}},
                    input_snapshot_id=snap.snapshot_id,
                ))  # fmt: skip
        counts: dict[str, int] = {}
        for p in items:
            counts[p.status] = counts.get(p.status, 0) + 1
        result = InventoryResult(
            run=EngineRun(run_id=ctx.run_id, tenant_id=snap.tenant_id, engine_name=self.name,
                          engine_version=self.version, input_snapshot_id=snap.snapshot_id, period=period),
            window_days=WINDOW_DAYS, items=items, counts_by_status=dict(sorted(counts.items())),
            data_origin=snap.capabilities.data_origin or "unknown",
        )  # fmt: skip
        return EngineOutput(data={"inventory": items}, signals=signals, result=result.model_dump(mode="json"))

    @staticmethod
    def _demand(ctx: RunContext) -> dict[tuple[str, str], tuple[float | None, float | None, str]]:
        """(branch, item) -> (daily demand, std of daily use, basis)."""
        out: dict[tuple[str, str], tuple[float | None, float | None, str]] = {}
        usage = ctx.marts.item_usage_daily
        if usage is not None and not usage.empty:
            u = usage.assign(branch_id=usage["branch_id"].astype(str), item_id=usage["item_id"].astype(str),
                             business_date=pd.to_datetime(usage["business_date"]))  # fmt: skip
            own = {
                b: pd.DatetimeIndex(g["business_date"]) for b, g in ctx.marts.own_days(WINDOW_DAYS).groupby("branch_id")
            }
            for (b, item), g in u[u["branch_id"].isin(own)].groupby(KEY):
                series = g.set_index("business_date")["usage_qty"].reindex(own[b], fill_value=0.0)
                out[(str(b), str(item))] = (float(series.mean()), float(series.std(ddof=0)), "recent_usage")
        rb = ctx.upstream("recipe_bom")
        frame = rb.data.get("item_demand") if rb is not None else None
        if frame is not None and not frame.empty:
            for r in frame.itertuples(index=False):
                key = (str(r.branch_id), str(r.item_id))
                out[key] = (float(r.per_day), out.get(key, (None, None, ""))[1], "forecast")
        return out

    @staticmethod
    def _position(
        b: str, item: str, on_hand: float, on_order: float, missing: int, d: tuple[float | None, float | None, str],
        info: pd.DataFrame,
    ) -> StockPosition:  # fmt: skip
        per_day, sd, basis = d
        known = item in info.index
        name = info["name"].get(item) if known else None
        unit = info["unit"].get(item) if known else None
        shelf_raw = info["shelf_life_days"].get(item) if known else None
        lead_raw = info["lead_time_days"].get(item) if known else None
        shelf = int(shelf_raw) if shelf_raw is not None and pd.notna(shelf_raw) else None
        assumed = lead_raw is None or bool(pd.isna(lead_raw))
        lead = DEFAULT_LEAD_DAYS if lead_raw is None or pd.isna(lead_raw) else int(lead_raw)
        # tenant-written text is plain text (P1-12; P1-4 of the 30 Dec review): clean_text maps None and NaN to None
        order_known = not pd.isna(on_order)  # P2-6: without a purchases table, on order is unknown, never 0
        on_order = float(on_order) if order_known else 0.0  # judged as if nothing were on order, and flagged
        unknown = {} if order_known else {"on_order_unknown": True}
        base: dict[str, Any] = dict(branch_id=b, item_id=item, name=clean_text(name), unit=clean_text(unit),
                    on_order=(_round(on_order, 3) or 0.0) if order_known else None,
                    lead_time_days=lead, shelf_life_days=shelf, demand_basis=basis)  # fmt: skip
        if on_hand is None or pd.isna(on_hand):
            return StockPosition(**base, status="no_count", daily_demand=_round(per_day, 3),
                                 text_key="inventory.no_count", params={"item": item, **unknown})  # fmt: skip
        if per_day is None:  # the caller knows why
            return StockPosition(**base, status="no_count", on_hand=_round(on_hand, 3), text_key="inventory.no_sales",
                                 params={"item": item, **unknown})  # fmt: skip
        if per_day <= 0:
            return StockPosition(**base, status="no_demand", on_hand=_round(on_hand, 3), text_key="inventory.no_demand",
                                 params={"item": item, "on_hand": _round(on_hand, 1), **unknown})  # fmt: skip
        # no spread of past daily use (forecast demand, no usage history): safety stock is unknown, never a silent 0;
        # the reorder point is then the lead-time demand only, and the flag says so (P2-6)
        safety = Z * (sd or 0.0) * math.sqrt(lead)
        if sd is None:
            unknown["safety_stock_unknown"] = True
        reorder = per_day * lead + safety
        target = per_day * (lead + REVIEW_DAYS) + safety
        if shelf is not None:
            target = min(target, per_day * shelf)

        def judge(on_hand: float) -> str:
            if shelf is not None and on_hand > per_day * shelf:
                return "over_stock"
            if on_order <= 0 and (on_hand <= 0 or on_hand < per_day * lead):
                return "stockout_risk"
            return "reorder_now" if on_hand + on_order <= reorder else "ok"

        status = judge(on_hand)
        if status != judge(max(0.0, on_hand - missing * per_day)):
            return StockPosition(**base, status="no_count", daily_demand=_round(per_day, 3),
                                 text_key="inventory.count_again",
                                 params={"item": item, "missing_days": missing, **unknown})  # fmt: skip
        suggested = max(0.0, target - (on_hand + on_order))
        cover = on_hand / per_day
        dp = 1 if suggested >= 1 else 3  # grams of a spice are not "0.0 kg"
        to_order = status in ("reorder_now", "stockout_risk")
        published: float | None = (_round(suggested, dp) or 0.0) if to_order else 0.0
        text_key = f"inventory.{status}"
        if to_order and not order_known:  # what is on order is unknown: no quantity, or it may be ordered twice
            published, text_key = None, "inventory.on_order_unknown"
        elif status == "ok" and sd is None:  # ok against the lead-time demand, with no safety margin
            text_key = "inventory.ok_no_safety_stock"
        return StockPosition(
            **base, status=status, on_hand=_round(on_hand, 3), daily_demand=_round(per_day, 3),
            days_of_cover=_round(cover, 1), safety_stock=None if sd is None else _round(safety, 3),
            reorder_point=_round(reorder, 3),
            suggested_qty=published,
            text_key=text_key,
            params={"item": item, "days": _round(cover, 1), "qty": published, "lead_time_days": lead,
                    **({"lead_time_assumed": True} if assumed else {}), **unknown,
                    **({"missing_days": missing} if missing else {})},
        )  # fmt: skip
