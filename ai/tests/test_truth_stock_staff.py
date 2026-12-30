"""Inventory, recipe_bom and labour against numbers worked out by hand (docs/plans/AI_FULL_CHECK.md I1 to I5, B1, L1,
H2).
Every tenant here sells the same amount each day it trades, so the true use per day, cover and staff are one
division."""

from __future__ import annotations

import math

import pandas as pd
import pytest

from connect import i18n
from engines.inventory.engine import InventoryEngine
from engines.labour.engine import LabourEngine
from engines.recipe_bom.engine import RecipeBomEngine
from tests.mini_tenant import START, build, count, ctx, day, flat, sales_forecast, source, stock_tables

LAST = day(START, 55)


@pytest.fixture(autouse=True)
def _on(monkeypatch):
    for flag in ("BE_INVENTORY", "BE_RECIPE_BOM", "BE_LABOUR"):
        monkeypatch.setenv(flag, "1")


def _without(*ago: int):
    """10 orders a day, and nothing at all from the POS on the days `ago` days before the last one."""
    gone = {pd.Timestamp(day(LAST, -k)) for k in ago}
    return lambda d: [] if d in gone else flat(10)(d)


def _stock(snap, **outputs):
    out = InventoryEngine().run(ctx(snap, **outputs))
    return {(i["branch_id"], i["item_id"]): i for i in out.result["items"]}, out


# ------------------------------------------------------------------------------------------------ inventory: demand
def test_a_new_branch_uses_what_it_uses_per_day_it_traded() -> None:
    """Both branches use 10 a day; NEW opened 7 days ago. 25 on hand is 2.5 days; reorder point 10 x 2 days = 20."""
    opened = pd.Timestamp(day(LAST, -6))
    snap = build({"OLD": flat(10), "NEW": lambda d: flat(10)(d) if d >= opened else []},
                 extra=stock_tables(lead=2) | {"stock-counts": [count("OLD", 25.0, LAST), count("NEW", 25.0,
                     LAST)]})  # fmt: skip
    items, _ = _stock(snap)
    for b in ("OLD", "NEW"):
        got = items[(b, "milk")]
        assert (got["daily_demand"], got["days_of_cover"], got["safety_stock"], got["reorder_point"]) == (
            10.0,
            2.5,
            0.0,
            20.0,
        )
        assert got["status"] == "ok"


def test_missing_days_do_not_lower_the_demand_or_raise_the_safety_stock() -> None:
    """14 of the last 28 days never arrived. The branch still uses 10 on every day it traded, the same each day."""
    snap = build({"GAP": _without(*range(5, 19))},
                 extra=stock_tables(lead=2) | {"stock-counts": [count("GAP", 25.0, LAST)]})  # fmt: skip
    got = _stock(snap)[0][("GAP", "milk")]
    assert (got["daily_demand"], got["safety_stock"], got["days_of_cover"]) == (10.0, 0.0, 2.5)


def test_a_day_without_this_item_is_a_real_zero() -> None:
    """The branch traded every day and used the item every second day: 10, 0, 10, 0... is 5 a day, deviation 5."""
    rows = lambda d: [(12, "P" if d.dayofyear % 2 else "TEA", 1, 10.0)] * 10  # noqa: E731
    snap = build({"A": rows}, extra=stock_tables(lead=4) | {"stock-counts": [count("A", 60.0, LAST)]})
    got = _stock(snap)[0][("A", "milk")]
    assert got["daily_demand"] == 5.0
    assert got["safety_stock"] == pytest.approx(1.65 * 5 * math.sqrt(4), abs=0.001)
    assert got["reorder_point"] == pytest.approx(5 * 4 + 16.5, abs=0.001)


