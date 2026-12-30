"""Patterns, peak hours and menu engineering against numbers worked out by hand (docs/plans/AI_FULL_CHECK.md P1 to P4,
H1, H2). The network rows are the point: branches rarely have data for the same days, and a day a branch did not send
is unknown, never zero."""

from __future__ import annotations

import pandas as pd
import pytest

from engines.menu_engineering.engine import MenuEngineeringEngine
from engines.patterns.engine import PatternsEngine
from engines.peak_hours.engine import PeakHoursEngine
from tests.mini_tenant import START, build, ctx, day, flat, scope, source

LAST = day(START, 55)
MONDAYS = [
    pd.Timestamp(day(LAST, -k)) for k in range(56) if pd.Timestamp(day(LAST, -k)).day_of_week == 0
]  # newest first


@pytest.fixture(autouse=True)
def _on(monkeypatch):
    monkeypatch.setenv("BE_PATTERNS", "1")


def _patterns(snap, branch=None):
    return scope(PatternsEngine().run(ctx(snap)), branch)


def _peak(snap, branch=None):
    return scope(PeakHoursEngine().run(ctx(snap)), branch)


def _but(days, n=10, **kw):
    return lambda d: [] if d in days else flat(n, **kw)(d)


# -------------------------------------------------------------------------------------------- one branch, by hand
def test_weekdays_day_parts_and_best_sellers_of_one_branch() -> None:
    """Weekday k sells (k+1) coffees at 8 and 2 teas at 19, each 10: Monday 30 ... Sunday 90, average 60."""
    rows = lambda d: [(8, "COFFEE", 1, 10.0)] * (d.day_of_week + 1) + [(19, "TEA", 1, 10.0)] * 2  # noqa: E731
    s = _patterns(build({"A": rows}), "A")
    assert [(w["dow"], w["days"], w["net_sales_per_day"], w["orders_per_day"]) for w in s["weekdays"]] == [
        (k, 8, 30.0 + 10 * k, 3.0 + k) for k in range(7)]  # fmt: skip
    assert [w["index_pct"] for w in s["weekdays"]] == [50.0, 66.7, 83.3, 100.0, 116.7, 133.3, 150.0]
    assert (s["strongest_dow"], s["weakest_dow"], s["trading_days"]) == (6, 0, 56)
    # a week: 280 of coffee in the morning, 140 of tea in the evening
    assert {p["part"]: p["share_pct"] for p in s["day_parts"] if p["share_pct"]} == {"morning": 66.7, "evening": 33.3}
    assert [(p["key"], p["share_pct"]) for p in s["top_products"]] == [("COFFEE", 66.7), ("TEA", 33.3)]
    assert s["top_products_share_pct"] == 100.0


def test_days_that_are_not_complete_yet_are_not_a_pattern() -> None:
    """The source is complete up to a week ago; since then only one order in ten arrived."""
    rows = lambda d: flat(10)(d) if d <= pd.Timestamp(day(LAST, -7)) else flat(1)(d)  # noqa: E731
    snap = build({"A": rows}, sources=[source("A", day(LAST, -7))])
    s = _patterns(snap, "A")
    assert s["trading_days"] == 49 and {w["net_sales_per_day"] for w in s["weekdays"]} == {100.0}
    p = _peak(snap, "A")
    assert (p["hours"][0]["orders_per_day"], p["avg_orders_per_hour_vs_previous_pct"]) == (10.0, 0.0)


@pytest.mark.parametrize("start", ["2024-01-01", "2026-01-01"])  # Ramadan in March/April 2024, in February/March 2026
def test_ramadan_of_any_year_against_the_same_weekdays(start) -> None:
    """The branch sells 100 on a normal day and 70 on a Ramadan day, whatever the year."""
    from engines.forecast.calendar_features import day_flags
    from engines.forecast.closures import BranchMeta

    end = day(start, 119)
    flags = day_flags(BranchMeta(country="SA"), pd.Timestamp(start), pd.Timestamp(end))
    fasting = {pd.Timestamp(d) for d, (names, _) in flags.items() if "ramadan" in names}
    assert len(fasting) in (29, 30)
    s = _patterns(build({"A": lambda d: flat(7 if d in fasting else 10)(d)}, start, 120), "A")
    ramadan = next(o for o in s["occasions"] if o["occasion"] == "ramadan")
    assert (ramadan["vs_normal_pct"], ramadan["days"]) == (-30.0, len(fasting))


