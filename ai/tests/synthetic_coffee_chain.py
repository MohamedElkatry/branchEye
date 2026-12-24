"""A SYNTHETIC stand-in for the git-ignored coffee_chain demo files, built in code, for CI.

The demo tenant (`demo-coffee-chain`) is read from `datasets/coffee_chain`, which the public repo does not hold, so
about a hundred end-to-end tests skipped on CI. When those files are absent, tests/conftest.py writes these CSVs
(same file names, columns and branch ids "3", "5", "8"; New York, USD, 1 January to 30 June 2023, every day) to a
temporary folder and points the mock at it (BE_MOCK_DATA_DIR). Seeded: the same files every time.

Mechanics only, never accuracy: every number is generated. It keeps the shape the pipeline relies on (sales roughly
doubling over the six months, a weekly pattern, recipes, weekly deliveries and counts that balance, daily waste,
staff by the hour, monthly expenses with the labour accounts 6100 and 6110) and the dataset's planted stories
(milk +8% from 1 March, Jamaica beans +10% from 15 February, cups +4% from 1 April, bakery +6% from 1 May,
Ethiopia beans -5% from 1 June, Hell's Kitchen bakery waste doubling in June, more delivery orders at Astoria).
Tests that check the real file's own facts (its reference metrics, row counts, one supplier's late deliveries) still
need the real data and skip without it.
"""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

REAL_DEMO = Path(__file__).resolve().parent.parent / "datasets" / "coffee_chain" / "02_sales_lines.csv"
# a test of the real demo file's own facts (exact ids, counts, scores, one supplier's late deliveries): it skips
# with the allowed reason where the file is absent (tests/skip_guard.py), and still runs wherever it is present
needs_real_demo_data = pytest.mark.skipif(
    not REAL_DEMO.is_file(), reason="coffee_chain demo dataset not in datasets/coffee_chain (real-data facts)"
)

