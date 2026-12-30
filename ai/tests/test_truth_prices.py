"""Supplier prices, reconciliation and price elasticity against numbers worked out by hand (docs/plans/AI_FULL_CHECK.md
S1, S2)."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from engines.price_elasticity.engine import PriceElasticityEngine
from engines.reconciliation.engine import ReconciliationEngine
from engines.supplier_prices.engine import SupplierPricesEngine
from tests.mini_tenant import START, build, ctx, day, flat, scope

LAST = day(START, 55)
STALE = day(LAST, -120)


def _compare(
    prices: dict[str, tuple[float, str]], bought: dict[str, float], listed=("S1", "S2", "S3")
) -> tuple[dict, dict]:
    """One item, one price in force per supplier and the quantity delivered by each: (the item's row, the result)."""
    extra = {
        "items": [{"item_id": "milk", "name": "milk", "category": "c", "unit": "l", "base_unit_cost": 1.0,
        "supplier_id": "S1",
                   "shelf_life_days": None}],
        "suppliers": [{"supplier_id": s, "name": s, "lead_time_days": 1} for s in listed],
        "item-prices": [{"item_id": "milk", "supplier_id": s, "effective_from": on, "unit_cost": c} for s, (c,
        on) in prices.items()],
    }  # fmt: skip
    if bought:
        extra["purchases"] = [
            {"po_number": s, "order_date": day(LAST, -2), "delivery_date": day(LAST, -1), "branch_id": "A",
            "supplier_id": s,
             "item_id": "milk", "qty": q, "unit": "l", "unit_cost": 1.0, "line_total": q, "order_type": "Regular"}
            for s, q in bought.items()]  # fmt: skip
    out = SupplierPricesEngine().run(ctx(build({"A": flat(10)}, extra=extra)))
    assert out.result is not None, out
    return out.result["items"][0], out.result


NOW = START


@pytest.mark.parametrize(("bought", "saving"), [
    ({"S1": 100.0}, 200.0),  # 100 at 10 instead of 8
    ({"S2": 100.0}, 0.0),  # everything was bought at the cheapest price: there is really nothing to save
    ({"S1": 50.0, "S2": 50.0}, 100.0),
    ({"S3": 100.0}, None),  # S3's price is four months old: it may be dearer or cheaper today, nobody knows
    ({"S9": 100.0}, None),  # S9 sent no price at all
    ({"S2": 50.0, "S3": 50.0}, None),  # nothing to save on half of it, unknown on the other half
    ({"S1": 50.0, "S3": 50.0}, 100.0),  # at least this much
    ({}, None),
], ids=str)  # fmt: skip
def test_a_saving_is_zero_only_when_every_purchase_was_compared(bought, saving) -> None:
    prices = {"S1": (10.0, NOW), "S2": (8.0, NOW), "S3": (7.0, STALE)}
    item, result = _compare(prices, bought)
    assert (item["cheapest_supplier_id"], item["spread"]) == ("S2", 2.0)  # the old 7.0 is shown, never the cheapest
    assert item["estimated_saving"] == saving
    assert result["summary"]["estimated_saving"] == saving
    assert result["summary"]["items_without_purchase_data"] == (saving is None)


@pytest.mark.parametrize("bad", [0.0, -1.0])
def test_a_price_of_nothing_is_not_the_cheapest_price(bad) -> None:
    """S3 sent 0: that is a price nobody filled in. The cheapest is 8, and 100 bought at 10 could have saved 200."""
    item, result = _compare({"S1": (10.0, NOW), "S2": (8.0, NOW), "S3": (bad, NOW)}, {"S1": 100.0})
    assert (item["cheapest_supplier_id"], item["spread"], item["estimated_saving"]) == ("S2", 2.0, 200.0)
    assert {o["supplier_id"] for o in item["options"]} == {"S1", "S2"}
    assert any("price" in w and "1" in w for w in result["run"]["warnings"])


def test_price_changes_gaps_and_later_prices() -> None:
    """S1 went from 8 to 10 (+25%), 10 against 8 is +25% too; a price from tomorrow on is not today's price."""
    extra = {
        "items": [{"item_id": "milk", "name": "milk", "category": "c", "unit": "l", "base_unit_cost": 1.0,
        "supplier_id": "S1",
                   "shelf_life_days": None}],
        "suppliers": [{"supplier_id": s, "name": s, "lead_time_days": 1} for s in ("S1", "S2")],
        "item-prices": [{"item_id": "milk", "supplier_id": s, "effective_from": on, "unit_cost": c}
                        for s, on, c in (("S1", START, 8.0), ("S1", day(LAST, -5), 10.0), ("S2", START, 8.0), ("S2",
                            day(LAST, 1), 1.0))],
    }  # fmt: skip
    out = SupplierPricesEngine().run(ctx(build({"A": flat(10)}, extra=extra)))
    assert out.result is not None
    got = {o["supplier_id"]: (o["unit_cost"], o["previous_unit_cost"], o["change_pct"], o["gap"], o["gap_pct"])
           for o in out.result["items"][0]["options"]}  # fmt: skip
    assert got == {"S1": (10.0, 8.0, 25.0, 2.0, 25.0), "S2": (8.0, None, None, 0.0, 0.0)}


# -------------------------------------------------------------------------------------------------- reconciliation
def _reconcile(erp: dict[int, float | None], rows=flat(30), days=56) -> tuple[dict, dict[str, dict]]:
    """POS: 300 a day unless said. ERP: 300 a day too, except the days (counted back from the last) in `erp`; None = no
    row. Returns the branch's scope and its days."""
    sent = {k: 300.0 for k in range(31)} | erp
    table = [
        {"branch_id": "A", "business_date": day(LAST, -k), "net_sales": v} for k, v in sent.items() if v is not None
    ]
    snap = build({"A": rows}, days=days, extra={"erp-daily-sales": table}, available=["sales", "orders", "erp_sales"])
    out = ReconciliationEngine().run(ctx(snap))
    assert out.result is not None, out
    return scope(out, "A"), {d["business_date"]: d for d in out.result["days"]}


def test_each_kind_of_difference_once() -> None:
    """Day 5: 288 against 300 (-4%). Day 9: 301 (+0.33%, inside the 0.5%). Day 12: no ERP row. Days 0 and 1: too new."""
    gone = pd.Timestamp(day(LAST, -20))
    rows = lambda d: [] if d == gone else flat(30)(d)  # noqa: E731
    s, days = _reconcile({5: 288.0, 9: 301.0, 12: None, 0: None, 1: 100.0}, rows)
    got = {k: (days[day(LAST, -k)]["status"], days[day(LAST, -k)]["difference"]) for k in (0, 1, 5, 9, 12, 20)}
    assert got == {0: ("pending", None), 1: ("pending", -200.0), 5: ("discrepancy", -12.0), 9: ("matched", 1.0),
                   12: ("pos_only", None), 20: ("erp_only", None)}  # fmt: skip
    assert days[day(LAST, -5)]["difference_pct"] == -4.0
    assert [h["kind"] for h in days[day(LAST, -12)]["hypotheses"]] == ["missing_erp_day"]
    assert [h["kind"] for h in days[day(LAST, -20)]["hypotheses"]] == ["missing_pos_day"]
    assert s["open_discrepancies"] == 3  # days 5, 12 and 20


def test_a_vat_rule_and_a_late_cutoff_are_told_apart() -> None:
    """The ERP books 15% more every day: a rule. Or 40 of one day's sales land on the next: a cutoff."""
    _, days = _reconcile({k: 345.0 for k in range(31)})
    assert {h["kind"] for d in days.values() for h in d["hypotheses"]} == {"systematic_ratio"}
    _, days = _reconcile({7: 260.0, 6: 340.0})
    assert [[h["kind"] for h in days[day(LAST, -k)]["hypotheses"]] for k in (7, 6)] == [["day_shift"], ["day_shift"]]


# ------------------------------------------------------------------------------------------------------ elasticity
def _demand(elasticity: float, prices, noise: float = 0.05, seed: int = 1):
    """100 units a day at 10; the price of each day from `prices`; units follow price ** elasticity, with small
    noise."""
    rng = np.random.default_rng(seed)
    qty = {}

    def rows(d):
        k = (d - pd.Timestamp(START)).days
        p = prices(k)
        q = qty.setdefault(k, round(100 * (p / 10) ** elasticity * float(np.exp(rng.normal(0, noise)))))
        return [(12, "P", q, p)]

    return rows


@pytest.mark.parametrize("true", [-0.6, -1.5, -2.5])
def test_the_elasticity_behind_the_sales_is_recovered(true) -> None:
    """Price 10 for 60 days, then 12 for 60 days. The published range must hold the elasticity the sales were made
    with."""
    out = PriceElasticityEngine().run(ctx(build({"A": _demand(true, lambda k: 10.0 if k < 60 else 12.0)}, days=120)))
    assert out.result is not None
    (i,) = out.result["items"]
    assert i["status"] == "estimated" and i["ci_low"] <= true <= i["ci_high"]
    assert abs(i["elasticity"] - true) < 0.15
    assert i["suggestion"] is None and out.result["expected_impact"]["status"] == "off"  # no money figure leaves


def test_no_price_change_no_elasticity() -> None:
    out = PriceElasticityEngine().run(ctx(build({"A": _demand(-1.5, lambda k: 10.0)}, days=120)))
    assert out.result is not None
    assert [(i["status"], i["reason"], i["elasticity"]) for i in out.result["items"]] == [
        ("not_enough_data", "no_price_change", None)
    ]


def test_demand_that_ignores_the_price_is_not_given_a_number() -> None:
    """Forty products whose sales do not depend on the price at all: at most the 5% that luck allows, here none."""
    rng = np.random.default_rng(7)

    def rows(d):
        return [(12, f"P{i}", int(rng.poisson(60)),
            10.0 if ((d - pd.Timestamp(START)).days // 10 + i) % 2 else 12.0)  # noqa: E731
                          for i in range(40)]  # fmt: skip

    out = PriceElasticityEngine().run(ctx(build({"A": rows}, days=120)))
    assert out.result is not None
    assert sum(i["status"] == "estimated" for i in out.result["items"]) <= 2