# --------------------------------------------------------------------------------------- inventory: what is on hand
def test_on_hand_with_deliveries_waste_and_an_open_order() -> None:
    """100 counted 4 days ago, 10 used a day (40), 30 delivered 2 days ago, 5 wasted yesterday: 85. 20 are on order."""
    po = {"branch_id": "A", "supplier_id": "S", "item_id": "milk", "unit": "u", "unit_cost": 1.0, "order_type": None}
    extra = stock_tables(lead=2) | {
        "stock-counts": [count("A", 999.0, day(LAST, -20)), count("A", 100.0, day(LAST, -4))],
        "purchases": [{**po, "po_number": "1", "order_date": day(LAST, -4), "delivery_date": day(LAST, -2),
        "qty": 30.0, "line_total": 30.0},
                      {**po, "po_number": "2", "order_date": LAST, "delivery_date": day(LAST, 2), "qty": 20.0,
                      "line_total": 20.0}],
        "waste": [{"waste_date": day(LAST, -1), "branch_id": "A", "item_id": "milk", "qty": 5.0, "unit": "u",
        "reason": "Expired", "cost": 5.0}],
    }  # fmt: skip
    got = _stock(build({"A": flat(10)}, extra=extra))[0][("A", "milk")]
    assert (got["on_hand"], got["on_order"], got["days_of_cover"], got["status"]) == (85.0, 20.0, 8.5, "ok")


def test_a_pos_gap_after_the_count_is_not_read_as_no_use() -> None:
    """100 counted 10 days ago, 10 used a day, 5 days never arrived. The shelf is empty if the branch traded on them and
    holds 50 if it was closed: both 5 days of cover (fine) and none (a stockout) fit, so nobody can say which."""
    snap = build({"FULL": flat(10), "GAP": _without(2, 3, 4, 5, 6)}, extra=stock_tables(lead=2) | {
        "stock-counts": [count("FULL", 100.0, day(LAST, -10)), count("GAP", 100.0, day(LAST, -10))]})  # fmt: skip
    items, out = _stock(snap)
    assert (items[("FULL", "milk")]["on_hand"], items[("FULL", "milk")]["status"]) == (0.0, "stockout_risk")
    got = items[("GAP", "milk")]
    assert (got["status"], got["on_hand"], got["days_of_cover"], got["suggested_qty"]) == ("no_count", None, None, None)
    assert got["params"]["missing_days"] == 5
    assert not [s for s in out.signals if s.scope.branch_id == "GAP"]
    for lang in ("en", "ar"):
        assert "5" in i18n.render(got["text_key"], got["params"], lang)


def test_a_pos_gap_that_cannot_change_the_answer_keeps_it_and_says_so() -> None:
    """400 counted 10 days ago, 2 days missing: between 30 and 32 days of cover, fine either way."""
    snap = build(
        {"A": _without(3, 4)}, extra=stock_tables(lead=2) | {"stock-counts": [count("A", 400.0, day(LAST, -10))]}
    )
    got = _stock(snap)[0][("A", "milk")]
    assert (got["status"], got["on_hand"]) == ("ok", 320.0)
    assert got["params"]["missing_days"] == 2


def test_the_weekly_day_off_is_not_a_gap() -> None:
    """Closed every Friday: counted 100 ten days ago, 10 used on each day it opens. Fridays used nothing, for
    certain."""
    snap = build({"A": lambda d: [] if d.day_of_week == 4 else flat(10)(d)},
                 extra=stock_tables(lead=1) | {"stock-counts": [count("A", 100.0, day(LAST, -10))]})  # fmt: skip
    open_days = sum(pd.Timestamp(day(LAST, -k)).day_of_week != 4 for k in range(10))
    got = _stock(snap)[0][("A", "milk")]
    assert got["on_hand"] == 100.0 - 10 * open_days
    assert "missing_days" not in got["params"]


def test_a_branch_whose_data_stopped_is_unknown_not_unused() -> None:
    """B's POS sent nothing for 40 days. "No use in the last four weeks" would be a claim nobody can make."""
    until = pd.Timestamp(day(LAST, -40))
    snap = build({"A": flat(10), "B": lambda d: flat(10)(d) if d <= until else []},
                 extra=stock_tables(lead=2) | {"stock-counts": [count("B", 25.0, day(LAST, -40))]})  # fmt: skip
    got = _stock(snap)[0][("B", "milk")]
    assert (got["status"], got["on_hand"], got["daily_demand"]) == ("no_count", None, None)
    # counted on the last day: the 25 are certain, how long they last is not
    fresh = build({"A": flat(10), "B": lambda d: flat(10)(d) if d <= until else []},
                  extra=stock_tables(lead=2) | {"stock-counts": [count("B", 25.0, LAST)]})  # fmt: skip
    got = _stock(fresh)[0][("B", "milk")]
    assert (got["status"], got["on_hand"], got["daily_demand"]) == ("no_count", 25.0, None)
    assert got["text_key"] == "inventory.no_sales"
    for lang in ("en", "ar"):
        assert "milk" in i18n.render(got["text_key"], got["params"], lang)


