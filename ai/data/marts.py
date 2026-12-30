"""Marts: clean, engine-ready tables built ONCE per run from the snapshot.

Ported from notebooks/01_data_engineering.ipynb (where every step is explained and visualised).
Engines read these instead of each recomputing costs, daily totals or item usage:

    ctx.marts.sales            sales lines + unit_cost, line_cost, line_margin, hour, price_flag
    ctx.marts.branch_daily     day x branch: net_sales, orders, cogs, waste, labour, channel mix, lag features
    ctx.marts.branch_hourly    day x branch x hour: sales, orders, staff, orders per labour hour
    ctx.marts.product_daily    day x branch x product, zeros filled (a real zero: the branch traded that day)
    ctx.marts.item_daily       day x branch x item: usage, waste, receipts, price
    ctx.marts.branch_month     month x branch P&L
    ctx.marts.product_cost_wide / item_price_wide   day x product / day x item cost in force

Every mart is capability-aware: if the client has no BOM, no labour hours or no inventory, the marts that
need them return None (or fall back, e.g. product.unit_cost for COGS) instead of inventing numbers.

Several POS systems per tenant: capabilities are checked PER BRANCH (from Capabilities.sources). If a
branch's POS does not track waste, its waste_cost is NaN (unknown), never 0, and `waste_tracked` is False.
`master_product_id` links the same product across POS systems so branches can be compared.
Column names follow contracts/data.py.
"""

from __future__ import annotations

import logging
from functools import cached_property
from typing import TYPE_CHECKING

import numpy as np
import pandas as pd

from data.calendar import WEEKENDS, weekend_flags

if TYPE_CHECKING:
    from data.snapshot import Snapshot

log = logging.getLogger(__name__)

# Below this share of net sales with a known cost, COGS and every margin are hidden (NaN), never computed on a
# partial cost (D-P1, Mohamed 16 Dec 2026; Phase 1 item 5). The coverage itself is kept on the marts.
COST_COVERAGE_MIN = 0.95


# ---------------------------------------------------------------- pure building blocks (also used by quality)
def item_price_wide(prices: pd.DataFrame, dates: pd.DatetimeIndex) -> pd.DataFrame:
    """dates x item_id: the price list in force each day. Before an item's first price row the price is unknown
    (NaN): forward-fill only, never back-fill (repo rule 6)."""
    p = prices.assign(
        effective_from=pd.to_datetime(prices["effective_from"]), unit_cost=pd.to_numeric(prices["unit_cost"])
    )
    wide = p.pivot_table(index="effective_from", columns="item_id", values="unit_cost", aggfunc="last")
    return wide.reindex(dates.union(wide.index)).ffill().reindex(dates)


def product_cost_wide(
    products: pd.DataFrame,
    dates: pd.DatetimeIndex,
    bom: pd.DataFrame | None = None,
    price_wide: pd.DataFrame | None = None,
) -> pd.DataFrame:
    """dates x product_id unit cost.

    With a BOM: recipe qty x item price in force that day. Products without a recipe (or clients without
    the BOM module) use product.unit_cost. Unknown stays unknown (NaN): a product with no cost and no recipe, or a
    recipe with an item whose price is not known that day.
    """
    cost_list = products["unit_cost"] if "unit_cost" in products.columns else pd.Series(np.nan, index=products.index)
    fallback = pd.to_numeric(cost_list.set_axis(products["product_id"]), errors="coerce")
    base = pd.DataFrame(np.tile(fallback.to_numpy(), (len(dates), 1)), index=dates, columns=fallback.index)
    if bom is None or bom.empty or price_wide is None:
        return base
    recipe = bom.pivot_table(
        index="product_id", columns="item_id", values="qty_per_unit", aggfunc="sum", fill_value=0.0
    )
    price = price_wide.reindex(columns=recipe.columns)
    cost = price.fillna(0.0) @ recipe.T
    used = (recipe.T > 0).astype(float)
    cost = cost.mask((price.isna().astype(float) @ used) > 0)  # an ingredient with no known price: cost unknown
    shared = cost.columns.intersection(base.columns)
    base[shared] = cost[shared]  # the recipe is the cost, even when unknown (not the product's own unit_cost)
    extra = cost.columns.difference(base.columns)  # recipes for products missing from the product list
    return pd.concat([base, cost[extra]], axis=1) if len(extra) else base


