"""Alerts and root causes against numbers worked out by hand (docs/plans/AI_FULL_CHECK.md A1 to A3, N1, C1). The rule
behind most of them: "nothing found" is only true where someone looked."""

from __future__ import annotations

from statistics import median

import pandas as pd
import pytest

from engines.alerts.engine import AlertsEngine
from engines.anomaly.engine import AnomalyEngine
from engines.base import EngineOutput
from engines.product_performance.engine import ProductPerformanceEngine
from engines.root_cause.engine import RootCauseEngine
from tests.mini_tenant import START, build, ctx, day, flat, source, stock_tables

STEPS = (0, 2, 1, -1, 3, -2, 1, 0, -3, 2, -1)  # 11 of them: every weekday sees every step


def steady(start: str = START, special: dict[str, int] | None = None, base: int = 20):
    """About `base` orders of 10 a day; `special`: the orders of the days that are not usual."""
    odd = {pd.Timestamp(k): v for k, v in (special or {}).items()}
    return lambda d: flat(odd.get(d, base + STEPS[(d - pd.Timestamp(start)).days % 11]))(d)


def run(snap, **outputs: EngineOutput) -> EngineOutput:
    o = {"anomaly": AnomalyEngine().run(ctx(snap)), "product_performance": ProductPerformanceEngine().run(ctx(snap))}
    return AlertsEngine().run(ctx(snap, **{**o, **outputs}))


def items(out: EngineOutput, kind: str, branch: str = "A") -> list[dict]:
    assert out.result is not None
    return [a for a in out.result["items"] if a["type"] == kind and a["branch_id"] == branch]


def checked(out: EngineOutput, branch: str = "A") -> dict[str, str | None]:
    """type -> None when it was checked for the branch, else why not."""
    assert out.result is not None
    c = next(c for c in out.result["branch_coverage"] if c["branch_id"] == branch)
    return dict.fromkeys(c["types_evaluated"]) | {m["type"]: m["reason"] for m in c["types_not_evaluated"]}


# ------------------------------------------------------------------------------------------- the numbers of an alert
@pytest.mark.parametrize(("orders", "kind"), [(8, "sales_drop"), (40, "sales_spike")])
def test_an_unusual_day_against_the_same_weekday(orders, kind) -> None:
    days, last = 90, day(START, 89)
    out = run(build({"A": steady(special={last: orders}), "B": steady()}, days=days, countries={"A": "US", "B": "US"}))
    usual = median(10 * (20 + STEPS[(89 - 7 * k) % 11]) for k in range(1, 9))  # the same weekday, the 8 weeks before
    (a,) = items(out, kind)
    assert (a["observed"], a["expected"], a["value"]) == (
        orders * 10.0,
        usual,
        round((orders * 10 - usual) / usual * 100, 2),
    )
    assert a["impact_estimate"] == orders * 10 - usual
    assert (a["period"]["start"], a["period"]["end"]) == (last, last)
    assert not items(out, "sales_drop", "B") and not items(out, "sales_spike", "B")
    assert checked(out, "B")["sales_drop"] is None  # B was looked at and is fine


@pytest.mark.parametrize(("cost", "severity"), [(3.0, None), (4.0, "medium"), (6.0, "high")])
def test_food_cost_share_of_the_last_seven_days(cost, severity) -> None:
    """The product sells at 10: a cost of 4 is 40% of sales, 5 points over the limit of 35%."""
    product = [{"product_id": "P", "name": "P", "category": "c", "list_price": 10.0, "unit_cost": cost}]
    out = run(build({"A": flat(20)}, products=product))
    found = items(out, "food_cost_pct_high")
    assert [(a["value"], a["severity"]) for a in found] == ([(cost * 10, severity)] if severity else [])
    if severity:  # 7 days x 200 of sales; the money is only the part over the limit
        assert found[0]["impact_estimate"] == pytest.approx((cost * 10 - 35) / 100 * 1400)
        assert (found[0]["params"]["cost"], found[0]["params"]["net_sales"]) == (cost * 140, 1400.0)


