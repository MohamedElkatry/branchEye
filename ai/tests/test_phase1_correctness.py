"""Phase 1 correctness (docs/plans/PHASE_1.md items 5, 6, 7, 11): unknown is never zero in the marts, duplicate keys
on every table, is_final per period, and the run outcome when every engine skipped. Built before the insights,
which read the marts. Small hand-made tables: these check the rules, not any accuracy."""

from __future__ import annotations

import pandas as pd
import pytest

from data.quality import run_quality


@pytest.fixture(scope="module")
def snapshot():
    """The in-repo synthetic tenant with all 13 tables (tests/synthetic_tenant.py), so CI runs these tests: the
    coffee_chain demo data is git-ignored."""
    from tests.synthetic_tenant import snapshot as synthetic

    return synthetic()


def _tables(snapshot) -> dict[str, pd.DataFrame]:
    return {k: v.copy() for k, v in snapshot.tables.items()}


# ---------------------------------------------------------------- item 6: duplicate keys on all 13 tables
@pytest.mark.parametrize(
    ("table", "critical"),
    [
        ("labour-hours", True),
        ("stock-counts", True),
        ("item-prices", True),
        ("expenses", False),  # two real rows can share month, branch and account (split invoices): a warning
        ("waste", False),  # two waste entries for the same item, reason and day can both be real: a warning
        ("purchases", False),  # a PO can deliver one item on two dates (code review): a warning
        ("bom", False),  # a recipe listing an item twice is summed (code review): a warning
    ],
)
def test_duplicate_keys_are_checked_on_every_table(snapshot, table, critical) -> None:
    t = _tables(snapshot)
    assert table in t and not t[table].empty
    t[table] = pd.concat([t[table], t[table].iloc[[0]]], ignore_index=True)
    r = run_quality(t)
    found = [m for m in (r.errors if critical else r.warnings) if table in m and "duplicate keys" in m]
    assert found, (r.errors, r.warnings)
    if not critical:
        assert r.passed


def test_the_demo_tables_have_no_duplicate_keys(snapshot) -> None:
    r = run_quality(_tables(snapshot))
    assert not [m for m in r.errors + r.warnings if "duplicate keys" in m]


def test_an_overnight_branch_does_not_flag_every_late_line() -> None:
    from data.quality import QualityReport, check_business_rules

    branches = pd.DataFrame({"branch_id": ["N"], "name": ["night"], "opens": ["16:00"], "closes": ["02:00"]})
    sales = pd.DataFrame(
        {
            "line_id": ["a", "b", "c"],
            "order_id": ["o1", "o2", "o3"],
            "branch_id": ["N", "N", "N"],
            "product_id": ["p", "p", "p"],
            "business_date": ["2026-01-01"] * 3,
            "time": ["23:30", "01:15", "10:00"],  # inside, inside (after midnight), outside
            "qty": [1.0, 1.0, 1.0],
            "unit_price": [10.0, 10.0, 10.0],
            "net_amount": [10.0, 10.0, 10.0],
            "discount": [0.0, 0.0, 0.0],
        }
    )
    r = QualityReport()
    check_business_rules({"branches": branches, "sales-lines": sales}, r)
    hours = [c for c in r.checks if c["check"] == "sales inside opening hours"]
    assert hours and hours[0]["detail"].startswith("1 lines"), hours


# ---------------------------------------------------------------- item 5: unknown is never zero in the marts
def test_an_item_price_before_its_first_row_is_unknown_not_back_filled() -> None:
    from data.marts import item_price_wide

    prices = pd.DataFrame(
        {"item_id": ["i"], "supplier_id": ["s"], "effective_from": ["2026-01-03"], "unit_cost": [2.0]}
    )
    wide = item_price_wide(prices, pd.date_range("2026-01-01", "2026-01-04"))
    assert wide["i"].isna().tolist() == [True, True, False, False]


def test_a_product_cost_is_unknown_when_its_recipe_or_its_own_cost_is() -> None:
    from data.marts import product_cost_wide

    days = pd.date_range("2026-01-01", "2026-01-02")
    products = pd.DataFrame({"product_id": ["latte", "tea", "cake"], "unit_cost": [None, None, None]})
    bom = pd.DataFrame(
        {
            "product_id": ["latte", "latte", "tea"],
            "item_id": ["milk", "beans", "leaves"],
            "qty_per_unit": [0.2, 0.02, 0.01],
        }
    )
    prices = pd.DataFrame({"milk": [1.0, 1.0], "beans": [20.0, 20.0], "leaves": [None, 50.0]}, index=days)
    cost = product_cost_wide(products, days, bom, prices)
    assert cost["latte"].tolist() == pytest.approx([0.6, 0.6])  # 0.2 x 1 + 0.02 x 20; unknown leaves do not leak
    assert pd.isna(cost.loc[days[0], "tea"]) and cost.loc[days[1], "tea"] == pytest.approx(0.5)
    assert cost["cake"].isna().all()  # no recipe and no unit cost: unknown, not 0


