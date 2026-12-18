"""Loads the Coffee Chain CSVs and maps them to the canonical contracts.

This file is an example of an *adapter*: it is the only place that knows the dataset's own column names
(store_id, ingredient_id, ...). A real POS (Foodics, Odoo, Square ...) gets its own adapter on the .NET
side, and the AI service never notices the difference.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import pandas as pd

DEFAULT_DIR = Path(__file__).resolve().parent.parent / "datasets" / "coffee_chain"


def _str(df: pd.DataFrame, *cols: str) -> pd.DataFrame:
    for c in cols:
        df[c] = df[c].astype(str)
    return df


def _load(data_dir: Path) -> dict[str, pd.DataFrame]:
    r = lambda name: pd.read_csv(data_dir / name)  # noqa: E731

    stores = r("01_stores.csv").rename(columns={"store_id": "branch_id", "store_name": "name", "neighborhood": "area"})
    stores["timezone"] = "America/New_York"
    stores["currency"] = "USD"
    stores["source_id"] = "maven-pos"
    stores["country"] = "US"
    stores = _str(stores, "branch_id")[
        [
            "branch_id",
            "name",
            "source_id",
            "country",
            "city",
            "area",
            "timezone",
            "currency",
            "opens",
            "closes",
            "seats",
            "monthly_rent",
        ]
    ]

    products = r("04_products.csv").rename(
        columns={
            "product_detail": "name",
            "product_category": "category",
            "product_type": "subcategory",
            "unit_cost_jun": "unit_cost",
        }
    )
    products = _str(products, "product_id")[
        ["product_id", "name", "category", "subcategory", "list_price", "unit_cost", "size"]
    ]
    products["size"] = products["size"].where(products["size"].notna(), None)

    sales = r("02_sales_lines.csv").rename(
        columns={
            "transaction_id": "line_id",
            "store_id": "branch_id",
            "transaction_date": "business_date",
            "transaction_time": "time",
            "transaction_qty": "qty",
            "line_total": "net_amount",
        }
    )
    sales["discount"] = 0.0
    sales = _str(sales, "line_id", "order_id", "branch_id", "product_id")[
        [
            "line_id",
            "order_id",
            "branch_id",
            "business_date",
            "time",
            "product_id",
            "qty",
            "unit_price",
            "discount",
            "net_amount",
        ]
    ]

    orders = r("03_orders.csv").rename(
        columns={"store_id": "branch_id", "order_date": "business_date", "order_time": "time"}
    )
    orders = _str(orders, "order_id", "branch_id").drop(columns=["generated_fields"])

    expenses = _str(r("13_expenses_monthly.csv").rename(columns={"store_id": "branch_id"}), "branch_id", "account_code")

    labour = _str(
        r("12_staff_hours.csv").rename(columns={"shift_date": "business_date", "store_id": "branch_id"}), "branch_id"
    )

    items = r("05_ingredients.csv").rename(columns={"ingredient_id": "item_id", "ingredient_name": "name"})
    suppliers = r("07_suppliers.csv").rename(columns={"supplier_name": "name"})
    prices = r("08_ingredient_prices.csv").rename(columns={"ingredient_id": "item_id"})
    purchases = _str(
        r("09_purchases.csv").rename(columns={"store_id": "branch_id", "ingredient_id": "item_id"}), "branch_id"
    )
    counts = _str(
        r("10_inventory_counts.csv").rename(columns={"store_id": "branch_id", "ingredient_id": "item_id"}), "branch_id"
    )
    waste = _str(r("11_waste.csv").rename(columns={"store_id": "branch_id", "ingredient_id": "item_id"}), "branch_id")
    bom = _str(r("06_recipes.csv").rename(columns={"ingredient_id": "item_id"}), "product_id")

    out = {
        "branches": stores,
        "products": products,
        "sales-lines": sales,
        "orders": orders,
        "expenses": expenses,
        "labour-hours": labour,
        "items": items,
        "suppliers": suppliers,
        "item-prices": prices,
        "purchases": purchases,
        "stock-counts": counts,
        "waste": waste,
        "bom": bom,
    }
    # JSON-friendly: NaN -> None
    return {k: v.astype(object).where(pd.notna(v), None) for k, v in out.items()}


@lru_cache(maxsize=2)
def load_tables(data_dir: str | None = None) -> dict[str, pd.DataFrame]:
    return _load(Path(data_dir) if data_dir else DEFAULT_DIR)


DATE_COLUMN = {
    "sales-lines": "business_date",
    "orders": "business_date",
    "labour-hours": "business_date",
    "purchases": "order_date",
    "stock-counts": "count_date",
    "waste": "waste_date",
    "item-prices": "effective_from",
}