START, END = pd.Timestamp("2023-01-01"), pd.Timestamp("2023-06-30")
STORES = [  # id, name, neighborhood, seats, opens, closes, monthly rent, utilities, base orders a day, delivery share
    ("3", "Astoria", "Astoria, Queens", 28, "07:00", "20:00", 3800, 950, 70, 0.30),
    ("5", "Lower Manhattan", "Financial District, Manhattan", 18, "06:00", "20:30", 5900, 1150, 68, 0.12),
    ("8", "Hell's Kitchen", "Hell's Kitchen, Manhattan", 24, "06:30", "20:30", 5200, 1050, 72, 0.15),
]
SUPPLIERS = [  # id, name, supplies, schedule, lead time (days), terms
    ("SUP01", "Synthetic Roasters", "Coffee beans", "Weekly (Mon)", 1, "Net 30"),
    ("SUP02", "Synthetic Dairy", "Milk", "Weekly (Mon)", 0, "Net 15"),
    ("SUP03", "Synthetic Tea Co", "Tea and chocolate", "Weekly (Mon)", 2, "Net 30"),
    ("SUP04", "Synthetic Packaging", "Cups", "Weekly (Mon)", 1, "Net 30"),
    ("SUP05", "Synthetic Bakery", "Bakery", "Weekly (Mon)", 0, "Net 7"),
]
ITEMS = [  # id, name, category, unit, January cost, supplier, shelf life
    ("MK01", "Whole milk", "Milk", "L", 1.20, "SUP02", 7),
    ("BN01", "House blend beans", "Coffee beans", "kg", 14.30, "SUP01", 60),
    ("BN02", "Jamaica beans", "Coffee beans", "kg", 24.00, "SUP01", 60),
    ("BN03", "Ethiopia beans", "Coffee beans", "kg", 19.50, "SUP01", 60),
    ("TE01", "Black tea leaves", "Tea", "kg", 22.00, "SUP03", 180),
    ("CH01", "Chocolate powder", "Chocolate", "kg", 9.00, "SUP03", 180),
    ("CP01", "Paper cup", "Packaging", "pc", 0.10, "SUP04", 365),
    ("RT01", "Croissant", "Bakery", "pc", 1.10, "SUP05", 2),
    ("RT02", "Scone", "Bakery", "pc", 0.95, "SUP05", 2),
    ("RT03", "Muffin", "Bakery", "pc", 0.90, "SUP05", 2),
]
PRODUCTS = [  # id, category, type, detail, price, size, recipe [(item, qty)], weight in an order
    ("1", "Coffee", "Barista Espresso", "Latte", 3.75, "Rg", [("MK01", 0.25), ("BN01", 0.018), ("CP01", 1)], 6),
    ("2", "Coffee", "Barista Espresso", "Cappuccino", 3.50, "Rg", [("MK01", 0.18), ("BN01", 0.018), ("CP01", 1)], 4),
    ("3", "Coffee", "Drip coffee", "House Drip", 2.00, "Rg", [("BN01", 0.012), ("CP01", 1)], 5),
    ("4", "Coffee", "Premium brewed coffee", "Jamaica Drip", 3.10, "Rg", [("BN02", 0.012), ("CP01", 1)], 2),
    ("5", "Coffee", "Gourmet brewed coffee", "Ethiopia Drip", 2.80, "Rg", [("BN03", 0.012), ("CP01", 1)], 2),
    ("6", "Tea", "Brewed Black tea", "English Breakfast", 2.50, "Rg", [("TE01", 0.005), ("CP01", 1)], 4),
    ("7", "Tea", "Brewed Chai tea", "Chai Latte", 3.00, "Rg", [("TE01", 0.005), ("MK01", 0.15), ("CP01", 1)], 3),
    ("8", "Drinking Chocolate", "Hot chocolate", "Hot Chocolate", 4.00, "Rg", [("CH01", 0.03), ("MK01", 0.25)], 2),
    ("9", "Bakery", "Pastry", "Croissant", 3.50, None, [("RT01", 1)], 3),
    ("10", "Bakery", "Scone", "Scone", 3.25, None, [("RT02", 1)], 2),
    ("11", "Bakery", "Pastry", "Muffin", 3.00, None, [("RT03", 1)], 2),
]
PRICE_CHANGES = [  # item, effective from, factor, note
    ("BN02", "2023-02-15", 1.10, "Jamaica +10%"),
    ("MK01", "2023-03-01", 1.08, "Milk +8%"),
    ("CP01", "2023-04-01", 1.04, "Cups +4%"),
    ("RT01", "2023-05-01", 1.06, "Bakery +6%"),
    ("RT02", "2023-05-01", 1.06, "Bakery +6%"),
    ("RT03", "2023-05-01", 1.06, "Bakery +6%"),
    ("BN03", "2023-06-01", 0.95, "Ethiopia -5% (offer)"),
]
WAGE = 18.0  # USD per labour hour
EXPENSES = [  # account, name, monthly amount per seat (None: computed)
    ("6100", "Payroll - store staff", None),
    ("6110", "Payroll taxes and benefits", None),
    ("6200", "Rent", None),
    ("6300", "Utilities", None),
    ("6400", "Card processing fees", None),
    ("6410", "Delivery app commission", None),
    ("6500", "Marketing", 15.0),
    ("6600", "Repairs and maintenance", 10.0),
]


def _cost_on(item: str, day: pd.Timestamp) -> float:
    cost = next(c for i, _, _, _, c, _, _ in ITEMS if i == item)
    for i, start, factor, _ in PRICE_CHANGES:
        if i == item and day >= pd.Timestamp(start):
            cost *= factor
    return round(cost, 4)


