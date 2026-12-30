"""Supplier price comparison (C-048): the same item across suppliers and over time, the gap in money to the cheapest
option, and the estimated saving on the window's purchases. Published to POST /ai/results/supplier-prices. Feeds
Suppliers & Prices (the design's price table per item).

    BE_SUPPLIER_PRICES   "1" (default): on. "0": skipped.

Inputs (.NET ERP data, `item-prices`, `suppliers`, `items`, optional `purchases`): the price in force per item and supplier
on the snapshot's last day (the latest `effective_from` on or before it; a later price is never used), the supplier's
previous price and the change, the gap to the cheapest in money per unit and %. Estimated saving: for each non-cheapest
supplier, quantity bought over the last WINDOW_DAYS days (purchases by delivery date) times its gap per unit; null when the
item has no purchases, or when none is found and part of them came from a supplier without a fresh price (never a guess).
Items with one supplier are listed as not comparable. A price of 0 or less is a price nobody filled in: left out, with a
warning. The AI orders nothing.
C-058: the comparison is the lowest price PER THE ITEM'S UNIT among FRESH prices (at most MAX_PRICE_AGE_DAYS old), a
price comparison and never a "best supplier": pack size, VAT, minimum order, lead time and payment terms are not
compared (`not_compared`). An item with no unit, or fewer than two fresh prices, is not comparable and shows no
cheapest, gap or saving; a stale price is listed with its age.
"""

from __future__ import annotations

import os

import pandas as pd

from connect.text import clean_text
from contracts.common import Period
from contracts.data import money_currency
from contracts.results import (
    EngineRun,
    ItemPriceComparison,
    PricePoint,
    SupplierOption,
    SupplierPriceSummary,
    SupplierPricesResult,
)
from engines.rounding import r as _round
from engines.base import Engine, EngineOutput, RunContext

ENABLED = os.environ.get("BE_SUPPLIER_PRICES", "1").strip() != "0"
WINDOW_DAYS = 28
MAX_HISTORY = 24  # price changes kept per item
MAX_PRICE_AGE_DAYS = 90  # a supplier price older than this (at the snapshot's last day) is stale: shown, never compared


_r = _round


