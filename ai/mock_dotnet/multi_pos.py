"""A second demo tenant: ONE client with SEVERAL systems in different places.

    demo-multi-pos
    ├── foodics-ksa  (POS)  Riyadh + Jeddah  · sales, orders, waste, inventory items
    ├── square-uae   (POS)  Dubai            · sales, orders only (no waste tracking), syncs 2 days late
    └── odoo-erp     (ERP)  Riyadh + Jeddah  · monthly expenses (Dubai is not in the ERP yet)

What it exercises:
  - IDs unique across the tenant because .NET prefixes them with the source ("fdx:...", "sq:...");
  - the same product under different ids in each POS, linked by master_product_id;
  - branches in two countries (SAR, AED) with all money reported in SAR;
  - a branch whose POS does not track waste (waste must be unknown, not 0);
  - a branch whose data stops early (freshness warning, not a sales drop);
  - a branch with no expenses source (profit unknown).
Deterministic: the same data every time.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Any

import numpy as np
import pandas as pd

TENANT_ID = "demo-multi-pos"
START, DAYS, DUBAI_LAG = pd.Timestamp("2024-03-01"), 28, 2

BRANCHES: list[dict[str, Any]] = [
    {
        "branch_id": "fdx:RUH-01",
        "name": "Riyadh Olaya",
        "source_id": "foodics-ksa",
        "country": "SA",
        "city": "Riyadh",
        "area": "Olaya",
        "timezone": "Asia/Riyadh",
        "currency": "SAR",
        "opens": "07:00:00",
        "closes": "23:00:00",
        "seats": 40,
        "monthly_rent": 7333.33,
    },
    {
        "branch_id": "fdx:JED-02",
        "name": "Jeddah Tahlia",
        "source_id": "foodics-ksa",
        "country": "SA",
        "city": "Jeddah",
        "area": "Tahlia",
        "timezone": "Asia/Riyadh",
        "currency": "SAR",
        "opens": "07:00:00",
        "closes": "23:00:00",
        "seats": 32,
        "monthly_rent": 6000.0,
    },
    {
        "branch_id": "sq:DXB-07",
        "name": "Dubai Marina",
        "source_id": "square-uae",
        "country": "AE",
        "city": "Dubai",
        "area": "Marina",
        "timezone": "Asia/Dubai",
        "currency": "AED",
        "opens": "08:00:00",
        "closes": "22:00:00",
        "seats": 28,
        "monthly_rent": 8500.0,
    },
]

# Prices and costs are in SAR (the reporting currency): .NET converted the Dubai POS's AED amounts.
PRODUCTS: list[dict[str, Any]] = [
    {
        "product_id": "fdx:P1",
        "name": "Latte",
        "category": "Coffee",
        "list_price": 18.0,
        "unit_cost": 5.0,
        "master_product_id": "latte",
    },
    {
        "product_id": "fdx:P2",
        "name": "Croissant",
        "category": "Bakery",
        "list_price": 12.0,
        "unit_cost": 4.0,
        "master_product_id": "croissant",
    },
    {
        "product_id": "fdx:P3",
        "name": "Karak Tea",
        "category": "Tea",
        "list_price": 8.0,
        "unit_cost": 2.0,
        "master_product_id": None,
    },
    {
        "product_id": "sq:9001",
        "name": "Caffe Latte",
        "category": "Coffee",
        "list_price": 19.4,
        "unit_cost": 5.5,
        "master_product_id": "latte",
    },
    {
        "product_id": "sq:9002",
        "name": "Butter Croissant",
        "category": "Bakery",
        "list_price": 13.0,
        "unit_cost": 4.2,
        "master_product_id": "croissant",
    },
]

ITEMS = [
    {
        "item_id": "fdx:I-CRS",
        "name": "Croissant (bought in)",
        "category": "Bakery",
        "unit": "pc",
        "base_unit_cost": 4.0,
        "supplier_id": None,
        "shelf_life_days": 1,
        "master_item_id": "croissant",
    }
]


def capabilities(days: int = DAYS) -> dict:
    """`days`: the length of the generated history (load_tables); tests use a longer one (the insights' history)."""
    until = (START + pd.Timedelta(days=days - 1)).date().isoformat()
    dxb_until = (START + pd.Timedelta(days=days - 1 - DUBAI_LAG)).date().isoformat()
    return {
        "tenant_id": TENANT_ID,
        "data_origin": "demo",
        "industry": "food_beverage",
        "currency": "SAR",
        "reporting_currency": "SAR",
        "timezone": "Asia/Riyadh",
        "available": ["sales", "orders", "waste", "inventory", "expenses", "alert_thresholds"],
        "labour_account_codes": ["6100"],
        "vocabulary": {"product": "menu item"},
        "sources": [
            {
                "source_id": "foodics-ksa",
                "kind": "pos",
                "vendor": "foodics",
                "name": "Foodics KSA",
                "branch_ids": ["fdx:RUH-01", "fdx:JED-02"],
                "capabilities": ["sales", "orders", "waste", "inventory"],
                "data_until": until,
            },
            {
                "source_id": "square-uae",
                "kind": "pos",
                "vendor": "square",
                "name": "Square UAE",
                "branch_ids": ["sq:DXB-07"],
                "capabilities": ["sales", "orders"],
                "data_until": dxb_until,
            },
            {
                "source_id": "odoo-erp",
                "kind": "erp",
                "vendor": "odoo",
                "name": "Odoo (finance)",
                "branch_ids": ["fdx:RUH-01", "fdx:JED-02"],
                "capabilities": ["expenses"],
            },
        ],
    }


@lru_cache(maxsize=2)
def load_tables(n_days: int = DAYS) -> dict[str, pd.DataFrame]:
    """The tenant's tables over `n_days` days from START (the mock serves DAYS; tests may ask for more)."""
    rng = np.random.default_rng(11)
    menu = {"fdx": ["fdx:P1", "fdx:P2", "fdx:P3"], "sq": ["sq:9001", "sq:9002"]}
    price = {p["product_id"]: p["list_price"] for p in PRODUCTS}
    lines, orders, waste = [], [], []
    n = 0
    for b in BRANCHES:
        prefix = b["branch_id"].split(":")[0]
        days = n_days - (DUBAI_LAG if prefix == "sq" else 0)
        base = {"fdx:RUH-01": 55, "fdx:JED-02": 40, "sq:DXB-07": 35}[b["branch_id"]]
        for d in range(days):
            day = START + pd.Timedelta(days=d)
            for _ in range(int(base * (1.25 if day.day_of_week in (3, 4) else 1.0) + rng.integers(-5, 6))):
                n += 1
                order_id = f"{prefix}:O{n}"
                hour = int(rng.integers(int(b["opens"][:2]), int(b["closes"][:2])))
                t = f"{hour:02d}:{int(rng.integers(0, 60)):02d}:00"
                picks = rng.choice(menu[prefix], size=int(rng.integers(1, 3)), replace=False)
                total = 0.0
                for k, pid in enumerate(picks):
                    qty = float(rng.integers(1, 3))
                    amount = round(qty * price[pid], 2)
                    total += amount
                    lines.append(
                        {
                            "line_id": f"{order_id}-{k + 1}",
                            "order_id": order_id,
                            "branch_id": b["branch_id"],
                            "business_date": day.date().isoformat(),
                            "time": t,
                            "product_id": pid,
                            "qty": qty,
                            "unit_price": price[pid],
                            "discount": 0.0,
                            "net_amount": amount,
                        }
                    )
                delivery = bool(rng.random() < 0.2)
                platform = ("Jahez" if prefix == "fdx" else "Talabat") if delivery else None
                orders.append(
                    {
                        "order_id": order_id,
                        "branch_id": b["branch_id"],
                        "business_date": day.date().isoformat(),
                        "time": t,
                        "lines": len(picks),
                        "items": float(sum(x["qty"] for x in lines[-len(picks) :])),
                        "total": round(total, 2),
                        "channel": "Delivery app" if delivery else "Walk-in",
                        "delivery_platform": platform,
                        "payment_method": "Card",
                    }
                )
            if prefix == "fdx":
                qty = float(rng.integers(2, 7))
                waste.append(
                    {
                        "waste_date": day.date().isoformat(),
                        "branch_id": b["branch_id"],
                        "item_id": "fdx:I-CRS",
                        "qty": qty,
                        "unit": "pc",
                        "reason": "Unsold at close",
                        "cost": round(qty * 4.0, 2),
                    }
                )
    expenses = [
        {"month": "2024-03", "branch_id": b, "account_code": code, "account_name": name, "amount": amt}
        for b, scale in (("fdx:RUH-01", 1.0), ("fdx:JED-02", 0.8))
        for code, name, amt in (
            ("6100", "Payroll - store staff", 11000 * scale),
            ("6300", "Rent", {1.0: 7333.33, 0.8: 6000.0}[scale]),
            ("6400", "Utilities", 1400 * scale),
        )
    ]
    out = {
        "branches": pd.DataFrame(BRANCHES),
        "products": pd.DataFrame(PRODUCTS),
        "sales-lines": pd.DataFrame(lines),
        "orders": pd.DataFrame(orders),
        "waste": pd.DataFrame(waste),
        "items": pd.DataFrame(ITEMS),
        "stock-counts": pd.DataFrame(
            columns=["count_date", "branch_id", "item_id", "book_qty", "counted_qty", "unit", "variance_qty"]
        ),
        "expenses": pd.DataFrame(expenses),
        # C-040 (proposed): the tenant's alert settings, as .NET would serve them; Dubai tolerates a deeper sales dip
        "alert-thresholds": pd.DataFrame(
            [
                {"alert_type": "sales_drop", "branch_id": None, "threshold": -15.0, "enabled": True},
                {"alert_type": "sales_drop", "branch_id": "sq:DXB-07", "threshold": -20.0, "enabled": True},
                {"alert_type": "food_cost_pct_high", "branch_id": None, "threshold": 33.0, "enabled": True},
            ]
        ),
    }
    return {k: v.astype(object).where(pd.notna(v), None) for k, v in out.items()}