def write(folder: Path, seed: int = 20261224) -> Path:
    """Write the 13 CSVs to `folder` (created) and return it."""
    rng = np.random.default_rng(seed)
    folder.mkdir(parents=True, exist_ok=True)
    days = pd.date_range(START, END, freq="D")
    weights = np.array([w for *_, w in PRODUCTS], dtype=float)
    weights /= weights.sum()
    recipe = {p[0]: p[6] for p in PRODUCTS}
    price = {p[0]: p[4] for p in PRODUCTS}
    weekday = (0.95, 1.0, 1.0, 1.05, 1.15, 1.1, 0.9)  # Monday .. Sunday

    lines, orders, staff = [], [], []
    usage: dict[tuple[str, str, pd.Timestamp], float] = {}
    tid, oid = 100, 100000
    for sid, *_, base, delivery in STORES:
        for i, day in enumerate(days):
            n = int(base * (1 + i / (len(days) - 1)) * weekday[day.day_of_week] + rng.integers(-5, 6))
            hours = rng.choice(np.arange(7, 20), size=n, p=_hour_profile())
            per_hour = np.bincount(hours, minlength=24)
            for h in sorted(hours):
                oid += 1
                t = f"{h:02d}:{int(rng.integers(0, 60)):02d}:{int(rng.integers(0, 60)):02d}"
                picks = rng.choice(len(PRODUCTS), size=int(rng.integers(1, 4)), replace=False, p=weights)
                total, items = 0.0, 0
                for k in picks:
                    pid = PRODUCTS[k][0]
                    qty = int(rng.integers(1, 3))
                    tid += 1
                    amount = round(qty * price[pid], 2)
                    total, items = total + amount, items + qty
                    lines.append((tid, day.date().isoformat(), t, qty, sid, pid, price[pid], amount, oid))
                    for item, q in recipe[pid]:
                        usage[(sid, item, day)] = usage.get((sid, item, day), 0.0) + q * qty
                channel = "Delivery app" if rng.random() < delivery else "Walk-in"
                orders.append(
                    (
                        oid,
                        sid,
                        day.date().isoformat(),
                        t,
                        len(picks),
                        items,
                        round(total, 2),
                        channel,
                        "Uber Eats" if channel == "Delivery app" else None,
                        "In-app" if channel == "Delivery app" else ("Card" if rng.random() < 0.7 else "Cash"),
                        "channel, delivery_platform, payment_method",
                    )
                )
            for h in range(7, 20):
                on = 1 + math.ceil(per_hour[h] / 12)
                staff.append((day.date().isoformat(), sid, h, on, float(on), int(per_hour[h])))

    waste = _waste(rng, usage, days)
    purchases, counts = _stock(usage, waste, days)
    pd.DataFrame(
        [(s, n, a, "New York", seats, o, c, rent, util) for s, n, a, seats, o, c, rent, util, _, _ in STORES],
        columns=[
            "store_id",
            "store_name",
            "neighborhood",
            "city",
            "seats",
            "opens",
            "closes",
            "monthly_rent",
            "utilities_base",
        ],
    ).to_csv(folder / "01_stores.csv", index=False)
    location = {s[0]: s[1] for s in STORES}
    sales = pd.DataFrame(
        lines,
        columns=[
            "transaction_id",
            "transaction_date",
            "transaction_time",
            "transaction_qty",
            "store_id",
            "product_id",
            "unit_price",
            "line_total",
            "order_id",
        ],
    )
    meta = {p[0]: p[1:4] for p in PRODUCTS}
    sales["store_location"] = sales["store_id"].map(location)
    sales["product_category"] = sales["product_id"].map(lambda p: meta[p][0])
    sales["product_type"] = sales["product_id"].map(lambda p: meta[p][1])
    sales["product_detail"] = sales["product_id"].map(lambda p: meta[p][2])
    sales.to_csv(folder / "02_sales_lines.csv", index=False)
    pd.DataFrame(
        orders,
        columns=[
            "order_id",
            "store_id",
            "order_date",
            "order_time",
            "lines",
            "items",
            "total",
            "channel",
            "delivery_platform",
            "payment_method",
            "generated_fields",
        ],
    ).to_csv(folder / "03_orders.csv", index=False)
    unit_cost = {
        when: {p[0]: round(sum(_cost_on(i, pd.Timestamp(when)) * q for i, q in p[6]), 4) for p in PRODUCTS}
        for when in ("2023-01-01", "2023-06-30")
    }
    pd.DataFrame(
        [
            (
                p[0],
                p[1],
                p[2],
                p[3],
                p[4],
                unit_cost["2023-01-01"][p[0]],
                unit_cost["2023-06-30"][p[0]],
                round(100 * unit_cost["2023-06-30"][p[0]] / p[4], 1),
                p[5],
            )
            for p in PRODUCTS
        ],
        columns=[
            "product_id",
            "product_category",
            "product_type",
            "product_detail",
            "list_price",
            "unit_cost_jan",
            "unit_cost_jun",
            "food_cost_pct_jun",
            "size",
        ],
    ).to_csv(folder / "04_products.csv", index=False)
    items_cols = [
        "ingredient_id",
        "ingredient_name",
        "category",
        "unit",
        "base_unit_cost",
        "supplier_id",
        "shelf_life_days",
    ]
    pd.DataFrame(ITEMS, columns=items_cols).to_csv(folder / "05_ingredients.csv", index=False)
    unit = {i[0]: i[3] for i in ITEMS}
    pd.DataFrame(
        [(p[0], i, q, unit[i]) for p in PRODUCTS for i, q in p[6]],
        columns=["product_id", "ingredient_id", "qty_per_unit", "unit"],
    ).to_csv(folder / "06_recipes.csv", index=False)
    supplier_cols = ["supplier_id", "supplier_name", "supplies", "delivery_schedule", "lead_time_days", "payment_terms"]
    pd.DataFrame(SUPPLIERS, columns=supplier_cols).to_csv(folder / "07_suppliers.csv", index=False)
    supplier = {i[0]: i[5] for i in ITEMS}
    prices = [(i[0], i[5], "2023-01-01", i[4], "Opening price list") for i in ITEMS]
    prices += [(i, supplier[i], d, _cost_on(i, pd.Timestamp(d)), note) for i, d, _, note in PRICE_CHANGES]
    pd.DataFrame(prices, columns=["ingredient_id", "supplier_id", "effective_from", "unit_cost", "note"]).to_csv(
        folder / "08_ingredient_prices.csv", index=False
    )
    purchases.to_csv(folder / "09_purchases.csv", index=False)
    counts.to_csv(folder / "10_inventory_counts.csv", index=False)
    waste.to_csv(folder / "11_waste.csv", index=False)
    pd.DataFrame(
        staff, columns=["shift_date", "store_id", "hour", "staff_on_shift", "labour_hours", "orders_in_hour"]
    ).to_csv(folder / "12_staff_hours.csv", index=False)
    _expenses(
        sales,
        pd.DataFrame(orders, columns=["order_id", "store_id", "d", "t", "l", "i", "total", "channel", "p", "pay", "g"]),
        staff,
    ).to_csv(folder / "13_expenses_monthly.csv", index=False)
    return folder