# --------------------------------------------------------------------------------------------- the network's average
def test_a_missing_day_of_one_branch_is_not_a_weak_day_of_the_network() -> None:
    """Two branches sell 100 every day. B's POS sent nothing on 4 of the last 8 Mondays: Monday is still a 200 day."""
    s = _patterns(build({"A": flat(10), "B": _but(MONDAYS[:4])}))
    assert {(w["net_sales_per_day"], w["orders_per_day"], w["index_pct"]) for w in s["weekdays"]} == {
        (200.0, 20.0, 100.0)
    }


def test_a_branch_that_opened_during_the_window_does_not_bend_the_week() -> None:
    """B opened on a Thursday 32 days ago: the days before are not zeros."""
    opened = pd.Timestamp(day(LAST, -31))
    assert opened.day_of_week != 0
    s = _patterns(build({"A": flat(10), "B": lambda d: flat(10)(d) if d >= opened else []}))
    assert {(w["net_sales_per_day"], w["index_pct"]) for w in s["weekdays"]} == {(200.0, 100.0)}


def test_the_weekly_day_off_of_one_branch_is_a_real_pattern() -> None:
    """B is closed on Fridays: the network sells 100 on Fridays and 200 on the other days, average 1300 / 7."""
    s = _patterns(build({"A": flat(10), "B": lambda d: [] if d.day_of_week == 4 else flat(10)(d)}))
    assert {w["dow"]: (w["net_sales_per_day"], w["index_pct"]) for w in s["weekdays"]} == {
        k: (100.0, 53.8) if k == 4 else (200.0, 107.7) for k in range(7)}  # fmt: skip
    assert s["weakest_dow"] == 4


def test_a_weekend_most_branches_close_on_is_a_weak_day_not_an_absent_one() -> None:
    """B and C sit in office districts and close on Fridays and Saturdays: 300 on five days, 100 on two, average 1700/7.
    Leaving out the days most branches do not trade would hide the weakest days of the week."""
    office = lambda d: [] if d.day_of_week in (4, 5) else flat(10)(d)  # noqa: E731
    snap = build({"A": flat(10), "B": office, "C": office})
    s = _patterns(snap)
    assert {w["dow"]: (w["net_sales_per_day"], w["index_pct"]) for w in s["weekdays"]} == {
        k: (100.0, 41.2) if k in (4, 5) else (300.0, 123.5) for k in range(7)}  # fmt: skip
    assert {c["dow"]: c["orders_per_day"] for c in _peak(snap)["heatmap"]} == {
        k: 10.0 if k in (4, 5) else 30.0 for k in range(7)}  # fmt: skip


def test_the_product_and_channel_mix_does_not_shift_with_missing_days() -> None:
    """A sells 100 of coffee a day at 8, walk-in; B 100 of tea at 19, by delivery. B sent only every second day."""
    snap = build({"A": flat(10, 8, "COFFEE"), "B": lambda d: flat(10, 19, "TEA")(d) if d.dayofyear % 2 else []},
                 channel=lambda b, d, n: "Walk-in" if b == "A" else "Delivery")  # fmt: skip
    s = _patterns(snap)
    assert {p["key"]: p["share_pct"] for p in s["top_products"]} == {"COFFEE": 50.0, "TEA": 50.0}
    assert {c["key"]: c["share_pct"] for c in s["channels"]} == {"Walk-in": 50.0, "Delivery": 50.0}
    assert {p["part"]: p["share_pct"] for p in s["day_parts"] if p["share_pct"]} == {"morning": 50.0, "evening": 50.0}


def test_a_branch_with_a_few_days_is_left_out_of_the_networks_week_and_named() -> None:
    """B opened 5 days ago: five days are no weekly pattern, and they must not lift those five weekdays."""
    snap = build({"A": flat(10), "B": lambda d: flat(10)(d) if d >= pd.Timestamp(day(LAST, -4)) else []})
    for engine in (PatternsEngine(), PeakHoursEngine()):
        out = engine.run(ctx(snap))
        assert any("B" in w and "network" in w for w in out.result["run"]["warnings"]), engine.name
    assert {w["index_pct"] for w in _patterns(snap)["weekdays"]} == {100.0}
    assert _peak(snap)["busiest_dow_vs_avg_pct"] == 0.0