def _waste(branch: str, days: int, cost, items_=("milk",)) -> list[dict]:
    """One waste record per day and item; `cost(k, item)` 0 = no record."""
    return [{"waste_date": day(START, k), "branch_id": branch, "item_id": i, "qty": cost(k, i), "unit": "u",
             "reason": "Expired", "cost": float(cost(k, i))} for k in range(days) for i in items_ if cost(k,
             i)]  # fmt: skip


def test_waste_share_and_a_branch_that_does_not_track_waste() -> None:
    """A wastes 20 of every 200 sold: 10% against a limit of 5%. B's POS has no waste module: unknown, not zero."""
    caps = [{**source("A", day(START, 55))}, {**source("B", day(START, 55)), "capabilities": ["sales", "orders"]}]
    out = run(build({"A": flat(20), "B": flat(20)}, extra=stock_tables() | {"waste": _waste("A", 56, lambda k, i: 20)},
                    sources=caps))  # fmt: skip
    (a,) = items(out, "waste_pct_high")
    assert (a["value"], a["severity"], a["impact_estimate"]) == (10.0, "high", 70.0)  # 5% of 1400
    assert not items(out, "waste_pct_high", "B") and "waste_pct_high" not in checked(out, "B")


def test_a_product_that_falls_while_the_rest_does_not() -> None:
    """Q goes from 10 a day to 3 in the last 28 days; P stays at 20. -70%, 196 units at 10."""
    rows = lambda d: flat(20)(d) + flat(3 if d >= pd.Timestamp(day(START, 28)) else 10, product="Q")(d)  # noqa: E731
    out = run(build({"A": rows}))
    (a,) = items(out, "product_decline")
    assert (a["product_id"], a["value"], a["observed"], a["expected"]) == ("Q", -70.0, 84.0, 280.0)
    assert (a["impact_estimate"], a["severity"]) == (-1960.0, "high")


def test_a_branch_that_falls_as_a_whole_is_not_a_product_decline() -> None:
    rows = lambda d: flat(10 if d >= pd.Timestamp(day(START, 28)) else 20)(d) + flat(  # noqa: E731
        5 if d >= pd.Timestamp(day(START, 28)) else 10, product="Q")(d)  # fmt: skip
    assert not items(run(build({"A": rows})), "product_decline")


# ------------------------------------------------------------------------------------ found, or said to be unchecked
@pytest.mark.parametrize("days", [35, 45, 56, 57, 63, 70])
def test_a_fall_nobody_could_judge_is_not_reported_as_checked(days) -> None:
    """Sales fall 90% on the last day. The engine needs 28 days for a usual level, 28 more for the usual spread, then
    the day itself: from day 57 it finds the fall. Before that the branch's sales were not checked. (A US branch: no
    Eid inside these weeks.)"""
    last = day(START, days - 1)
    out = run(build({"A": steady(special={last: 2})}, days=days, countries={"A": "US"}))
    found = items(out, "sales_drop")
    assert bool(found) == (days >= 57)
    assert checked(out)["sales_drop"] == (None if found else "insufficient_data")
    # one judged day of the last seven says nothing about a spike on the other six
    assert checked(out)["sales_spike"] == (None if days >= 61 else "insufficient_data")


@pytest.mark.parametrize("last", ["2026-02-28", "2026-03-10", "2026-04-04", "2026-04-20", "2026-05-15"])
def test_sales_around_ramadan_are_found_or_said_to_be_unchecked(last) -> None:
    """Ramadan 1447 is 18 February to 19 March 2026. Its first days have no earlier Ramadan day to compare with, and
    the weeks after Eid have too few normal ones: a 90% fall there is either found or said to be unchecked."""
    start = day(last, -149)
    out = run(build({"A": steady(start, special={last: 2})}, start, 150))
    assert items(out, "sales_drop") or checked(out)["sales_drop"] == "insufficient_data"