def _hour_profile() -> np.ndarray:
    w = np.array([6, 9, 10, 8, 6, 5, 6, 5, 4, 4, 3, 2, 1], dtype=float)  # 07:00 .. 19:00
    return w / w.sum()


def _waste(rng: np.random.Generator, usage: dict, days: pd.DatetimeIndex) -> pd.DataFrame:
    rows = []
    for sid, *_ in STORES:
        for day in days:
            for item in ("RT01", "RT02", "RT03"):
                sold = usage.get((sid, item, day), 0.0)
                share = 0.10 if sid == "8" and day.month == 6 else 0.05  # Hell's Kitchen over-ordered in June
                qty = float(round(sold * share + rng.integers(0, 2)))
                if qty:
                    rows.append(
                        (
                            day.date().isoformat(),
                            sid,
                            item,
                            qty,
                            "pc",
                            "Unsold at close",
                            round(qty * _cost_on(item, day), 2),
                        )
                    )
            spilled = round(usage.get((sid, "MK01", day), 0.0) * 0.01, 3)
            if spilled:
                rows.append(
                    (
                        day.date().isoformat(),
                        sid,
                        "MK01",
                        spilled,
                        "L",
                        "Spilled / remade",
                        round(spilled * _cost_on("MK01", day), 2),
                    )
                )
    return pd.DataFrame(rows, columns=["waste_date", "store_id", "ingredient_id", "qty", "unit", "reason", "cost"])