def test_peak_hours_of_the_network_with_missing_days() -> None:
    """10 orders a day at 12 in both branches. B misses 2 of the last 4 Mondays, and 10 days of the 4 weeks before."""
    gone = {*MONDAYS[:2], *(pd.Timestamp(day(LAST, -k)) for k in range(30, 40))}
    s = _peak(build({"A": flat(10), "B": _but(gone)}))
    assert (s["busiest_hour"], s["busiest_dow_vs_avg_pct"]) == (12, 0.0)
    assert {c["orders_per_day"] for c in s["heatmap"]} == {20.0}
    assert (s["hours"][0]["orders_per_day"], s["hours"][0]["previous_orders_per_day"]) == (20.0, 20.0)
    assert (s["avg_orders_per_hour"], s["avg_orders_per_hour_vs_previous_pct"]) == (20.0, 0.0)


def test_a_comparison_needs_the_branch_in_both_periods() -> None:
    """B's POS was cut for 20 of the 28 days before: nobody knows what it did, so the network says nothing about change.
    NEW opened 25 days ago: before that it had no orders, for certain, and the network did grow."""
    cut = {pd.Timestamp(day(LAST, -k)) for k in range(30, 50)}
    out = PeakHoursEngine().run(ctx(build({"A": flat(10), "B": _but(cut)})))
    s = scope(out)
    assert (s["hours"][0]["orders_per_day"], s["avg_orders_per_hour_vs_previous_pct"]) == (20.0, None)
    assert s["hours"][0]["previous_orders_per_day"] is None and s["previous_period"] is None
    assert any("B" in w and "comparison" in w for w in out.result["run"]["warnings"])
    opened = pd.Timestamp(day(LAST, -24))
    s = _peak(build({"A": flat(10), "NEW": lambda d: flat(10)(d) if d >= opened else []}))
    assert (s["hours"][0]["orders_per_day"], s["hours"][0]["previous_orders_per_day"]) == (20.0, 10.0)
    assert s["avg_orders_per_hour_vs_previous_pct"] == 100.0


def test_a_branch_that_went_silent_is_not_a_fall_of_the_network() -> None:
    """B sent nothing for the last 20 days: left out of both periods, and named."""
    until = pd.Timestamp(day(LAST, -20))
    out = PeakHoursEngine().run(ctx(build({"A": flat(10), "B": lambda d: flat(10)(d) if d <= until else []})))
    s = scope(out)
    assert (s["hours"][0]["orders_per_day"], s["avg_orders_per_hour_vs_previous_pct"]) == (10.0, 0.0)
    assert any("B" in w and "network" in w for w in out.result["run"]["warnings"])


# ------------------------------------------------------------------------------------------------------ occasions
def test_the_networks_occasion_compares_each_branch_with_itself() -> None:
    """No Eid effect at all in either branch; B opened on 1 June 2025, a few days before Eid al-Adha."""
    opened = pd.Timestamp("2025-06-01")
    snap = build({"A": flat(10), "B": lambda d: flat(10)(d) if d >= opened else []}, "2025-04-13", 77)
    network = {o["occasion"]: o["vs_normal_pct"] for o in _patterns(snap)["occasions"]}
    assert network["eid_al_adha"] == 0.0


def test_the_networks_occasion_uses_each_branchs_own_calendar() -> None:
    """Ramadan 2024: the Riyadh branch sells half as much again, the New York branch has no Ramadan pattern. The first
    branch in the list decides nothing: the reading is the same whichever comes first."""
    from engines.forecast.calendar_features import day_flags
    from engines.forecast.closures import BranchMeta

    flags = day_flags(BranchMeta(country="SA"), pd.Timestamp("2024-01-01"), pd.Timestamp("2024-04-29"))
    fasting = {pd.Timestamp(d) for d, (names, _) in flags.items() if "ramadan" in names}
    rows = {"RUH": lambda d: flat(15 if d in fasting else 10)(d), "NYC": flat(10)}
    for order in (("NYC", "RUH"), ("RUH", "NYC")):
        snap = build({b: rows[b] for b in order}, "2024-01-01", 120, countries={"RUH": "SA", "NYC": "US"})
        got = {o["occasion"]: o["vs_normal_pct"] for o in _patterns(snap)["occasions"]}
        assert got["ramadan"] == 50.0, order