def is_urgent(purchases: pd.DataFrame) -> pd.Series:
    """Whether each purchase line was an urgent order (order_type is optional: False when .NET does not send it)."""
    if "order_type" not in purchases.columns:
        return pd.Series(False, index=purchases.index)
    return purchases["order_type"].fillna("").astype(str).str.lower().str.contains("urgent")


def safe_div(a: pd.Series, b: pd.Series) -> pd.Series:
    """a / b, unknown (NaN) where b is 0: a share of nothing has no value, and infinity is not valid JSON."""
    return a / b.where(b != 0)


def network_weights(own: pd.DataFrame, min_days: int) -> pd.DataFrame:
    """branch_id, business_date, weight: how much each branch's day counts in a sum over the network. A day one branch
    did not send is unknown, never zero, so its other days of that weekday stand for it: (the network's days of the
    weekday) / (the branch's own). A weekday a branch never trades adds nothing: its day off. A branch with fewer than
    `min_days` days in `own` (Marts.own_days) is left out: too little to stand for the rest."""
    d = own.loc[own.groupby("branch_id")["business_date"].transform("size") >= min_days, ["branch_id", "business_date"]]
    dow = d["business_date"].dt.day_of_week.rename("dow")
    days = d["business_date"].groupby(dow).nunique()
    return d.assign(weight=dow.map(days) / d.groupby(["branch_id", dow])["business_date"].transform("size"))


def weighted(rows: pd.DataFrame, weights: pd.DataFrame, columns: list[str]) -> pd.DataFrame:
    """The rows of the branch-days in `weights`, with `columns` multiplied by their weight."""
    out = rows.astype({"branch_id": str}).merge(weights, on=["branch_id", "business_date"])
    out[columns] = out[columns].mul(out["weight"], axis=0)
    return out


def theoretical_usage(sales: pd.DataFrame, bom: pd.DataFrame) -> pd.DataFrame:
    """Item usage implied by sales: units sold x recipe qty. Columns: business_date, branch_id, item_id, usage_qty."""
    sold = sales.groupby(["business_date", "branch_id", "product_id"], as_index=False)["qty"].sum()
    use = sold.merge(bom[["product_id", "item_id", "qty_per_unit"]], on="product_id")
    use["usage_qty"] = use["qty"] * use["qty_per_unit"]
    return use.groupby(["business_date", "branch_id", "item_id"], as_index=False)["usage_qty"].sum()