@pytest.mark.parametrize("last", ["2026-03-29", "2026-04-04", "2026-04-20", "2026-05-15"])
def test_a_fall_in_the_weeks_after_eid_is_found(last) -> None:
    """Ramadan and Eid fill six of the eight weeks before: the usual level is then the last normal weeks before Ramadan.
    The rest of the branch's week is checked too, and nothing is reported on it."""
    start = day(last, -149)
    out = run(build({"A": steady(start, special={last: 2}), "B": steady(start)}, start, 150))
    assert [a["period"]["end"] for a in items(out, "sales_drop")] == [last]
    assert checked(out, "B")["sales_drop"] is None and not items(out, "sales_drop", "B")


def test_the_usual_level_is_the_latest_comparable_days() -> None:
    """Sales double half way: after eight weeks at the new level the old one no longer counts, however far back the
    engine may look."""
    days = 56 + 63
    rows = lambda d: steady(base=40 if (d - pd.Timestamp(START)).days >= 56 else 20)(d)  # noqa: E731
    out = AnomalyEngine().run(ctx(build({"A": rows}, days=days, countries={"A": "US"})))
    assert max(s.period.end for s in out.signals) < pd.Timestamp(day(START, 56 + 56)).date()


def test_an_open_sales_alert_is_not_closed_by_a_week_nobody_could_judge() -> None:
    """The fall was reported on day 95; ten days later Ramadan has begun and nothing can be compared any more."""

    class Reader:
        def __init__(self, doc):
            self.doc = doc

        def published_results(self, kind, **_):
            return [self.doc]

    start = day("2026-02-14", -94)
    rows = steady(start, special={"2026-02-14": 2})
    before = run(build({"A": rows}, start, 95))
    assert items(before, "sales_drop")
    snap = build({"A": rows}, start, 105)
    c = ctx(snap, anomaly=AnomalyEngine().run(ctx(snap)), product_performance=ProductPerformanceEngine().run(ctx(snap)))
    c.results_reader = Reader(before.result)
    after = AlertsEngine().run(c)
    assert after.result is not None
    assert not [a for a in after.result["resolved_items"] if a["type"] == "sales_drop"]
    assert [a["monitoring_status"] for a in items(after, "sales_drop")] != ["ok"]


@pytest.mark.parametrize(("days", "found"), [(40, False), (55, False), (56, True)])
def test_products_with_nothing_to_compare_are_not_reported_as_checked(days, found) -> None:
    """A decline needs 28 days and the 28 before them. Q falls by 90% for the last 14 days."""
    rows = lambda d: flat(20)(d) + flat(1 if d >= pd.Timestamp(day(START, days - 14)) else 10, product="Q")(d)  # noqa: E731
    out = run(build({"A": rows}, days=days))
    assert bool(items(out, "product_decline")) == found
    assert checked(out)["product_decline"] == (None if found else "insufficient_data")


def test_forecast_drift_is_checked_only_where_enough_days_were_scored() -> None:
    """A had 28 scored forecast days, B five (drift needs 14), C none."""
    from engines.forecast import accuracy

    snap = build({"A": steady(), "B": steady(), "C": steady()}, days=70)
    end = snap.window[1]
    rows = pd.DataFrame([{"branch_id": b, "date": pd.Timestamp(day(str(end), -k)), "horizon_bucket": "1-7",
        "segment": "all",
                          "actual": 200.0, "point": 200.0, "naive": 190.0, "lower": 150.0, "upper": 250.0,
                          "scale": 10.0}
                         for b, n in (("A", 28), ("B", 5)) for k in range(n)])  # fmt: skip
    assert set(accuracy.judged(rows, end)) == {"A"}
    fc = EngineOutput(data={"accuracy": pd.DataFrame({"branch_id": ["all", "A", "B"], "n": [33, 28, 5]}),
                            "drift_checked": accuracy.judged(rows, end)})  # fmt: skip
    out = run(snap, forecast=fc)
    assert [checked(out, b)["forecast_drift"] for b in "ABC"] == [None, "not_scored", "not_scored"]