# ------------------------------------------------------------------------------------- two POS systems, and refunds
def test_a_product_sold_through_two_pos_systems_is_one_best_seller() -> None:
    """The latte is a:1 at one branch and b:1 at the other: 8 of 20 units, ahead of tea (5) and cake (4)."""
    products = [{"product_id": p, "name": n, "category": "c", "list_price": 10.0, "unit_cost": 4.0,
        "master_product_id": m}
                for p, n, m in (("a:1", "Latte", "latte"), ("b:1", "Latte", "latte"), ("a:2", "Tea", None),
                                ("b:2", "Cake", None), ("a:3", "Juice", None))]  # fmt: skip
    snap = build({"A": lambda d: [(10, "a:1", 4, 10.0), (11, "a:2", 5, 10.0), (12, "a:3", 3, 10.0)],
                  "B": lambda d: [(10, "b:1", 4, 10.0), (11, "b:2", 4, 10.0)]}, products=products)  # fmt: skip
    best = [(p["key"], p["share_pct"]) for p in _patterns(snap)["top_products"]]
    assert best == [("latte", 40.0), ("a:2", 25.0), ("b:2", 20.0)]
    menu = scope(MenuEngineeringEngine().run(ctx(snap)))["items"]
    assert [(i["product_id"], i["popularity_share"]) for i in menu][:3] == best  # the two screens agree, id included
    assert [p["key"] for p in _patterns(snap, "A")["top_products"]] == ["a:2", "a:1", "a:3"]  # a branch: its own ids


def test_a_refund_never_makes_a_share_negative_or_over_100() -> None:
    """Every sale is walk-in; one refund of 200 has no known order. Nothing was sold through "unknown"."""
    snap = build({"A": lambda d: flat(10)(d) + ([(23, "P", -20, 10.0)] if d == pd.Timestamp(LAST) else [])})
    orders = snap.tables["orders"]
    snap.tables["orders"] = orders[orders["total"] > 0]
    s = _patterns(snap, "A")
    assert {c["key"]: c["share_pct"] for c in s["channels"]} == {"Walk-in": 100.0}
    assert {p["part"]: p["share_pct"] for p in s["day_parts"]} == {
        "morning": 0.0, "midday": 100.0, "afternoon": 0.0, "evening": 0.0, "late": 0.0}  # fmt: skip


def test_sales_of_an_unknown_channel_stay_visible() -> None:
    snap = build({"A": flat(10)})
    orders = snap.tables["orders"]
    snap.tables["orders"] = orders[orders.index % 4 != 0]  # a quarter of the orders were not sent
    assert {c["key"]: c["share_pct"] for c in _patterns(snap, "A")["channels"]} == {"Walk-in": 75.0, "unknown": 25.0}


# ------------------------------------------------------------------------------------------------------ peak hours
def test_one_stray_order_does_not_change_the_average_hour() -> None:
    """20 orders at 12 and 20 at 13 every day. One order at 3 am, once in the last four weeks, is not a trading hour."""
    stray = lambda d: [(3, "P", 1, 10.0)] if d == pd.Timestamp(LAST) else []  # noqa: E731
    s = _peak(build({"A": lambda d: flat(20, 12)(d) + flat(20, 13)(d) + stray(d)}), "A")
    assert s["avg_orders_per_hour"] == pytest.approx(20.0, abs=0.1)
    assert abs(s["avg_orders_per_hour_vs_previous_pct"]) <= 0.1
    assert [b["hour"] for b in s["hours"]] == [3, 12, 13]  # the order itself is still shown


def test_a_quiet_hour_that_trades_every_day_still_counts() -> None:
    """30 orders at 12 and 1 at 9, every day: 31 orders over two trading hours."""
    assert _peak(build({"A": lambda d: flat(30, 12)(d) + flat(1, 9)(d)}), "A")["avg_orders_per_hour"] == 15.5


