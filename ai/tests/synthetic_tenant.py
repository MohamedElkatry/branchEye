"""A small SYNTHETIC tenant with all 13 datasets, seeded, for tests that CI must run.

The coffee_chain demo data is git-ignored (public repo, no data), so tests that need recipes, item prices,
purchases, labour hours or stock counts used to skip in CI. This tenant has every table, passes the quality gate and
is built in code. Mechanics only: never accuracy.

Two Saudi branches (B1, B2), 120 days from 2024-01-01 (January to March whole, April open), three products: a latte
and a tea with recipes, a cookie with its own unit cost. Expenses every month, the labour account 6100.
"""

from __future__ import annotations

from functools import lru_cache

import numpy as np
import pandas as pd
import pytest

START = pd.Timestamp("2024-01-01")
DAYS = 120
BRANCHES = ["B1", "B2"]
PRODUCTS = [  # product, category, list price, own unit cost (None: from the recipe)
    ("P1", "Coffee", 15.0, None),
    ("P2", "Tea", 10.0, None),
    ("P3", "Bakery", 8.0, 1.5),
]
ITEMS = [("milk", "Dairy", "L", 4.0), ("beans", "Coffee", "kg", 60.0), ("leaves", "Tea", "kg", 80.0)]
BOM = [("P1", "milk", 0.2, "L"), ("P1", "beans", 0.02, "kg"), ("P2", "leaves", 0.01, "kg")]
LABOUR_ACCOUNT = "6100"


def capabilities(tenant_id: str = "synthetic-full") -> dict:
    return {
        "tenant_id": tenant_id,
        "data_origin": "synthetic",
        "industry": "food_beverage",
        "currency": "SAR",
        "reporting_currency": "SAR",
        "timezone": "Asia/Riyadh",
        "available": [
            "sales",
            "orders",
            "expenses",
            "labour_hours",
            "inventory",
            "suppliers",
            "purchases",
            "waste",
            "bom",
        ],  # fmt: skip
        "labour_account_codes": [LABOUR_ACCOUNT],
    }