# ------------------------------------------------------------------------------------------------- chance is not news
def test_slow_products_do_not_raise_alerts_by_chance() -> None:
    """Nothing changes in 30 branches: eight products with the same demand every day of eight weeks, 22 to 340 units in
    four weeks. A slow product easily sells 30% less by luck alone. At most one alert in ten branches."""
    import numpy as np

    rng = np.random.default_rng(20)
    rates = [0.8, 1, 1.5, 2, 3, 5, 8, 12]
    rows = lambda d: [(12, f"P{i}", 1, 10.0) for i, r in enumerate(rates) for _ in range(rng.poisson(r))]  # noqa: E731
    snap = build({f"B{k}": rows for k in range(30)})
    signals = [s for s in ProductPerformanceEngine().run(ctx(snap)).signals if s.type == "product_decline"]
    assert len(signals) <= 3, [(s.scope.branch_id, s.scope.product_id, s.observed, s.expected) for s in signals]


def test_two_received_days_are_not_a_four_week_decline() -> None:
    """Q sells one a day. Only 5 of the last 28 days arrived, with 2 sold where 5 were expected: luck, not a decline."""
    recent = [pd.Timestamp(day(START, 51 + k)) for k in range(5)]

    def rows(d):
        if pd.Timestamp(day(START, 28)) <= d < recent[0]:
            return []
        return flat(20)(d) + ([] if d in recent[:3] else flat(1, product="Q")(d))

    assert not [
        s for s in ProductPerformanceEngine().run(ctx(build({"A": rows}))).signals if s.type == "product_decline"
    ]


# ------------------------------------------------------------------------------------------------------- root causes
def _causes(snap) -> dict[str, list[dict]]:
    alerts = run(snap)
    out = RootCauseEngine().run(ctx(snap, alerts=alerts))
    assert out.result is not None
    return {i["alert_type"]: i["drivers"] for i in out.result["items"]}


def test_the_cause_of_a_waste_rise_with_days_missing() -> None:
    """20 a day was wasted before, 30 a day now. Two days of the last week never arrived: still 30 a day, not 21."""
    gone = {51, 52}
    snap = build({"A": lambda d: [] if (d - pd.Timestamp(START)).days in gone else flat(30)(d)},
        extra=stock_tables() | {
        "waste": _waste("A", 56, lambda k, i: 0 if k in gone else 30 if k >= 49 else 20)})  # fmt: skip
    drivers = {d["driver"]: d for d in _causes(snap)["waste_pct_high"]}
    assert "persistent_level" not in drivers
    assert (drivers["waste_item"]["params"]["now"], drivers["waste_item"]["params"]["before"]) == (30.0, 20.0)


def test_fewer_orders_or_smaller_orders() -> None:
    """Fewer orders at the same price: all of the fall is orders. As many orders at 2 instead of 10: it is their
    value."""
    last = day(START, 89)
    fewer = _causes(build({"A": steady(special={last: 8})}, days=90))["sales_drop"]
    first = next(d for d in fewer if d["driver"] in ("orders_change", "order_value_change"))
    assert (first["driver"], first["share_pct"]) == ("orders_change", 100.0)
    usual = steady()
    smaller = _causes(build({"A": lambda d: [(h, p, q, 2.0) for h, p, q,
        _ in usual(d)] if d == pd.Timestamp(last) else usual(d)},
                            days=90))["sales_drop"]  # fmt: skip
    top = max(
        (d for d in smaller if d["driver"] in ("orders_change", "order_value_change")), key=lambda d: d["share_pct"]
    )
    assert top["driver"] == "order_value_change" and top["share_pct"] >= 90