@pytest.fixture(scope="module")
def unpriced(snapshot):
    """The demo tenant with every price row of its most used recipe item removed: that item's cost is unknown."""
    import copy

    from data.marts import Marts

    t = snapshot.tables
    item = t["bom"]["item_id"].value_counts().index[0]
    later = copy.copy(snapshot)
    later.tables = {
        **t,
        "item-prices": t["item-prices"][t["item-prices"]["item_id"] != item],
        "items": t["items"].assign(base_unit_cost=t["items"]["base_unit_cost"].where(t["items"]["item_id"] != item)),
    }
    uses = set(t["bom"].loc[t["bom"]["item_id"] == item, "product_id"].astype(str))
    return Marts(later), uses


def test_unknown_cost_stays_unknown_in_the_sales_and_product_marts(unpriced) -> None:
    m, uses = unpriced
    hit = m.sales["product_id"].astype(str).isin(uses)
    assert hit.any() and m.sales.loc[hit, "unit_cost"].isna().all() and m.sales.loc[hit, "line_cost"].isna().all()
    assert m.sales.loc[~hit, "unit_cost"].notna().all()
    pd_hit = m.product_daily["product_id"].astype(str).isin(uses) & (m.product_daily["qty"] > 0)
    assert m.product_daily.loc[pd_hit, ["cost", "margin"]].isna().all().all()


def test_margins_are_hidden_below_the_cost_coverage_threshold(unpriced) -> None:
    from data.marts import COST_COVERAGE_MIN

    m, _ = unpriced
    assert COST_COVERAGE_MIN == 0.95  # D-P1
    for mart in (m.branch_daily[~m.branch_daily["is_missing_day"]], m.branch_month):
        assert mart["cost_coverage"].between(0, 1).all() and (mart["cost_coverage"] < 1).any()
        low = mart["cost_coverage"] < COST_COVERAGE_MIN
        assert low.any()
        hidden = [c for c in ("cogs", "gross_profit", "gross_margin_pct", "cost_of_sales_pct", "operating_profit",
                              "operating_margin_pct") if c in mart]  # fmt: skip
        assert mart.loc[low, hidden].isna().all().all()
        assert mart.loc[~low, "cogs"].notna().all() if (~low).any() else True


def test_the_demo_tenant_has_full_cost_and_price_coverage(snapshot) -> None:
    from data.marts import Marts

    m = Marts(snapshot)
    for mart in (m.branch_daily[~m.branch_daily["is_missing_day"]], m.branch_month):
        assert (mart["cost_coverage"] == 1).all() and (mart["price_coverage"] == 1).all()


# ---------------------------------------------------------------- item 7: is_final per period; unknown opex
def _snapshot_with(snapshot, **tables):
    import copy

    later = copy.copy(snapshot)
    later.tables = {**snapshot.tables, **tables}
    return later


def test_a_month_still_in_progress_is_not_final(snapshot) -> None:
    from data.marts import Marts

    s = snapshot.tables["sales-lines"]
    m = Marts(_snapshot_with(snapshot, **{"sales-lines": s[pd.to_datetime(s["business_date"]) < "2024-03-15"]}))
    month = m.branch_month.set_index("month")["is_final"]
    assert not month.loc["2024-03"].any() and month.loc["2024-02"].all()
    assert m.branch_daily["is_final"].all()  # every day up to the last observed sale


def test_days_after_the_sources_data_until_are_not_final(snapshot) -> None:
    import copy
    from datetime import date

    from contracts.data import DataSource
    from data.marts import Marts

    branches = [str(b) for b in snapshot.tables["branches"]["branch_id"]]
    later = copy.copy(snapshot)
    later.capabilities = snapshot.capabilities.model_copy(
        update={
            "sources": [
                DataSource(
                    source_id="pos",
                    branch_ids=branches,
                    capabilities=list(snapshot.capabilities.available),
                    data_until=date(2024, 2, 10),
                )
            ]
        }
    )
    m = Marts(later)
    d = m.branch_daily
    assert d.loc[d["business_date"] <= "2024-02-10", "is_final"].all()
    assert not d.loc[d["business_date"] > "2024-02-10", "is_final"].any()
    month = m.branch_month.set_index("month")["is_final"]
    assert month.loc["2024-01"].all() and not month.loc["2024-02"].any()


def test_a_month_with_no_expense_rows_has_unknown_opex_not_zero(snapshot) -> None:
    from data.marts import Marts

    e = snapshot.tables["expenses"]
    branch, month = str(e["branch_id"].iloc[0]), str(e["month"].iloc[0])
    gone = (e["branch_id"].astype(str) == branch) & (e["month"].astype(str) == month)
    m = Marts(_snapshot_with(snapshot, expenses=e[~gone])).branch_month.set_index(["branch_id", "month"])
    row = m.loc[(branch, month)]
    assert row[["opex", "labour_cost", "operating_profit", "operating_margin_pct", "labour_pct"]].isna().all()
    others = m.drop(index=(branch, month))
    assert others["opex"].notna().all()
