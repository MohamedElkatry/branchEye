"""Supplier price comparison (C-048): the same item across suppliers and over time, the gap in money to the cheapest
option, and the estimated saving on the window's purchases. Published to POST /ai/results/supplier-prices. Feeds
Suppliers & Prices (the design's price table per item).

    BE_SUPPLIER_PRICES   "1" (default): on. "0": skipped.

Inputs (.NET ERP data, `item-prices`, `suppliers`, `items`, optional `purchases`): the price in force per item and supplier
on the snapshot's last day (the latest `effective_from` on or before it; a later price is never used), the supplier's
previous price and the change, the gap to the cheapest in money per unit and %. Estimated saving: for each non-cheapest
supplier, quantity bought over the last WINDOW_DAYS days (purchases by delivery date) times its gap per unit; null when the
item has no purchases (never a guess). Items with one supplier are listed as not comparable. The AI orders nothing.
"""

from __future__ import annotations

import os

import pandas as pd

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
from engines.base import Engine, EngineOutput, RunContext

ENABLED = os.environ.get("BE_SUPPLIER_PRICES", "1").strip() != "0"
WINDOW_DAYS = 28
MAX_HISTORY = 24  # price changes kept per item


def _r(v: float | None, n: int = 2) -> float | None:
    return None if v is None or pd.isna(v) else round(float(v), n)


class SupplierPricesEngine(Engine):
    name = "supplier_prices"
    version = "0.1.0"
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
        names = {} if sup is None else dict(zip(sup["supplier_id"].astype(str), sup["name"].astype(str), strict=True))
        meta = (
            {}
            if items is None
            else items.assign(item_id=items["item_id"].astype(str)).drop_duplicates("item_id").set_index("item_id")
        )
        bought = self._bought(snap.tables.get("purchases"), end)
        out: list[ItemPriceComparison] = []
        for item, g in p.groupby("item_id"):
            out.append(self._item(str(item), g, names, meta, bought))
        out.sort(key=lambda c: (-(c.estimated_saving or 0.0), -(c.spread or 0.0), c.item_id))
        known = [c.estimated_saving for c in out if c.estimated_saving is not None]
        summary = SupplierPriceSummary(
            items=len(out), comparable_items=sum(c.comparable for c in out),
            items_with_cheaper_option=sum(c.comparable and (c.spread or 0) > 0 for c in out),
            estimated_saving=_r(sum(known)) if known else None,
            items_without_purchase_data=sum(c.comparable and c.estimated_saving is None for c in out),
        )  # fmt: skip
        result = SupplierPricesResult(
            run=EngineRun(run_id=ctx.run_id, tenant_id=snap.tenant_id, engine_name=self.name,
                          engine_version=self.version, input_snapshot_id=snap.snapshot_id,
                          period=Period(start=snap.window[0], end=snap.window[1])),
            currency=money_currency(snap.capabilities), window_days=WINDOW_DAYS, summary=summary, items=out,
            data_origin=snap.capabilities.data_origin or "unknown",
        )  # fmt: skip
        return EngineOutput(data={"supplier_prices": out}, result=result.model_dump(mode="json"))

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
              bought: pd.DataFrame | None) -> ItemPriceComparison:  # fmt: skip
        cur = g.groupby("supplier_id").tail(1).set_index("supplier_id")  # the price in force per supplier
        before = (
            g.groupby("supplier_id").nth(-2).set_index("supplier_id")
            if (g.groupby("supplier_id").size() > 1).any()
            else None
        )
        low = float(cur["unit_cost"].min())
        qty = {} if bought is None else dict(bought[bought["item_id"] == item].set_index("supplier_id")["qty"])
        options = []
        for sid, r in cur.sort_values(["unit_cost"]).iterrows():
            prev = float(before.loc[sid, "unit_cost"]) if before is not None and sid in before.index else None
            gap = float(r["unit_cost"]) - low
            options.append(SupplierOption(
                supplier_id=str(sid), name=names.get(str(sid)), unit_cost=_r(r["unit_cost"], 4) or 0.0,
                effective_from=r["effective_from"].date(), previous_unit_cost=_r(prev, 4),
                change_pct=None if not prev else _r((float(r["unit_cost"]) - prev) / prev * 100, 1),
                gap=_r(gap, 4) or 0.0, gap_pct=None if not low else _r(gap / low * 100, 1), is_cheapest=gap <= 1e-12,
                qty_bought=None if bought is None else float(qty.get(str(sid), 0.0)),
            ))  # fmt: skip
        saving = None
        if bought is not None and len(options) > 1:
            saving = _r(sum((o.qty_bought or 0.0) * o.gap for o in options))
            if not qty:
                saving = None  # no purchase of this item in the window: unknown, not zero
        row = meta.loc[item] if isinstance(meta, pd.DataFrame) and item in meta.index else None
        history = [PricePoint(supplier_id=str(r["supplier_id"]), effective_from=r["effective_from"].date(),
                              unit_cost=float(r["unit_cost"])) for _, r in g.sort_values("effective_from").tail(MAX_HISTORY).iterrows()]  # fmt: skip
        cheapest = next((o.supplier_id for o in options if o.is_cheapest), None)
        return ItemPriceComparison(
            item_id=item, name=None if row is None else str(row["name"]), category=None if row is None else str(row["category"]),
            unit=None if row is None else str(row["unit"]), comparable=len(options) > 1, cheapest_supplier_id=cheapest,
            spread=_r(max(o.gap for o in options), 4) if len(options) > 1 else None, options=options, history=history,
            estimated_saving=saving,
        )  # fmt: skip