@lru_cache(maxsize=1)
def tables() -> dict[str, pd.DataFrame]:
    rng = np.random.default_rng(7)
    days = [START + pd.Timedelta(days=d) for d in range(DAYS)]
    price = {p: lp for p, _, lp, _ in PRODUCTS}
    lines, orders, labour, waste, purchases = [], [], [], [], []
    n = 0
    for b, base in zip(BRANCHES, (40, 30), strict=True):
        for day in days:
            iso = day.date().isoformat()
            for _ in range(int(base * (1.2 if day.day_of_week in (3, 4) else 1.0) + rng.integers(-4, 5))):
                n += 1
                oid = f"{b}-O{n}"
                t = f"{int(rng.integers(7, 22)):02d}:{int(rng.integers(0, 60)):02d}:00"
                picks = rng.choice([p for p, *_ in PRODUCTS], size=int(rng.integers(1, 3)), replace=False)
                total, items = 0.0, 0.0
                for k, pid in enumerate(picks):
                    qty = float(rng.integers(1, 3))
                    amount = round(qty * price[pid], 2)
                    total, items = total + amount, items + qty
                    lines.append({"line_id": f"{oid}-{k + 1}", "order_id": oid, "branch_id": b, "business_date": iso,
                                  "time": t, "product_id": pid, "qty": qty, "unit_price": price[pid], "discount": 0.0,
                                  "net_amount": amount})  # fmt: skip
                orders.append({"order_id": oid, "branch_id": b, "business_date": iso, "time": t, "lines": len(picks),
                               "items": items, "total": round(total, 2), "channel": "Walk-in",
                               "delivery_platform": None, "payment_method": "Card"})  # fmt: skip
            for hour in range(7, 22):
                labour.append({"business_date": iso, "branch_id": b, "hour": hour, "staff_on_shift": 2,
                               "labour_hours": 2.0, "orders_in_hour": None})  # fmt: skip
            waste.append({"waste_date": iso, "branch_id": b, "item_id": "milk", "qty": 0.5, "unit": "L",
                          "reason": "Expired", "cost": 2.0})  # fmt: skip
            if day.day_of_week == 0:  # a weekly delivery of every item
                for item, _, unit, cost in ITEMS:
                    qty = {"milk": 60.0, "beans": 6.0, "leaves": 2.0}[item]
                    purchases.append({"po_number": f"PO-{b}-{iso}", "order_date": iso, "delivery_date": iso,
                                      "branch_id": b, "supplier_id": "S1", "item_id": item, "qty": qty, "unit": unit,
                                      "unit_cost": cost, "line_total": round(qty * cost, 2),
                                      "order_type": "scheduled"})  # fmt: skip
    months = sorted({d.strftime("%Y-%m") for d in days})
    expenses = [
        {"month": m, "branch_id": b, "account_code": code, "account_name": name, "amount": amount}
        for b in BRANCHES
        for m in months
        for code, name, amount in (("6000", "Rent", 6000.0), (LABOUR_ACCOUNT, "Salaries", 9000.0))
    ]
    first, last = days[0].date().isoformat(), days[-1].date().isoformat()
    counts = [
        {"count_date": d, "branch_id": b, "item_id": item, "book_qty": 10.0, "counted_qty": 10.0, "unit": unit,
         "variance_qty": 0.0}
        for b in BRANCHES
        for d in (first, last)
        for item, _, unit, _ in ITEMS
    ]  # fmt: skip
    return {
        "branches": pd.DataFrame(
            [
                {
                    "branch_id": b,
                    "name": f"Branch {b}",
                    "country": "SA",
                    "city": "Riyadh",
                    "timezone": "Asia/Riyadh",
                    "currency": "SAR",
                    "opens": "07:00",
                    "closes": "22:00",
                }
                for b in BRANCHES
            ]
        ),  # fmt: skip
        "products": pd.DataFrame(
            [
                {"product_id": p, "name": p, "category": c, "list_price": lp, "unit_cost": uc}
                for p, c, lp, uc in PRODUCTS
            ]
        ),
        "sales-lines": pd.DataFrame(lines),
        "orders": pd.DataFrame(orders),
        "expenses": pd.DataFrame(expenses),
        "labour-hours": pd.DataFrame(labour),
        "items": pd.DataFrame(
            [
                {"item_id": i, "name": i, "category": c, "unit": u, "base_unit_cost": cost, "supplier_id": "S1"}
                for i, c, u, cost in ITEMS
            ]
        ),  # fmt: skip
        "suppliers": pd.DataFrame([{"supplier_id": "S1", "name": "Supplier 1", "lead_time_days": 0}]),
        "item-prices": pd.DataFrame(
            [{"item_id": i, "supplier_id": "S1", "effective_from": first, "unit_cost": cost} for i, _, _, cost in ITEMS]
            + [{"item_id": "milk", "supplier_id": "S1", "effective_from": "2024-03-01", "unit_cost": 4.4}]
        ),
        "purchases": pd.DataFrame(purchases),
        "stock-counts": pd.DataFrame(counts),
        "waste": pd.DataFrame(waste),
        "bom": pd.DataFrame([{"product_id": p, "item_id": i, "qty_per_unit": q, "unit": u} for p, i, q, u in BOM]),
    }


@pytest.fixture(scope="module", name="snapshot")
def synthetic_snapshot():
    """Overrides conftest's `snapshot` (the git-ignored coffee_chain demo) in the module that imports it, so CI runs
    that module's tests: `from tests.synthetic_tenant import synthetic_snapshot  # noqa: F401`."""
    return snapshot()


def snapshot():
    """The tenant as a Snapshot, with its quality report (the same gate the API runs)."""
    from contracts.data import Capabilities
    from data.quality import run_quality
    from data.snapshot import Snapshot

    t = {k: v.copy() for k, v in tables().items()}
    caps = Capabilities(**capabilities())
    return Snapshot(snapshot_id="synthetic-full", capabilities=caps, tables=t, quality=run_quality(t, caps))