def test_a_long_gap_is_not_read_as_days_off() -> None:
    """Only 3 of the last 56 days arrived. A weekday without sales in them is not "a day off": all 20 days missing since
    the count are missing."""
    opened = pd.Timestamp(day(LAST, -2))
    snap = build({"A": flat(10), "B": lambda d: flat(10)(d) if d >= opened or d == pd.Timestamp(START) else []},
                 extra=stock_tables(lead=2) | {"stock-counts": [count("B", 100.0, day(LAST, -23))]})  # fmt: skip
    got = _stock(snap)[0][("B", "milk")]
    assert (got["status"], got["params"]["missing_days"]) == ("no_count", 20)


def test_a_late_source_is_a_gap_of_its_late_days() -> None:
    """LATE is complete up to 2 days ago; 1 order of today is in. 35 counted 5 days ago less 3 full days and that one:
    4 left at most, none at least: short either way. 200 counted: fine either way."""
    late = lambda d: flat(10)(d)[: 1 if d == pd.Timestamp(LAST) else 0 if d > pd.Timestamp(day(LAST, -2)) else 10]  # noqa: E731
    sources = [source("OK", LAST), source("LATE", day(LAST, -2))]
    for counted, status, left in ((35.0, "stockout_risk", 4.0), (200.0, "ok", 169.0)):
        stock = stock_tables(lead=2) | {"stock-counts": [count("LATE", counted, day(LAST, -5))]}
        snap = build({"OK": flat(10), "LATE": late}, sources=sources, extra=stock)
        got = _stock(snap)[0][("LATE", "milk")]
        assert (got["status"], got["on_hand"], got["params"]["missing_days"]) == (status, left, 2)


def test_never_counted_and_never_used_are_said_as_they_are() -> None:
    """milk is on order but never counted; soap was counted and is in no recipe."""
    t = stock_tables(lead=2)
    t["items"].append({**t["items"][0], "item_id": "soap", "name": "soap"})
    po = {"po_number": "1", "order_date": LAST, "delivery_date": day(LAST, 1), "branch_id": "A", "supplier_id": "S",
          "item_id": "milk", "qty": 5.0, "unit": "u", "unit_cost": 1.0, "line_total": 5.0,
          "order_type": None}  # fmt: skip
    items, _ = _stock(
        build({"A": flat(10)}, extra=t | {"purchases": [po], "stock-counts": [count("A", 7.0, LAST, "soap")]})
    )
    assert (items[("A", "milk")]["status"], items[("A", "milk")]["on_hand"]) == ("no_count", None)
    assert (items[("A", "soap")]["status"], items[("A", "soap")]["on_hand"]) == ("no_count", 7.0)  # its use is unknown


def test_an_item_no_recipe_uses_has_an_unknown_use() -> None:
    """Soap is used every day, but no recipe says so. "No use in four weeks" would be false; and what is left of a count
    of 20 days ago is not known either. SQ sells only products without a recipe: the same for its milk."""
    t = stock_tables(lead=2)
    t["items"].append({**t["items"][0], "item_id": "soap", "name": "soap"})
    old = day(LAST, -20)
    counts = [count("A", 7.0, old, "soap"), count("A", 500.0, LAST), count("SQ", 30.0, old)]
    snap = build({"A": flat(10), "SQ": flat(10, product="SQ-1")}, extra=t | {"stock-counts": counts})
    items, _ = _stock(snap)
    for key in (("A", "soap"), ("SQ", "milk")):
        got = items[key]
        assert (got["status"], got["text_key"], got["on_hand"], got["daily_demand"]) == (
            "no_count", "inventory.no_recipe", None, None)  # fmt: skip
        for lang in ("en", "ar"):
            assert key[1] in i18n.render(got["text_key"], got["params"], lang)
    # in a recipe, of a product nobody bought: a real "no use"
    t["bom"].append({**t["bom"][0], "product_id": "TEA", "item_id": "leaves"})
    t["items"].append({**t["items"][0], "item_id": "leaves", "name": "leaves"})
    rows = lambda d: flat(10)(d) + ([(9, "TEA", 1, 10.0)] if d < pd.Timestamp(day(START, 5)) else [])  # noqa: E731
    got = _stock(build({"A": rows}, extra=t | {"stock-counts": [count("A", 3.0, old, "leaves")]}))[0][("A", "leaves")]
    assert (got["status"], got["text_key"], got["on_hand"]) == ("no_demand", "inventory.no_demand", 3.0)