def test_peak_staffing_does_not_ask_for_one_too_many() -> None:
    """Seven staff on shift and the branch's usual rate: exactly seven are needed, not eight."""
    for orders, staff in ((17, 7), (13, 6), (7, 5)):
        shifts = [{"business_date": day(START, k), "branch_id": "A", "hour": 12, "staff_on_shift": staff,
                   "labour_hours": float(staff), "orders_in_hour": None} for k in range(56)]  # fmt: skip
        s = _peak(build({"A": flat(orders)}, extra={"labour-hours": shifts}), "A")["staffing"]
        assert (s["staff_needed"], s["add_staff"], s["text_key"]) == (staff, 0, "peak.staffing.ok")


# ------------------------------------------------------------------------------------------------ menu engineering
def _menu(rows, products, **kw):
    prods = [
        {"product_id": p, "name": p, "category": "c", "list_price": 10.0, "unit_cost": c} for p, c in products.items()
    ]
    return scope(MenuEngineeringEngine().run(ctx(build({"A": rows}, products=prods, **kw))), "A")


def test_the_four_menu_classes_by_hand() -> None:
    """A day: 10 A, 10 B, 1 C, 1 D, all at 10. Unit margins 8, 3, 8, 3; the average is (80+30+8+3) / 22 = 5.5; an item
    is popular from 0.7 / 4 = 17.5% of the units."""
    rows = lambda d: [(12, "A", 10, 10.0), (12, "B", 10, 10.0), (12, "C", 1, 10.0), (12, "D", 1, 10.0)]  # noqa: E731
    s = _menu(rows, {"A": 2.0, "B": 7.0, "C": 2.0, "D": 7.0})
    assert {i["product_id"]: i["menu_class"] for i in s["items"]} == {
        "A": "star",
        "B": "plowhorse",
        "C": "puzzle",
        "D": "dog",
    }
    a = s["items"][0]
    assert (a["units"], a["net_sales"], a["unit_margin"], a["margin_pct"], a["popularity_share"]) == (
        280.0,
        2800.0,
        8.0,
        80.0,
        45.45,
    )
    assert (s["average_unit_margin"], s["popularity_threshold_pct"], s["plate_cost_pct"]) == (5.5, 17.5, 45.0)
    assert (s["active_items"], s["underperforming"], s["cost_coverage_pct"]) == (4, 1, 100.0)


def test_menu_units_are_net_of_refunds_and_unknown_cost_is_not_zero() -> None:
    """B: 3 sold and 1 returned a day. X has no cost: no margin and no class, and the known 90% still get theirs."""
    rows = lambda d: [(12, "A", 7, 10.0), (12, "B", 3, 10.0), (13, "B", -1, 10.0), (12, "X", 1, 10.0)]  # noqa: E731
    s = _menu(rows, {"A": 4.0, "B": 4.0, "X": None})
    items = {i["product_id"]: i for i in s["items"]}
    assert (items["B"]["units"], items["B"]["net_sales"]) == (56.0, 560.0)
    assert (items["X"]["unit_cost"], items["X"]["margin_pct"], items["X"]["menu_class"],
        items["X"]["class_reason"]) == (
        None, None, None, "cost_unknown")  # fmt: skip
    assert s["cost_coverage_pct"] == 90.0 and items["A"]["menu_class"] is not None


def test_no_menu_class_on_too_little_known_cost_or_too_few_days() -> None:
    def rows(d):
        return [(12, "A", 7, 10.0), (12, "X", 3, 10.0)] + (
            [(12, "N", 5, 10.0)] if d >= pd.Timestamp(day(LAST, -12)) else []
        )  # noqa: E731

    s = _menu(rows, {"A": 4.0, "X": None, "N": 4.0})  # X is 24% of the sales: under 80% known, nothing is classed
    assert s["classes_withheld"] and {i["menu_class"] for i in s["items"]} == {None}
    s = _menu(rows, {"A": 4.0, "X": 4.0, "N": 4.0})
    got = {i["product_id"]: (i["menu_class"] is None, i["class_reason"]) for i in s["items"]}
    assert got["N"] == (True, "new_item") and got["A"] == (False, None)  # N sold on 13 days only
