"""Stock on hand and on order per branch and item, shared by the inventory and recipe_bom engines.

on_hand  = the last stock count's counted quantity, plus deliveries after that count, less the usage implied by sales
           (sales x recipe) and the recorded waste after it, up to the snapshot's last day. Never below zero. No count
           for a branch-item: unknown (NaN), never zero.
on_order = purchase lines ordered on or before the last day and delivered after it (the PO is still open).
missing_days = days after the count whose sales did not arrive, or only in part. What was used on them is unknown, so
           on_hand is the most there can be; the least is on_hand - missing_days x the usual use per day.

Tables (all from .NET, C-068): stock-counts, purchases, waste, bom (with sales-lines), items, suppliers.
"""

from __future__ import annotations

import pandas as pd

from engines.base import RunContext

KEY = ["branch_id", "item_id"]
DAY_OFF_DAYS = 56  # a weekday without one trading day in 8 weeks is a day off,
MIN_KNOWN_DAYS = 14  # said only of a branch with two weeks of data in them


def _gap_days(ctx: RunContext) -> pd.DataFrame:
    """branch_id, business_date: days since a branch's first sale without complete sales, its weekly day off aside."""
    d = ctx.marts.branch_daily
    d = pd.DataFrame({
        "branch_id": d["branch_id"].astype(str), "business_date": d["business_date"],
        "dow": d["business_date"].dt.day_of_week,
        "known": d["is_final"].astype(bool) & ~d["is_missing_day"].astype(bool),
    })  # fmt: skip
    recent = d[d["business_date"] > d["business_date"].max() - pd.Timedelta(days=DAY_OFF_DAYS)]
    known = recent.pivot_table(index="branch_id", columns="dow", values="known", aggfunc="sum")
    off = known.eq(0).mul(known.sum(axis=1) >= MIN_KNOWN_DAYS, axis=0).stack()
    is_off = pd.MultiIndex.from_frame(d[["branch_id", "dow"]]).isin(off[off].index)
    return d.loc[~d["known"] & ~is_off, ["branch_id", "business_date"]]


def positions(ctx: RunContext) -> pd.DataFrame:
    """branch_id, item_id, count_date, on_hand (NaN when never counted), on_order (NaN without a purchases table),
    missing_days."""
    snap, m = ctx.snapshot, ctx.marts
    as_of = pd.Timestamp(snap.window[1])
    counts = snap.tables.get("stock-counts")
    purchases = snap.tables.get("purchases")
    waste = snap.tables.get("waste")
    usage = m.item_usage_daily
    frames = []
    if counts is not None and not counts.empty:
        c = counts.assign(count_date=pd.to_datetime(counts["count_date"]), branch_id=counts["branch_id"].astype(str))
        c = c[c["count_date"] <= as_of].sort_values("count_date")
        frames.append(c.groupby(KEY, as_index=False).last()[[*KEY, "count_date", "counted_qty"]])
    last = frames[0] if frames else pd.DataFrame(columns=[*KEY, "count_date", "counted_qty"])
    on_order = pd.DataFrame(columns=[*KEY, "on_order"])
    if purchases is not None and not purchases.empty:
        p = purchases.assign(
            order_date=pd.to_datetime(purchases["order_date"]),
            delivery_date=pd.to_datetime(purchases["delivery_date"]),
            branch_id=purchases["branch_id"].astype(str),
        )
        open_po = p[(p["order_date"] <= as_of) & (p["delivery_date"] > as_of)]
        on_order = open_po.groupby(KEY, as_index=False).agg(on_order=("qty", "sum"))
    out = last.merge(on_order, on=KEY, how="outer")
    # no purchases table at all: what is on order is unknown (NaN), never 0 (P2-6); a table with no open order is 0
    out["on_order"] = out["on_order"].astype(float) if purchases is None else out["on_order"].fillna(0.0).astype(float)

    def since(df: pd.DataFrame | None, date_col: str, qty: str) -> pd.Series:
        if df is None or df.empty or last.empty:
            return pd.Series(0.0, index=pd.MultiIndex.from_frame(out[KEY]))
        d = df.assign(_d=pd.to_datetime(df[date_col]), branch_id=df["branch_id"].astype(str)).merge(
            last[[*KEY, "count_date"]], on=KEY
        )
        d = d[(d["_d"] > d["count_date"]) & (d["_d"] <= as_of)]
        return d.groupby(KEY)[qty].sum().reindex(pd.MultiIndex.from_frame(out[KEY]), fill_value=0.0)

    received = since(purchases, "delivery_date", "qty")
    used = since(usage, "business_date", "usage_qty")
    wasted = since(waste, "waste_date", "qty")
    on_hand = out["counted_qty"].to_numpy(dtype=float) + received.to_numpy() - used.to_numpy() - wasted.to_numpy()
    out["on_hand"] = pd.Series(on_hand).clip(lower=0.0).to_numpy()  # NaN (never counted) stays NaN
    gaps = _gap_days(ctx).merge(last[KEY], on="branch_id").assign(n=1)
    out["missing_days"] = since(gaps, "business_date", "n").astype(int).to_numpy()
    return out.drop(columns=["counted_qty"]).sort_values(KEY).reset_index(drop=True)


def item_info(ctx: RunContext) -> pd.DataFrame:
    """item_id, name, unit, shelf_life_days, lead_time_days (NaN when unknown), base_unit_cost."""
    items = ctx.snapshot.tables.get("items")
    if items is None or items.empty:
        return pd.DataFrame(columns=["item_id", "name", "unit", "shelf_life_days", "lead_time_days", "base_unit_cost"])
    info = items.assign(item_id=items["item_id"].astype(str))
    suppliers = ctx.snapshot.tables.get("suppliers")
    if suppliers is not None and "lead_time_days" in suppliers and "supplier_id" in info:
        lead = suppliers.set_index("supplier_id")["lead_time_days"]
        info["lead_time_days"] = info["supplier_id"].map(lead)
    else:
        info["lead_time_days"] = float("nan")
    cols = ["item_id", "name", "unit", "shelf_life_days", "lead_time_days", "base_unit_cost"]
    for col in cols:
        if col not in info:
            info[col] = float("nan")
    return info[cols]