def inventory_balance(
    stock_counts: pd.DataFrame, purchases: pd.DataFrame | None, usage: pd.DataFrame, waste: pd.DataFrame | None
) -> pd.DataFrame:
    """Per branch x item: opening count + delivered - usage - waste vs closing stock.

    gap_pct_of_flow is the smaller of the two gaps (vs book stock, and vs counted stock after the count
    variances) as a % of the item's flow. Under ~1% means the stock movements explain the counts.
    """
    sc = stock_counts.assign(count_date=pd.to_datetime(stock_counts["count_date"]))
    first, last = sc["count_date"].min(), sc["count_date"].max()
    key = ["branch_id", "item_id"]
    opening = sc[sc["count_date"] == first].set_index(key)["counted_qty"]
    closing = sc[sc["count_date"] == last].set_index(key)
    variances = sc[sc["count_date"] > first].groupby(key)["variance_qty"].sum()

    def window(df: pd.DataFrame | None, col: str, val: str) -> pd.Series:
        if df is None or df.empty:
            return opening.iloc[:0]  # nothing recorded, on the same index: an index of another kind loses the ids
        d = pd.to_datetime(df[col])
        return df[(d > first) & (d <= last)].groupby(key)[val].sum()

    bal = pd.DataFrame(
        {
            "opening": opening,
            "purchased": window(purchases, "delivery_date", "qty"),
            "used": window(usage, "business_date", "usage_qty"),
            "wasted": window(waste, "waste_date", "qty"),
            "closing_book": closing["book_qty"],
            "closing_counted": closing["counted_qty"],
            "count_variances": variances,
        }
    ).fillna(0.0)
    bal["expected_closing"] = bal["opening"] + bal["purchased"] - bal["used"] - bal["wasted"]
    bal["gap_vs_book"] = bal["closing_book"] - bal["expected_closing"]
    bal["gap_vs_counted"] = bal["closing_counted"] - (bal["expected_closing"] + bal["count_variances"])
    flow = bal[["purchased", "used"]].max(axis=1).clip(lower=1.0)
    bal["gap_pct_of_flow"] = bal[["gap_vs_book", "gap_vs_counted"]].abs().min(axis=1) / flow * 100
    return bal.reset_index()


def _coverage_sums(sales: pd.DataFrame) -> pd.DataFrame:
    """Per sales line: its net amount where the cost is known / the list price is known, and the line counts,
    for cost_coverage and price_coverage (summed per day or month by the marts)."""
    known, priced = sales["line_cost"].notna(), sales["price_vs_list"].notna()
    keep = ["business_date", "branch_id", "order_id", "line_id", "qty", "net_amount", "line_cost"]
    return sales[keep].assign(  # only what the marts aggregate: not a copy of every sales column
        _known_sales=sales["net_amount"].where(known, 0.0),
        _priced_sales=sales["net_amount"].where(priced, 0.0),
        _known_lines=known.astype(int),
        _priced_lines=priced.astype(int),
    )


COVERAGE_AGG = {
    "_known_sales": ("_known_sales", "sum"),
    "_priced_sales": ("_priced_sales", "sum"),
    "_known_lines": ("_known_lines", "sum"),
    "_priced_lines": ("_priced_lines", "sum"),
    "_lines": ("line_id", "size"),
}


def _apply_coverage(d: pd.DataFrame, hide: list[str]) -> pd.DataFrame:
    """cost_coverage and price_coverage (share of net sales, or of lines where net sales are 0), then the columns in
    `hide` set to NaN where cost_coverage < COST_COVERAGE_MIN (D-P1): no COGS or margin on a partial cost."""

    def share(amount: str, lines: str) -> pd.Series:
        by_lines = d[lines] / d["_lines"]
        return (d[amount] / d["net_sales"]).where(d["net_sales"] != 0, by_lines).clip(0.0, 1.0)

    d["cost_coverage"] = share("_known_sales", "_known_lines")
    d["price_coverage"] = share("_priced_sales", "_priced_lines")
    d.loc[d["cost_coverage"] < COST_COVERAGE_MIN, [c for c in hide if c in d.columns]] = np.nan
    return d.drop(columns=list(COVERAGE_AGG))


def sum_or_unknown(df: pd.DataFrame, by: str | list[str], col: str) -> pd.Series:
    """The sum of `col` per group, NaN where any part is NaN: a total with an unknown part is unknown (rule 6)."""
    g = df.groupby(by)[col]
    return g.sum().where(~df[col].isna().groupby([df[k] for k in ([by] if isinstance(by, str) else by)]).any())


