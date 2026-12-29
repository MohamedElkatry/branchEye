"""A hand-countable tenant: the test chooses every row, so the expected answer is arithmetic on those rows and never an
engine's own output (docs/plans/AI_FULL_CHECK.md). SYNTHETIC."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

import pandas as pd

from contracts.data import Capabilities
from data.quality import run_quality
from data.snapshot import Snapshot
from engines.base import EngineOutput, RunContext

ALL = ["sales", "orders", "expenses", "labour_hours", "inventory", "suppliers", "purchases", "waste", "bom"]
START = "2025-05-04"  # a Sunday; from here 56 days hold no Ramadan and no Eid al-Fitr
Day = Callable[[pd.Timestamp], list[tuple[int, str, float, float]]]


def day(start: str | pd.Timestamp, k: int = 0) -> str:
    return (pd.Timestamp(start) + pd.Timedelta(days=k)).date().isoformat()


def flat(n: int = 10, hour: int = 12, product: str = "P", price: float = 10.0) -> Day:
    """The same `n` orders of one unit every day."""
    return lambda d: [(hour, product, 1, price)] * n


def build(
    sales: Mapping[str, Day],
    start: str = START,
    days: int = 56,
    *,
    products: list[dict[str, Any]] | None = None,
    extra: Mapping[str, list[dict[str, Any]]] | None = None,
    available: list[str] | None = None,
    countries: Mapping[str, str] | None = None,
    sources: list[dict[str, Any]] | None = None,
    labour_accounts: list[str] | None = None,
    channel: Callable[[str, pd.Timestamp, int], str | None] | None = None,
    no_hours: tuple[str, ...] = (),
    tenant: str = "mini",
) -> Snapshot:
    """`sales[branch](day)` -> [(hour, product, quantity, unit price)], one order each; a negative quantity is a refund;
    [] = the POS sent nothing that day. `extra`: any other dataset, as rows. A product costs 4.0 unless said.
    `no_hours`: branches whose opening hours .NET does not declare (so an empty day can never be a confirmed zero)."""
    lines, orders = [], []
    for b, rows in sales.items():
        for k in range(days):
            d = pd.Timestamp(start) + pd.Timedelta(days=k)
            for n, (hour, product, qty, price) in enumerate(rows(d)):
                head = {
                    "order_id": f"{b}-{day(d)}-{n}",
                    "branch_id": b,
                    "business_date": day(d),
                    "time": f"{hour:02d}:00:00",
                }
                total = round(qty * price, 2)
                lines.append({**head, "line_id": f"{head['order_id']}-1", "product_id": product, "qty": float(qty),
                              "unit_price": float(price), "discount": 0.0, "net_amount": total})  # fmt: skip
                orders.append({**head, "lines": 1, "items": float(qty), "total": total, "payment_method": "Card",
                               "channel": channel(b, d, n) if channel else "Walk-in",
                               "delivery_platform": None})  # fmt: skip
    ids = sorted({x["product_id"] for x in lines})
    default = [{"product_id": p, "name": p, "category": "c", "list_price": 10.0, "unit_cost": 4.0} for p in ids]
    branches = [{"branch_id": b, "name": b, "country": (countries or {}).get(b, "SA"), "city": "x", "currency": "SAR",
                 "timezone": "Asia/Riyadh", "opens": None if b in no_hours else "00:00",
                 "closes": None if b in no_hours else "23:59"} for b in sales]  # fmt: skip
    tables = {"branches": pd.DataFrame(branches), "products": pd.DataFrame(products or default),
              "sales-lines": pd.DataFrame(lines), "orders": pd.DataFrame(orders),
              **{name: pd.DataFrame(rows) for name, rows in (extra or {}).items()}}  # fmt: skip
    caps = Capabilities(tenant_id=tenant, data_origin="synthetic", industry="food_beverage", currency="SAR",
                        reporting_currency="SAR", timezone="Asia/Riyadh", available=available or ALL,
                        labour_account_codes=labour_accounts or [], sources=sources or [])  # fmt: skip
    quality = run_quality(tables, caps)
    return Snapshot(snapshot_id=f"mini-{tenant}", capabilities=caps, tables=tables, quality=quality)


def ctx(snap: Snapshot, **outputs: EngineOutput) -> RunContext:
    return RunContext(run_id="r", snapshot=snap, outputs=dict(outputs))


def source(branch: str, until: str) -> dict[str, Any]:
    """A POS source whose last complete day is `until` (later rows are only part of their day)."""
    return {"source_id": f"pos-{branch}", "kind": "pos", "vendor": "x", "name": f"pos-{branch}", "branch_ids": [branch],
            "capabilities": ALL, "data_until": until}  # fmt: skip


def stock_tables(per_unit: float = 1.0, lead: int | None = 2, shelf: int | None = None, item: str = "milk",
                 product: str = "P", start: str = START) -> dict[str, list[dict[str, Any]]]:  # fmt: skip
    """One ingredient at cost 1.0: one unit of `product` uses `per_unit` of it."""
    return {
        "items": [{"item_id": item, "name": item, "category": "c", "unit": "u", "base_unit_cost": 1.0,
        "supplier_id": "S",
                   "shelf_life_days": shelf}],
        "suppliers": [{"supplier_id": "S", "name": "S", "lead_time_days": lead}] if lead is not None else [],
        "bom": [{"product_id": product, "item_id": item, "qty_per_unit": per_unit, "unit": "u"}],
        "item-prices": [{"item_id": item, "supplier_id": "S", "effective_from": start, "unit_cost": 1.0}],
    }  # fmt: skip


def count(branch: str, qty: float, on: str, item: str = "milk") -> dict[str, Any]:
    return {"count_date": on, "branch_id": branch, "item_id": item, "book_qty": qty, "counted_qty": qty, "unit": "u",
            "variance_qty": 0.0}  # fmt: skip


def sales_forecast(points: Mapping[str, float], last: str, days: int = 14) -> EngineOutput:
    """A net-sales forecast of the same amount every day: the engines that read one are tested, not the models."""
    rows = [{"branch_id": b, "date": pd.Timestamp(last) + pd.Timedelta(days=h), "point": p, "horizon_days": h,
             "target": "net_sales"} for b, p in points.items() for h in range(1, days + 1)]  # fmt: skip
    return EngineOutput(data={"daily": pd.DataFrame(rows)}, result={"run": {"run_id": "f"}})


def scope(out: EngineOutput, branch: str | None = None) -> dict[str, Any]:
    """The branch's row of a result with `scopes`, or the network's (None)."""
    assert out.result is not None, out
    return next(s for s in out.result["scopes"] if s["branch_id"] == branch)