class SupplierPricesEngine(Engine):
    name = "supplier_prices"
    version = "0.1.1"  # 0.1.1: no price of 0; a saving nobody can know is null, not 0
    depends_on = ()
    optional_deps = ()
    requires = ("suppliers",)
    result_kind = "supplier-prices"

    def run(self, ctx: RunContext) -> EngineOutput:
        if not ENABLED:
            return EngineOutput(status="skipped", warnings=["supplier_prices: off (BE_SUPPLIER_PRICES=0)"])
        snap = ctx.snapshot
        prices, items, sup = (snap.tables.get(k) for k in ("item-prices", "items", "suppliers"))
        if prices is None or prices.empty:
            return EngineOutput(status="skipped", warnings=["supplier_prices: no item prices"])
        end = pd.Timestamp(snap.window[1])
        p = prices.assign(item_id=prices["item_id"].astype(str), supplier_id=prices["supplier_id"].astype(str),
                          effective_from=pd.to_datetime(prices["effective_from"]))  # fmt: skip
        p = p[p["effective_from"] <= end].sort_values(["item_id", "supplier_id", "effective_from"])  # no later price
        filled = p["unit_cost"] > 0
        warnings = [] if filled.all() else [f"supplier_prices: {(~filled).sum()} prices of 0 or less left out"]
        p = p[filled]
        names = {} if sup is None else dict(zip(sup["supplier_id"].astype(str), sup["name"].astype(str), strict=True))
        meta = (
            {}
            if items is None
            else items.assign(item_id=items["item_id"].astype(str)).drop_duplicates("item_id").set_index("item_id")
        )
        bought = self._bought(snap.tables.get("purchases"), end)
        out: list[ItemPriceComparison] = []
        for item, g in p.groupby("item_id"):
            out.append(self._item(str(item), g, names, meta, bought, end))
        out.sort(key=lambda c: (-(c.estimated_saving or 0.0), -(c.spread or 0.0), c.item_id))
        known = [c.estimated_saving for c in out if c.estimated_saving is not None]
        summary = SupplierPriceSummary(
            items=len(out), comparable_items=sum(c.comparable for c in out),
            items_with_cheaper_option=sum(c.comparable and (c.spread or 0) > 0 for c in out),
            estimated_saving=_r(sum(known)) if known else None,
            items_without_purchase_data=sum(c.comparable and c.estimated_saving is None for c in out),
            stale_prices=sum(o.stale for c in out for o in c.options),
        )  # fmt: skip
        result = SupplierPricesResult(
            run=EngineRun(run_id=ctx.run_id, tenant_id=snap.tenant_id, engine_name=self.name,
                          engine_version=self.version, input_snapshot_id=snap.snapshot_id,
                          period=Period(start=snap.window[0], end=snap.window[1]), warnings=warnings),
            currency=money_currency(snap.capabilities), window_days=WINDOW_DAYS,
            max_price_age_days=MAX_PRICE_AGE_DAYS, summary=summary, items=out,
            data_origin=snap.capabilities.data_origin or "unknown",
        )  # fmt: skip
        return EngineOutput(data={"supplier_prices": out}, result=result.model_dump(mode="json"), warnings=warnings)

    @staticmethod
    def _bought(purchases: pd.DataFrame | None, end: pd.Timestamp) -> pd.DataFrame | None:
        if purchases is None or purchases.empty:
            return None
        d = purchases.assign(item_id=purchases["item_id"].astype(str), supplier_id=purchases["supplier_id"].astype(str),
                             delivery_date=pd.to_datetime(purchases["delivery_date"]))  # fmt: skip
        d = d[
            d["delivery_date"].between(end - pd.Timedelta(days=WINDOW_DAYS - 1), end)
        ]  # delivered, up to the last day
        return d.groupby(["item_id", "supplier_id"])["qty"].sum().reset_index()

    def _item(self, item: str, g: pd.DataFrame, names: dict[str, str], meta: pd.DataFrame | dict[str, object],
              bought: pd.DataFrame | None, end: pd.Timestamp) -> ItemPriceComparison:  # fmt: skip
        cur = g.groupby("supplier_id").tail(1).set_index("supplier_id")  # the price in force per supplier
        before = (
            g.groupby("supplier_id").nth(-2).set_index("supplier_id")
            if (g.groupby("supplier_id").size() > 1).any()
            else None
        )
        row = meta.loc[item] if isinstance(meta, pd.DataFrame) and item in meta.index else None
        unit = None if row is None or not str(row["unit"]).strip() or pd.isna(row["unit"]) else str(row["unit"])
        age = (end - cur["effective_from"]).dt.days
        fresh = cur[age <= MAX_PRICE_AGE_DAYS]
        reason = (
            "single_supplier"
            if len(cur) < 2
            else "unit_unknown"
            if unit is None
            else "stale_prices"
            if len(fresh) < 2
            else None
        )
        comparable = reason is None
        low = float(fresh["unit_cost"].min()) if comparable else None
        qty = {} if bought is None else dict(bought[bought["item_id"] == item].set_index("supplier_id")["qty"])
        options = []
        for sid, r in cur.sort_values(["unit_cost"]).iterrows():
            prev = float(before.loc[sid, "unit_cost"]) if before is not None and sid in before.index else None
            is_stale = int(age[sid]) > MAX_PRICE_AGE_DAYS
            gap = None if low is None or is_stale else float(r["unit_cost"]) - low
            options.append(SupplierOption(
                supplier_id=str(sid), name=clean_text(names.get(str(sid))), unit_cost=_r(r["unit_cost"], 4) or 0.0,
                effective_from=r["effective_from"].date(), previous_unit_cost=_r(prev, 4),
                change_pct=None if not prev else _r((float(r["unit_cost"]) - prev) / prev * 100, 1),
                gap=None if gap is None else _r(gap, 4) or 0.0,
                gap_pct=None if gap is None or not low else _r(gap / low * 100, 1),
                is_cheapest=gap is not None and gap <= 1e-12, price_age_days=int(age[sid]), stale=is_stale,
                qty_bought=None if bought is None else float(qty.get(str(sid), 0.0)),
            ))  # fmt: skip
        saving = None  # no purchase of this item in the window: unknown, not zero
        if comparable and qty:
            gaps = {o.supplier_id: o.gap for o in options}
            saving = _r(sum(q * (gaps.get(s) or 0.0) for s, q in qty.items()))
            if not saving and any(q > 0 and gaps.get(s) is None for s, q in qty.items()):
                saving = None  # bought at a price nobody can compare today: the same
        history = [PricePoint(supplier_id=str(r["supplier_id"]), effective_from=r["effective_from"].date(),
                              unit_cost=float(r["unit_cost"])) for _, r in g.sort_values("effective_from").tail(MAX_HISTORY).iterrows()]  # fmt: skip
        cheapest = next((o.supplier_id for o in options if o.is_cheapest), None)
        return ItemPriceComparison(
            item_id=item, name=None if row is None else clean_text(row["name"]),
            category=None if row is None else clean_text(row["category"]), unit=clean_text(unit),
            comparable=comparable, not_comparable_reason=reason, cheapest_supplier_id=cheapest,
            spread=_r(max(o.gap or 0.0 for o in options), 4) if comparable else None, options=options, history=history,
            estimated_saving=saving,
        )  # fmt: skip