# ---------------------------------------------------------------- the per-run view
class Marts:
    """Lazy, cached marts for one snapshot. Each property is computed on first use, then reused."""

    def __init__(self, snapshot: Snapshot):
        self.snap = snapshot

    def _get(self, dataset: str) -> pd.DataFrame | None:
        from data.snapshot import DATASET_CAPABILITY  # local import: snapshot -> quality -> marts

        if not self.snap.has(DATASET_CAPABILITY[dataset]) or dataset not in self.snap.tables:
            return None
        return self.snap.tables[dataset]

    @property
    def labour_account_codes(self) -> list[str]:
        return list(self.snap.capabilities.labour_account_codes)

    # ---- several POS systems: what each branch really has
    @cached_property
    def branch_capabilities(self) -> dict[str, set[str]]:
        from contracts.data import branch_capabilities

        branches = self.snap.tables.get("branches")
        ids = [str(b) for b in branches["branch_id"]] if branches is not None else []
        ids += [str(b) for b in self.snap.table("sales-lines")["branch_id"].unique() if str(b) not in ids]
        caps = branch_capabilities(self.snap.capabilities, ids)
        tenant = set(self.snap.capabilities.available)
        return {b: c & tenant for b, c in caps.items()}

    def branches_with(self, capability: str) -> list[str]:
        """Branches whose data source provides `capability` (e.g. engines restrict inventory to these)."""
        return sorted(b for b, caps in self.branch_capabilities.items() if capability in caps)

    def _untracked(self, df: pd.DataFrame, capability: str, columns: list[str]) -> pd.DataFrame:
        """Set columns to NaN (unknown) for branches whose source does not provide `capability`."""
        missing = ~df["branch_id"].isin(self.branches_with(capability))
        cols = [c for c in columns if c in df.columns]
        if missing.any() and cols:
            df.loc[missing, cols] = np.nan
        return df

    def _activity_grid(self, activity: pd.DataFrame, key: str) -> pd.DataFrame:
        """Daily rows for every branch x <key> pair, starting when the pair could have had activity:
        the later of (the branch's first sale, the <key>'s first activity anywhere in the tenant).

        Days before a branch opened or before a product was launched are left out (no demand to learn there),
        but a slow seller that was already on the menu keeps its real zero days before its first sale here.
        """
        branch_start = self.sales.groupby("branch_id")["business_date"].min().rename("branch_start")
        key_start = activity.groupby(key)["business_date"].min().rename("key_start")
        pairs = (
            activity[["branch_id", key]].drop_duplicates().join(branch_start, on="branch_id").join(key_start, on=key)
        )
        pairs["start"] = pairs[["branch_start", "key_start"]].max(axis=1)
        grid = pairs[["branch_id", key, "start"]].merge(pd.DataFrame({"business_date": self.dates}), how="cross")
        return grid[grid["business_date"] >= grid["start"]].drop(columns="start").reset_index(drop=True)

    @cached_property
    def branch_countries(self) -> dict[str, str | None]:
        """branch_id -> ISO country. The weekend depends on it (data/calendar.py); an unknown country gets no
        weekend flag (<NA>) and a warning, never a default."""
        b = self.snap.tables.get("branches")
        if b is None or "country" not in b.columns:
            b = pd.DataFrame({"branch_id": [], "country": []})
        out = {
            str(i): (str(c).upper() if pd.notna(c) and str(c).strip() else None)
            for i, c in zip(b["branch_id"], b["country"], strict=True)
        }
        unknown = sorted(set(self.sales["branch_id"].astype(str)) - {k for k, v in out.items() if v in WEEKENDS})
        if unknown:
            log.warning("no weekend rule for the country of branches %s: is_weekend stays unknown", unknown)
        return out

    @cached_property
    def master_product(self) -> pd.Series:
        """product_id -> master_product_id (the product itself when no master is set)."""
        p = self.snap.table("products")
        master = p["master_product_id"] if "master_product_id" in p.columns else pd.Series(None, index=p.index)
        return pd.Series(
            master.where(master.notna(), p["product_id"]).astype(str).to_numpy(), index=p["product_id"].astype(str)
        )

    @cached_property
    def complete_until(self) -> dict[str, pd.Timestamp]:
        """branch_id -> last business day its data is complete: the data_until its source reports, else the branch's
        last sale (observed, as the forecast does). Periods ending later are not final (Phase 1 item 7)."""
        out = {b: pd.Timestamp(d) for b, d in self.sale_span["last"].items()}
        for src in self.snap.capabilities.sources:
            # only a source that sends sales says when the sales are complete (an ERP's expenses lag on their own)
            if src.data_until is not None and (src.kind == "pos" or "sales" in src.capabilities):
                for b in src.branch_ids:
                    if b in out:
                        out[b] = min(out[b], pd.Timestamp(src.data_until))
        return out

    @cached_property
    def sale_span(self) -> pd.DataFrame:
        """branch_id (str) -> first and last day with sales."""
        span = self.sales.groupby("branch_id")["business_date"].agg(first="min", last="max")
        span.index = span.index.astype(str)
        return span

    # ---- calendar and prices
    @cached_property
    def dates(self) -> pd.DatetimeIndex:
        d = pd.to_datetime(self.snap.table("sales-lines")["business_date"])
        return pd.date_range(d.min().normalize(), d.max().normalize(), freq="D")

    @cached_property
    def calendar(self) -> pd.DataFrame:
        cal = pd.DataFrame({"date": self.dates})
        cal["dow"] = cal["date"].dt.day_of_week
        cal["day_name"] = cal["date"].dt.day_name()
        cal["iso_week"] = cal["date"].dt.isocalendar().week.astype(int)
        cal["month"] = cal["date"].dt.strftime("%Y-%m")
        cal["day_of_month"] = cal["date"].dt.day
        cal["is_month_end"] = cal["date"].dt.is_month_end
        return cal

    @cached_property
    def item_price_wide(self) -> pd.DataFrame | None:
        prices, items = self._get("item-prices"), self._get("items")
        flat = (
            pd.to_numeric(items.set_index("item_id")["base_unit_cost"], errors="coerce")
            if items is not None and not items.empty
            else None
        )
        if prices is None or prices.empty:
            if flat is None:
                return None
            return pd.DataFrame(np.tile(flat.to_numpy(), (len(self.dates), 1)), index=self.dates, columns=flat.index)
        wide = item_price_wide(prices, self.dates)
        if flat is None:
            return wide
        # an item with no price row yet (or none at all) costs its declared base cost: a stated value, not a
        # back-fill of a later price; an item with neither stays unknown
        wide = wide.reindex(columns=wide.columns.union(flat.index))
        return wide.fillna(flat)

    @cached_property
    def recipe_products(self) -> frozenset[str]:
        """Products costed from a recipe (the ingredient prices in force each day). Every other product is costed from
        the product list's single `unit_cost`, which has no date: today's cost applied to past days (P2-7)."""
        bom = self._get("bom")
        return frozenset(bom["product_id"].astype(str)) if bom is not None and not bom.empty else frozenset()

    @cached_property
    def product_cost_wide(self) -> pd.DataFrame:
        return product_cost_wide(self.snap.table("products"), self.dates, self._get("bom"), self.item_price_wide)

    # ---- facts
    @cached_property
    def sales(self) -> pd.DataFrame:
        s = self.snap.table("sales-lines").copy()
        s["business_date"] = pd.to_datetime(s["business_date"])
        s["hour"] = pd.to_numeric(s["time"].astype(str).str[:2], errors="coerce").astype("Int64")
        cost = self.product_cost_wide.stack()
        idx = pd.MultiIndex.from_arrays([s["business_date"], s["product_id"].astype(str)])
        s["unit_cost"] = cost.reindex(idx).to_numpy()  # unknown stays NaN (item 5); see cost_coverage
        s["master_product_id"] = s["product_id"].astype(str).map(self.master_product).fillna(s["product_id"])
        s["line_cost"] = s["qty"] * s["unit_cost"]
        s["line_margin"] = s["net_amount"] - s["line_cost"]
        prices = self.snap.table("products").set_index("product_id")["list_price"]
        list_price = pd.to_numeric(s["product_id"].map(prices), errors="coerce")
        s["price_vs_list"] = (s["unit_price"] / list_price).round(3)
        s["price_flag"] = np.select(
            [s["price_vs_list"] > 1.001, s["price_vs_list"] < 0.999], ["above_list", "below_list"], "list"
        )
        return s

    @cached_property
    def item_usage_daily(self) -> pd.DataFrame | None:
        bom = self._get("bom")
        return None if bom is None else theoretical_usage(self.sales, bom)

    # ---- marts
    @cached_property
    def branch_daily(self) -> pd.DataFrame:
        """Full branch x day grid. A day with no sales is kept with is_missing_day=True and NaN, never 0."""
        key = ["business_date", "branch_id"]
        s = _coverage_sums(self.sales)
        d = s.groupby(key).agg(
            net_sales=("net_amount", "sum"),
            orders=("order_id", "nunique"),
            items_sold=("qty", "sum"),
            lines=("line_id", "size"),
            cogs=("line_cost", "sum"),  # the known costs; hidden below COST_COVERAGE_MIN (_apply_coverage)
            **COVERAGE_AGG,
        )
        waste = self._get("waste")
        if waste is not None:
            w = waste.assign(business_date=pd.to_datetime(waste["waste_date"]))
            d["waste_cost"] = w.groupby(key)["cost"].sum().reindex(d.index).fillna(0.0)
        orders = self._get("orders")
        if orders is not None and "channel" in orders.columns and orders["channel"].notna().any():
            o = orders.assign(business_date=pd.to_datetime(orders["business_date"]))
            mix = o.groupby(key)["channel"].value_counts(normalize=True).unstack(fill_value=0.0)
            mix.columns = [f"share_{str(c).lower().replace(' ', '_').replace('-', '_')}" for c in mix.columns]
            d = d.join(mix)
        labour = self._get("labour-hours")
        if labour is not None:
            lab = labour.assign(business_date=pd.to_datetime(labour["business_date"]))
            d = d.join(lab.groupby(key).agg(labour_hours=("labour_hours", "sum"), peak_staff=("staff_on_shift", "max")))

        # Each branch's grid starts at ITS first sale: days before a branch opened are not "missing data".
        first = s.groupby("branch_id")["business_date"].min()
        grid = pd.MultiIndex.from_tuples(
            [(day, b) for b, start in first.sort_index().items() for day in self.dates[self.dates >= start]], names=key
        )
        d = d.reindex(grid)
        d["is_missing_day"] = d["net_sales"].isna()
        until = d.index.get_level_values("branch_id").astype(str).map(self.complete_until)
        d["is_final"] = d.index.get_level_values("business_date") <= until
        d["aov"] = d["net_sales"] / d["orders"]
        waste_cost = d["waste_cost"].fillna(0.0) if "waste_cost" in d else 0.0  # unknown waste counts as 0 here;
        d["gross_profit"] = d["net_sales"] - d["cogs"] - waste_cost  # see waste_tracked
        d["gross_margin_pct"] = safe_div(d["gross_profit"], d["net_sales"]) * 100
        d = _apply_coverage(d, ["cogs", "gross_profit", "gross_margin_pct"])
        if "labour_hours" in d:
            d["sales_per_labour_hour"] = safe_div(d["net_sales"], d["labour_hours"])
        d = d.reset_index()
        d["waste_tracked"] = d["branch_id"].isin(self.branches_with("waste"))
        d = self._untracked(d, "waste", ["waste_cost"])
        d = self._untracked(d, "labour_hours", ["labour_hours", "peak_staff", "sales_per_labour_hour"])
        d = self._untracked(d, "orders", [c for c in d.columns if c.startswith("share_")])
        d = d.merge(self.calendar.rename(columns={"date": "business_date"}), on="business_date")
        d["is_weekend"] = weekend_flags(d["business_date"], d["branch_id"].map(self.branch_countries))
        d = d.sort_values(["branch_id", "business_date"]).reset_index(drop=True)
        g = d.groupby("branch_id")["net_sales"]
        d["net_sales_lag_7"] = g.shift(7)  # same weekday last week
        d["net_sales_roll7_prev"] = g.transform(lambda x: x.shift(1).rolling(7, min_periods=5).mean())
        d["net_sales_roll28_prev"] = g.transform(lambda x: x.shift(1).rolling(28, min_periods=20).mean())
        return d

    def own_days(self, window: int | None = None) -> pd.DataFrame:
        """The branch_daily rows (branch_id as text) of each branch's complete trading days, among the tenant's last
        `window` complete dates. A day a branch did not send, or sent only in part, is not in it: unknown, never 0."""
        d = self.branch_daily
        d = d[d["is_final"].astype(bool) & ~d["is_missing_day"].astype(bool)].astype({"branch_id": str})
        return d if window is None else d[d["business_date"].isin(sorted(d["business_date"].unique())[-window:])]

    @cached_property
    def branch_hourly(self) -> pd.DataFrame:
        key = ["business_date", "branch_id", "hour"]
        h = self.sales.groupby(key).agg(net_sales=("net_amount", "sum"), orders=("order_id", "nunique"))
        labour = self._get("labour-hours")
        if labour is not None:
            lab = labour.assign(
                business_date=pd.to_datetime(labour["business_date"]), hour=labour["hour"].astype("Int64")
            ).set_index(key)
            h = h.join(lab[["staff_on_shift", "labour_hours"]], how="outer")
            h[["net_sales", "orders"]] = h[["net_sales", "orders"]].fillna(0)
            h["orders_per_labour_hour"] = safe_div(h["orders"], h["labour_hours"])
        h = h.reset_index()
        h["dow"] = h["business_date"].dt.day_of_week
        return h

    @cached_property
    def product_daily(self) -> pd.DataFrame:
        key = ["business_date", "branch_id", "product_id"]
        s = self.sales[[*key, "qty", "net_amount", "line_cost"]]
        agg = s.groupby(key).agg(qty=("qty", "sum"), net_sales=("net_amount", "sum"))
        agg["cost"] = sum_or_unknown(s, key, "line_cost")  # one line with an unknown cost: the day's cost is unknown
        grid = self._activity_grid(self.sales[["branch_id", "product_id", "business_date"]], "product_id")
        out = grid.merge(agg.reset_index(), on=key, how="left")
        sold = out["qty"].notna()  # a grid day with no sales: a real zero cost; a sold day keeps its NaN
        out = out.fillna({"qty": 0.0, "net_sales": 0.0})
        out.loc[~sold, "cost"] = 0.0
        out["margin"] = out["net_sales"] - out["cost"]
        out["master_product_id"] = out["product_id"].astype(str).map(self.master_product).fillna(out["product_id"])
        return out.sort_values(key).reset_index(drop=True)

    @cached_property
    def item_daily(self) -> pd.DataFrame | None:
        """Day x branch x item: theoretical usage, waste, receipts and the price in force."""
        parts: list[pd.DataFrame] = []
        key = ["business_date", "branch_id", "item_id"]
        if self.item_usage_daily is not None:
            parts.append(self.item_usage_daily.set_index(key))
        waste = self._get("waste")
        if waste is not None:
            w = waste.assign(business_date=pd.to_datetime(waste["waste_date"]))
            parts.append(w.groupby(key).agg(waste_qty=("qty", "sum"), waste_cost=("cost", "sum")))
        purchases = self._get("purchases")
        if purchases is not None:
            p = purchases.assign(
                business_date=pd.to_datetime(purchases["delivery_date"]),
                is_urgent=is_urgent(purchases),
            )
            parts.append(
                p.groupby(key).agg(
                    received_qty=("qty", "sum"), received_cost=("line_total", "sum"), urgent_lines=("is_urgent", "sum")
                )
            )
        if not parts:
            return None
        acts = pd.concat([x.reset_index()[["branch_id", "item_id", "business_date"]] for x in parts])
        grid = self._activity_grid(acts, "item_id").set_index(key)
        out = grid.join(parts).fillna(0.0).reset_index()
        if self.item_price_wide is not None:
            price = self.item_price_wide.stack()
            idx = pd.MultiIndex.from_arrays([out["business_date"], out["item_id"]])
            out["unit_cost"] = price.reindex(idx).to_numpy()
        return out.sort_values(key).reset_index(drop=True)

    @cached_property
    def branch_month(self) -> pd.DataFrame:
        """Month x branch P&L, same definitions as the metrics registry."""
        s = _coverage_sums(self.sales).assign(month=self.sales["business_date"].dt.strftime("%Y-%m"))
        m = s.groupby(["branch_id", "month"]).agg(
            net_sales=("net_amount", "sum"),
            orders=("order_id", "nunique"),
            items_sold=("qty", "sum"),
            cogs=("line_cost", "sum"),  # the known costs; hidden below COST_COVERAGE_MIN (_apply_coverage)
            **COVERAGE_AGG,
        )
        waste = self._get("waste")
        m["waste_cost"] = 0.0
        if waste is not None:
            w = waste.assign(month=pd.to_datetime(waste["waste_date"]).dt.strftime("%Y-%m"))
            m["waste_cost"] = w.groupby(["branch_id", "month"])["cost"].sum().reindex(m.index).fillna(0.0)
        expenses = self._get("expenses")
        if expenses is not None:
            e = expenses.assign(account_code=expenses["account_code"].astype(str))
            # a month with no expense rows has unknown opex, not 0 (Phase 1 item 7)
            booked = e.groupby(["branch_id", "month"])["amount"].sum().reindex(m.index)
            m["opex"] = booked
            lab = e[e["account_code"].isin(self.labour_account_codes)]
            labour = lab.groupby(["branch_id", "month"])["amount"].sum().reindex(m.index)
            # no account declared as labour: which expenses are labour is unknown, so its cost is unknown, never 0
            m["labour_cost"] = labour.fillna(0.0).where(booked.notna() & bool(self.labour_account_codes))
            m["operating_profit"] = m["net_sales"] - m["cogs"] - m["waste_cost"] - m["opex"]
            m["labour_pct"] = safe_div(m["labour_cost"], m["net_sales"]) * 100
            m["operating_margin_pct"] = safe_div(m["operating_profit"], m["net_sales"]) * 100
        m["cost_of_sales_pct"] = safe_div(m["cogs"] + m["waste_cost"], m["net_sales"]) * 100
        m = _apply_coverage(m, ["cogs", "cost_of_sales_pct", "operating_profit", "operating_margin_pct"])
        m = m.reset_index()
        # final once the month's last day is complete; an open month's figures are partial (labelled by is_final)
        months = pd.PeriodIndex(m["month"], freq="M")
        m["is_final"] = months.to_timestamp(how="end").normalize() <= m["branch_id"].astype(str).map(
            self.complete_until
        )
        # a branch that started trading after the 1st has a partial first month: final, but not a whole month
        first = self.sale_span["first"]
        m["is_complete_month"] = m["is_final"] & (months.to_timestamp() >= m["branch_id"].astype(str).map(first))
        # Untracked waste: waste_cost is unknown (NaN), while cost % and profit count it as 0, like the
        # client's own books would. Missing expenses make profit unknown: it cannot be computed without them.
        m["waste_tracked"] = m["branch_id"].isin(self.branches_with("waste"))
        m = self._untracked(m, "waste", ["waste_cost"])
        return self._untracked(
            m, "expenses", ["opex", "labour_cost", "operating_profit", "labour_pct", "operating_margin_pct"]
        )

    @cached_property
    def inventory_balance(self) -> pd.DataFrame | None:
        counts, usage = self._get("stock-counts"), self.item_usage_daily
        if counts is None or counts.empty or usage is None:
            return None
        return inventory_balance(counts, self._get("purchases"), usage, self._get("waste"))