def test_an_empty_shelf_is_a_stockout_whatever_the_lead_time() -> None:
    # P2-6 (30 Dec 2026): an empty purchases table says nothing is on order; without one, no quantity is suggested
    snap = build(
        {"A": flat(10)}, extra=stock_tables(lead=0) | {"stock-counts": [count("A", 0.0, LAST)], "purchases": []}
    )
    got = _stock(snap)[0][("A", "milk")]
    assert (got["status"], got["suggested_qty"]) == ("stockout_risk", 70.0)  # 7 days of review x 10


def test_a_very_small_use_is_not_rounded_to_none() -> None:
    """Saffron: 10 orders x 0.00004 kg = 0.0004 a day, 0.0002 on the shelf: half a day, delivery takes 2."""
    # P2-6 (30 Dec 2026): an empty purchases table says nothing is on order; without one, no quantity is suggested
    tables = stock_tables(0.00004, lead=2) | {"stock-counts": [count("A", 0.0002, LAST)], "purchases": []}
    snap = build({"A": flat(10)}, extra=tables)
    fc = sales_forecast({"A": 100.0}, LAST)
    recipe = RecipeBomEngine().run(ctx(snap, forecast=fc))
    got = _stock(snap, forecast=fc, recipe_bom=recipe)[0][("A", "milk")]
    assert (got["status"], got["days_of_cover"], got["demand_basis"]) == ("stockout_risk", 0.5, "forecast")
    assert got["suggested_qty"] == 0.003  # 0.0004 x (2 + 7) - 0.0002: a few grams, not "order 0.0"


# ---------------------------------------------------------------------------------------------------- recipe_bom
def _demand(snap, points):
    out = RecipeBomEngine().run(ctx(snap, forecast=sales_forecast(points, LAST)))
    return {i["branch_id"]: i for i in out.result["items"]}, out


def test_use_per_day_of_a_branch_whose_last_days_are_not_complete() -> None:
    """1 unit per 10 of sales. LATE is complete up to 7 days ago; its later rows are only part of their days."""
    snap = build({"OK": flat(10), "LATE": flat(10)}, sources=[source("OK", LAST), source("LATE", day(LAST, -7))],
                 extra=stock_tables() | {"stock-counts": [count("OK", 25.0, LAST)]})  # fmt: skip
    items, _ = _demand(snap, {"OK": 200.0, "LATE": 200.0})
    for b in ("OK", "LATE"):  # 200 of sales expected a day: 20 units a day, 140 in 7 days; 10 a day until now
        assert (items[b]["per_day"], items[b]["expected_qty"], items[b]["recent_per_day"]) == (20.0, 140.0, 10.0)
        assert items[b]["expected_cost"] == 140.0


def test_products_without_a_recipe_are_said_not_guessed() -> None:
    """P (60 a day) has a recipe, TEA (40 a day) has none: 40% of the sales are not covered."""
    snap = build({"A": lambda d: [(12, "P", 1, 10.0)] * 6 + [(12, "TEA", 1, 10.0)] * 4}, extra=stock_tables())
    items, out = _demand(snap, {"A": 100.0})
    assert out.result["products_without_recipe_pct"] == 40.0
    assert items["A"]["per_day"] == 6.0


def test_waste_risk_is_the_stock_the_shelf_life_cannot_sell() -> None:
    """45 on hand, 10 used a day, 3 days of shelf life: 15 may expire. With 30 on hand, nothing."""
    for on_hand, status, risk in ((45.0, "waste_risk", 15.0), (30.0, "ok", None)):
        snap = build({"A": flat(10)}, extra=stock_tables(shelf=3) | {"stock-counts": [count("A", on_hand, LAST)]})
        items, _ = _demand(snap, {"A": 100.0})
        assert (items["A"]["status"], items["A"]["waste_risk_qty"]) == (status, risk)


