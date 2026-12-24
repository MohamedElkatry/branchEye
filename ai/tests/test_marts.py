"""data/marts.py: the engine-ready tables must reproduce the reference numbers and never invent data."""

import pandas as pd
import pytest

from data.marts import Marts
from scripts.run_metrics import CHECK
from tests.synthetic_coffee_chain import needs_real_demo_data


@pytest.fixture(scope="module")
def marts(snapshot):
    return Marts(snapshot)


def test_branch_month_matches_consistency_check(marts):
    ref = pd.read_csv(CHECK, dtype={"store_id": str}).rename(columns={"store_id": "branch_id"})
    m = marts.branch_month.merge(
        ref.add_suffix("_ref").rename(columns={"branch_id_ref": "branch_id", "month_ref": "month"}),
        on=["branch_id", "month"],
    )
    assert len(m) == 18
    for ours, theirs in [
        ("net_sales", "revenue_ref"),
        ("cogs", "cogs_recipe_ref"),
        ("waste_cost", "waste_ref"),
        ("opex", "opex_ref"),
        ("labour_cost", "labour_ref"),
    ]:
        assert (m[ours] - m[theirs]).abs().max() <= 0.01, ours
    assert (m["operating_profit"] - m["profit_ref"]).abs().max() <= 0.51  # reference rounded to dollars


@needs_real_demo_data  # exact facts of the real demo file
def test_product_cost_follows_price_changes(marts, snapshot):
    """Recipe x price on the last day = the product file's June cost (the mock serves unit_cost_jun)."""
    june = marts.product_cost_wide.iloc[-1]
    products = snapshot.table("products").set_index("product_id")["unit_cost"].astype(float)
    assert (june.reindex(products.index) - products).abs().max() < 0.01
    latte_jan, latte_jun = marts.product_cost_wide["38"].iloc[[0, -1]]
    assert latte_jun > latte_jan  # milk +8% from March


def test_branch_daily_is_a_full_grid_without_invented_zeros(marts):
    d = marts.branch_daily
    assert len(d) == len(marts.dates) * d["branch_id"].nunique()
    assert not d["is_missing_day"].any()  # the dataset has every day
    assert d["net_sales_lag_7"].isna().groupby(d["branch_id"]).sum().eq(7).all()  # leakage-free lags


@needs_real_demo_data  # exact facts of the real demo file
def test_product_daily_fills_real_zeros(marts):
    p = marts.product_daily
    # no gaps: each pair has one row per day from its start to the last day
    span = p.groupby(["branch_id", "product_id"])["business_date"].agg(["min", "max", "size"])
    assert ((span["max"] - span["min"]).dt.days + 1 == span["size"]).all()
    assert (p["qty"] == 0).any() and p["qty"].notna().all()
    assert abs(p["net_sales"].sum() - marts.sales["net_amount"].sum()) < 0.01


@needs_real_demo_data  # exact facts of the real demo file
def test_product_rows_start_at_launch_not_before(marts):
    """Flavour syrups (63) first sell on 7 Jan anywhere, then ~10 a day: that is a launch, so no zero rows
    before it. Chocolate (19) is on sale from 7 Jan but first sells at branch 3 on 8 Feb: its zero days at
    branch 3 between 7 Jan and 8 Feb are real (it was on the menu) and must be kept."""
    p = marts.product_daily
    start = p.groupby(["branch_id", "product_id"])["business_date"].min()
    assert start[("3", "63")] == pd.Timestamp("2023-01-07")
    assert start[("3", "19")] == pd.Timestamp("2023-01-07")
    pre = p[(p.branch_id == "3") & (p.product_id == "19") & (p.business_date < "2023-02-08")]
    assert len(pre) == 32 and (pre["qty"] == 0).all()


@needs_real_demo_data  # exact facts of the real demo file
def test_inventory_balances(marts):
    bal = marts.inventory_balance
    assert len(bal) == 188 and (bal["gap_pct_of_flow"] < 1).all()


def test_hourly_and_item_marts(marts):
    h = marts.branch_hourly
    assert {"orders_per_labour_hour", "staff_on_shift"} <= set(h.columns)
    i = marts.item_daily
    assert {"usage_qty", "waste_qty", "received_qty", "unit_cost"} <= set(i.columns)
    assert i["unit_cost"].notna().all()


def test_without_bom_costs_fall_back_to_product_cost(snapshot):
    import copy

    snap = copy.copy(snapshot)
    snap.capabilities = snapshot.capabilities.model_copy(
        update={"available": [c for c in snapshot.capabilities.available if c != "bom"]}
    )
    m = Marts(snap)
    assert m.item_usage_daily is None and m.inventory_balance is None
    cost = m.product_cost_wide
    assert (cost.iloc[0] == cost.iloc[-1]).all()  # flat product.unit_cost