def _stock(usage: dict, waste: pd.DataFrame, days: pd.DatetimeIndex) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Weekly deliveries (ordered on Monday, arriving after the supplier's lead time) that cover the next week's
    use with a margin, and Sunday-night counts equal to the book quantity, so every item balances."""
    lead = {s[0]: s[4] for s in SUPPLIERS}
    unit = {i[0]: i[3] for i in ITEMS}
    supplier = {i[0]: i[5] for i in ITEMS}
    wasted = waste.groupby(["store_id", "ingredient_id", "waste_date"])["qty"].sum().to_dict()
    purchases, counts = [], []
    po = 500000
    for sid, *_ in STORES:
        for item, *_ in ITEMS:
            arriving: dict[pd.Timestamp, float] = {}
            stock = round(sum(usage.get((sid, item, d), 0.0) for d in days[:7]) * 0.5, 3)
            counts.append(("2022-12-31", sid, item, stock, stock, unit[item], 0.0))
            for day in days:
                if day.day_of_week == 0 or day == days[0]:  # order the coming week's use plus a margin
                    need = sum(usage.get((sid, item, d), 0.0) for d in pd.date_range(day, periods=10))
                    qty = round(need * 1.15, 3)
                    if qty > 0:
                        po += 1
                        when = day + pd.Timedelta(days=lead[supplier[item]])
                        arriving[when] = arriving.get(when, 0.0) + qty
                        cost = _cost_on(item, day)
                        purchases.append(
                            (
                                f"PO{po}",
                                day.date().isoformat(),
                                when.date().isoformat(),
                                sid,
                                supplier[item],
                                item,
                                qty,
                                unit[item],
                                cost,
                                round(qty * cost, 2),
                                "Scheduled",
                            )
                        )
                use = usage.get((sid, item, day), 0.0) + wasted.get((sid, item, day.date().isoformat()), 0.0)
                stock = round(stock + arriving.pop(day, 0.0) - use, 3)
                if day.day_of_week == 6 or day == days[-1]:
                    counts.append((day.date().isoformat(), sid, item, stock, stock, unit[item], 0.0))
    return (
        pd.DataFrame(
            purchases,
            columns=[
                "po_number",
                "order_date",
                "delivery_date",
                "store_id",
                "supplier_id",
                "ingredient_id",
                "qty",
                "unit",
                "unit_cost",
                "line_total",
                "order_type",
            ],
        ),
        pd.DataFrame(
            counts,
            columns=["count_date", "store_id", "ingredient_id", "book_qty", "counted_qty", "unit", "variance_qty"],
        ),
    )


def _expenses(sales: pd.DataFrame, orders: pd.DataFrame, staff: list) -> pd.DataFrame:
    month = lambda s: pd.to_datetime(s).dt.strftime("%Y-%m")  # noqa: E731
    revenue = sales.assign(m=month(sales["transaction_date"])).groupby(["store_id", "m"])["line_total"].sum()
    o = orders.assign(m=month(orders["d"]))
    card = o[o["pay"].isin(["Card", "In-app"])].groupby(["store_id", "m"])["total"].sum()
    app = o[o["channel"] == "Delivery app"].groupby(["store_id", "m"])["total"].sum()
    s = pd.DataFrame(staff, columns=["d", "store_id", "h", "on", "hours", "n"])
    hours = s.assign(m=month(s["d"])).groupby(["store_id", "m"])["hours"].sum()
    rows = []
    for sid, _, _, seats, _, _, rent, util, _, _ in STORES:
        for m in sorted({k[1] for k in revenue.index}):
            payroll = round(float(hours.get((sid, m), 0.0)) * WAGE, 2)
            amounts = {
                "6100": payroll,
                "6110": round(payroll * 0.12, 2),
                "6200": float(rent),
                "6300": float(util) + round(float(revenue.get((sid, m), 0.0)) * 0.01, 2),
                "6400": round(float(card.get((sid, m), 0.0)) * 0.027, 2),
                "6410": round(float(app.get((sid, m), 0.0)) * 0.25, 2),
            }
            for code, name, per_seat in EXPENSES:
                amount = amounts[code] if per_seat is None else round(per_seat * seats, 2)
                rows.append((m, sid, code, name, amount))
    return pd.DataFrame(rows, columns=["month", "store_id", "account_code", "account_name", "amount"])