def test_no_waste_risk_from_stock_that_may_not_be_there() -> None:
    """100 counted 10 days ago, 6 days missing since: 60 on hand at most, none at worst. 3 days of shelf life sell
    30."""
    snap = build({"A": _without(1, 2, 3, 4, 5, 6)},
                 extra=stock_tables(shelf=3) | {"stock-counts": [count("A", 100.0, day(LAST, -10))]})  # fmt: skip
    items, _ = _demand(snap, {"A": 100.0})
    assert (items["A"]["status"], items["A"]["waste_risk_qty"]) == ("ok", None)


def test_more_refunds_than_sales_is_not_a_negative_order() -> None:
    """TEA was sold before the window and only refunded in it: no use can be read from that, and never a minus."""
    sold, refunded = pd.Timestamp(day(START, 10)), pd.Timestamp(day(LAST, -5))

    def rows(d):
        tea = [(13, "TEA", 1, 10.0)] if d < sold else [(13, "TEA", -1, 10.0)] if d >= refunded else []
        return flat(10)(d) + tea

    items, _ = _demand(build({"A": rows}, extra=stock_tables(product="TEA")), {"A": 100.0})
    assert all(i["expected_qty"] >= 0 and i["per_day"] >= 0 for i in items.values())


# -------------------------------------------------------------------------------------------------------- labour
def _shifts(branch, staff, hours=(9, 12), days=56):
    return [{"business_date": day(START, k), "branch_id": branch, "hour": h, "staff_on_shift": staff,
             "labour_hours": float(staff), "orders_in_hour": None} for k in range(days) for h in hours]  # fmt: skip


def test_the_hourly_shape_ignores_half_received_days() -> None:
    """20 orders at 9 and 80 at 12. LATE's last 7 days hold only the 9 o'clock rows. 100 orders are expected a day."""
    full = lambda d: [(9, "P", 1, 10.0)] * 2 + [(12, "P", 1, 10.0)] * 8  # noqa: E731
    late = lambda d: full(d)[:2] if d > pd.Timestamp(day(LAST, -7)) else full(d)  # noqa: E731
    snap = build({"OK": full, "LATE": late}, sources=[source("OK", LAST), source("LATE", day(LAST, -7))],
                 extra={"labour-hours": _shifts("OK", 2) + _shifts("LATE", 2)})  # fmt: skip
    out = LabourEngine().run(ctx(snap, forecast=sales_forecast({"OK": 1000.0, "LATE": 1000.0}, LAST)))
    for b in out.result["branches"]:
        # 2 staff take 1 order each at 9 and 4 each at 12: the good hours do 4 an hour, so 20/4 = 5 and 80/4 = 20
        assert b["orders_per_staff_hour"] == 4.0
        for d in b["days"]:
            assert [(h["hour"], h["expected_orders"], h["staff_needed"]) for h in d["hours"]] == [
                (9, 20.0, 5),
                (12, 80.0, 20),
            ]
            assert (d["peak_hour"], d["understaffed_hours"], d["overstaffed_hours"]) == (12, 2, 0)


def test_exactly_enough_staff_is_enough() -> None:
    """The branch's rate is (its own orders / staff), so n times those orders need n times the staff, not one more."""
    for orders, staff in ((7, 5), (13, 3), (3, 11)):  # 7 x 3 / (7 / 5) is 15.000000000000002 in binary
        snap = build({"A": flat(orders, hour=12)}, extra={"labour-hours": _shifts("A", staff, hours=(12,))})
        for times in (1, 3, 5):
            fc = sales_forecast({"A": orders * 10.0 * times}, LAST)
            days = LabourEngine().run(ctx(snap, forecast=fc)).result["branches"][0]["days"]
            assert {h["staff_needed"] for d in days for h in d["hours"]} == {staff * times}, (orders, staff, times)


def test_labour_without_enough_shift_days_or_a_forecast_says_so() -> None:
    snap = build({"A": flat(10), "B": flat(10)}, extra={"labour-hours": _shifts("A", 2, days=13) + _shifts("B", 2)})
    status = {b["branch_id"]: b["status"] for b in LabourEngine().run(ctx(snap)).result["branches"]}
    assert status == {"A": "no_labour_data", "B": "no_forecast"}
