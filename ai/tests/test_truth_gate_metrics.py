"""The data gate, the marts and the metrics against rows counted by hand (docs/plans/AI_FULL_CHECK.md G1-G3, M1, M2): a
client without a module, with an empty table or without an optional column is a normal client; unknown is never zero or
infinite."""

from __future__ import annotations

import json
from collections import defaultdict
from types import SimpleNamespace

import pandas as pd
import pytest

from connect.orchestrator import Orchestrator
from contracts.data import DATASETS
from data.marts import Marts
from data.quality import run_quality
from data.snapshot import DATASET_CAPABILITY, Snapshot, build_snapshot
from engines.metrics.engine import MetricsEngine
from engines.registry import all_engines
from tests.mini_tenant import START, build, count, ctx, day, flat, sales_forecast, stock_tables
from tests.synthetic_tenant import snapshot as full_snapshot


@pytest.fixture(scope="module")
def base():
    return full_snapshot()


def _empty(name):
    return lambda t: {**t, name: t[name].iloc[0:0]}


NORMAL_CLIENTS = {
    "no waste module": (["waste"], lambda t: {k: v for k, v in t.items() if k != "waste"}),
    "no purchases module": (["purchases"], lambda t: {k: v for k, v in t.items() if k != "purchases"}),
    "no waste recorded yet": ([], _empty("waste")),
    "no purchases yet": ([], _empty("purchases")),
    "no suppliers yet": ([], _empty("suppliers")),
    "only urgent purchases": ([], lambda t: {**t, "purchases": t["purchases"].assign(order_type="Urgent")}),
    "a supplier not in the list": ([], lambda t: {**t, "purchases": t["purchases"].assign(supplier_id="ZZ")}),
    "recipes of products not sold": ([], lambda t: {**t, "bom": t["bom"].assign(product_id="ZZ")}),
}


@pytest.mark.parametrize("without, change", NORMAL_CLIENTS.values(), ids=NORMAL_CLIENTS)
def test_a_normal_client_is_not_refused(base, without, change) -> None:
    caps = base.capabilities.model_copy(
        update={"available": [c for c in base.capabilities.available if c not in without]}
    )
    report = run_quality(change(dict(base.tables)), caps)
    assert report.passed, report.errors


FLAGS = ("BE_PATTERNS", "BE_INVENTORY", "BE_RECIPE_BOM", "BE_LABOUR", "BE_RECOMMENDATIONS")
OPTIONAL = {
    name: [c for c, info in model.model_fields.items() if not info.is_required()] for name, model in DATASETS.items()
}


def _what_breaks(base, tables) -> list[str]:
    """The gate, then every engine that reads the tables, in the orchestrator's order (the forecast is given)."""
    report = run_quality(tables, base.capabilities)
    if not report.passed:
        return report.errors
    snap = Snapshot(snapshot_id="s", capabilities=base.capabilities, tables=tables, quality=report)
    engines = {e.name: e for e in all_engines() if e.name not in ("forecast", "forecast_screen")}
    run = ctx(snap, forecast=sales_forecast({"B1": 500.0, "B2": 500.0}, str(snap.window[1])))
    broken = []
    for name in Orchestrator(list(engines.values())).plan():
        if name in engines:
            try:
                run.outputs[name] = engines[name].run(run)
            except Exception as exc:  # noqa: BLE001 (collected, so one test names every engine that breaks)
                broken.append(f"{name}: {type(exc).__name__}: {exc}")
    return broken


def test_every_optional_column_can_be_left_out(base, monkeypatch) -> None:
    """The contract marks these columns optional, so a client may not send them: one at a time, then none of them."""
    for flag in FLAGS:
        monkeypatch.setenv(flag, "1")
    sent = {name: [c for c in OPTIONAL[name] if c in df.columns] for name, df in base.tables.items()}
    without = lambda drop: {n: df.drop(columns=drop.get(n, [])) for n, df in base.tables.items()}  # noqa: E731
    cases = {f"{n}.{c}": without({n: [c]}) for n, cols in sent.items() for c in cols} | {"none sent": without(sent)}
    assert len(cases) > 10 and not _what_breaks(base, dict(base.tables))
    broken = {case: why for case, tables in cases.items() if (why := _what_breaks(base, tables))}
    assert not broken, "\n".join(f"{k}: {v[:2]}" for k, v in broken.items())


def _from_net(snap: Snapshot, **changed) -> Snapshot:
    """The same tables, read through .NET's client as in a real run."""
    tables = {**snap.tables, **changed}
    client = SimpleNamespace(tenant_id=snap.tenant_id, capabilities=lambda: snap.capabilities,
                             fetch_df=lambda name: tables[name].copy())  # fmt: skip
    return build_snapshot(client, [n for n in tables if n in DATASET_CAPABILITY])


def test_one_sale_with_a_wrong_clock_does_not_move_the_whole_tenant() -> None:
    """A device set a month ahead sends one line. Every window ends on the last day, so all the branches would look a
    month behind and no alert could be judged: the line is left out, and named. Tomorrow is kept (branches east of
    UTC)."""
    clean = _from_net(build({"A": flat(5), "B": flat(5)}))
    lines, today = clean.tables["sales-lines"], pd.Timestamp.now("UTC").tz_localize(None).normalize()
    stray = lambda days: lines.iloc[[0]].assign(line_id="x", business_date=today + pd.Timedelta(days=days))  # noqa: E731
    hit = _from_net(clean, **{"sales-lines": pd.concat([lines, stray(30)], ignore_index=True)})
    assert hit.window == clean.window and hit.quality.passed and len(hit.tables["sales-lines"]) == len(lines)
    warned = [w for w in hit.quality.warnings if w.startswith("sales-lines: 1 row") and day(today, 30) in w]
    assert len(warned) == 1, hit.quality.warnings
    assert not [w for w in hit.quality.warnings if "days behind" in w or "no sales between" in w]
    kept = _from_net(clean, **{"sales-lines": pd.concat([lines, stray(1)], ignore_index=True)})
    assert kept.window[1] == (today + pd.Timedelta(days=1)).date()


def test_a_required_column_missing_or_misnamed_is_named(base) -> None:
    """The first mistake of any new connection: `businessDate` for `business_date`. The gate names the table and the
    column, whichever it is; the run never ends in a KeyError."""
    wrong = []
    for name, df in base.tables.items():
        for c in (c for c in df.columns if DATASETS[name].model_fields[c].is_required()):
            camel = c.title().replace("_", "")
            errors = _from_net(base, **{name: df.rename(columns={c: camel})}).quality.errors
            if not any(e.startswith(f"{name}: missing columns") and c in e for e in errors):
                wrong.append((name, c, errors[:1]))
    assert not wrong


def test_a_column_the_contract_does_not_know_is_named_not_dropped_in_silence(base) -> None:
    """`leadTime` for `lead_time_days` is optional, so nothing fails: without a word, every supplier's lead time would
    just be unknown."""
    renamed = base.tables["suppliers"].rename(columns={"lead_time_days": "leadTime"})
    quality = _from_net(base, suppliers=renamed).quality
    assert quality.passed and any(w.startswith("suppliers: ") and "leadTime" in w for w in quality.warnings)
    assert not any("leadTime" in w or "not in the contract" in w for w in _from_net(base).quality.warnings)


def test_hours_without_an_order_count_are_not_a_mismatch() -> None:
    """.NET may leave orders_in_hour empty. 5 orders at 12:00: a stated 5 matches, a stated 4 does not, empty says
    nothing."""

    def says(stated):
        hours = [{"business_date": day(START, k), "branch_id": "A", "hour": 12, "staff_on_shift": 1,
            "labour_hours": 1.0,
                  "orders_in_hour": stated(k)} for k in range(10)]  # fmt: skip
        quality = build({"A": flat(5)}, days=10, extra={"labour-hours": hours}).quality
        return [w for w in quality.warnings if "orders_in_hour" in w]

    assert not says(lambda k: None) and not says(lambda k: 5 if k < 5 else None)
    assert "80.0% of hours match" in says(lambda k: [5, 5, 5, 5, 4][k] if k < 5 else None)[0]


@pytest.mark.parametrize("suffix", ["T00:00:00", "T00:00:00Z", "T00:00:00.0000000+03:00", "a zone per branch"])
def test_a_day_sent_with_a_time_zone_is_the_day_as_written(suffix) -> None:
    """.NET writes a DateTime as 2025-05-04T00:00:00Z. It is the branch's 4 May, never the day it is in UTC."""
    plain = _from_net(build({"A": flat(3), "B": flat(2)}, days=7))
    zone = {"A": "T00:00:00+03:00", "B": "T00:00:00+04:00"} if suffix.startswith("a") else {}
    dated = {}
    for name in ("sales-lines", "orders"):
        t = plain.tables[name]
        text = [f"{d:%Y-%m-%d}{zone.get(b, suffix)}" for d, b in zip(t["business_date"], t["branch_id"], strict=True)]
        dated[name] = t.assign(business_date=text)
    snap = _from_net(plain, **dated)
    assert snap.quality.passed, snap.quality.errors
    assert snap.window == plain.window
    assert MetricsEngine().run(ctx(snap)).result["rows"] == MetricsEngine().run(ctx(plain)).result["rows"]


def test_a_day_with_a_time_of_its_own_is_refused_by_name() -> None:
    """Midnight in Riyadh written in UTC is 21:00 the evening before: nobody can say which day was meant. Every row is
    checked, not only the first ones."""
    plain = _from_net(build({"A": flat(5), "B": flat(5)}))
    t = plain.tables["sales-lines"]
    text = [
        f"{d:%Y-%m-%d}T{'21' if b == 'B' else '00'}:00:00Z"
        for d, b in zip(t["business_date"], t["branch_id"], strict=True)
    ]
    report = _from_net(plain, **{"sales-lines": t.assign(business_date=text)}).quality
    assert [e for e in report.errors if e.startswith("sales-lines.business_date: 280 rows are not date")], report.errors


def test_prices_and_deliveries_may_be_dated_ahead() -> None:
    """A price list that starts next month and a delivery due next week are normal; a sale or a count from then is
    not."""
    today = pd.Timestamp.now("UTC").tz_localize(None).normalize()
    po = {"po_number": "1", "order_date": day(START, 10), "delivery_date": day(today, 7), "branch_id": "A",
        "supplier_id": "S",
          "item_id": "milk", "qty": 5.0, "unit": "u", "unit_cost": 1.0, "line_total": 5.0,
          "order_type": None}  # fmt: skip
    extra = stock_tables() | {"purchases": [po], "stock-counts": [count("A", 5.0, day(today, 30))]}
    extra["item-prices"].append({**extra["item-prices"][0], "effective_from": day(today, 30), "unit_cost": 2.0})
    snap = _from_net(build({"A": flat(5)}, extra=extra))
    assert (len(snap.tables["purchases"]), len(snap.tables["item-prices"]), len(snap.tables["stock-counts"])) == (
        1,
        2,
        0,
    )
    assert any(w.startswith("stock-counts: 1 row") for w in snap.quality.warnings)


def test_a_slow_supplier_is_still_named_next_to_an_unlisted_one() -> None:
    """The lead-time check keeps working: S promises 2 days and takes 5; Z is not in the supplier list."""
    po = {"order_date": day(START, 10), "branch_id": "A", "item_id": "milk", "qty": 5.0, "unit": "u", "unit_cost": 1.0,
          "line_total": 5.0, "order_type": None}  # fmt: skip
    rows = [{**po, "po_number": "1", "supplier_id": "S", "delivery_date": day(START, 15)},
            {**po, "po_number": "2", "supplier_id": "Z", "delivery_date": day(START, 12)}]  # fmt: skip
    q = build({"A": flat()}, days=30, extra={**stock_tables(lead=2), "purchases": rows}).quality
    assert q.passed
    assert any("S 0% on time, stated 2d, usually 5d" in w for w in q.warnings), q.warnings


def test_the_stock_balance_of_a_client_without_waste_or_purchases() -> None:
    """100 counted on day 0, 10 used a day on days 1 to 9, 10 counted on day 9: everything is explained."""
    extra = stock_tables() | {"stock-counts": [count("A", 100.0, day(START, 0)), count("A", 10.0, day(START, 9))]}
    snap = build({"A": flat(10)}, days=10, extra=extra, available=["sales", "orders", "inventory", "suppliers", "bom"])
    assert snap.quality.passed, snap.quality.errors
    row = Marts(snap).inventory_balance.iloc[0]
    assert (row["branch_id"], row["item_id"]) == ("A", "milk")
    assert (row["opening"], row["used"], row["expected_closing"], row["gap_vs_book"]) == (100.0, 90.0, 10.0, 0.0)


@pytest.mark.parametrize(
    "table, column", [("sales-lines", "qty"), ("sales-lines", "net_amount"), ("expenses", "amount")]
)
def test_a_number_sent_as_text_is_named_not_a_crash(base, table, column) -> None:
    """ "2.0" in JSON is text: adding it up would join the characters. The gate refuses it and says which column."""
    tables = {**base.tables, table: base.tables[table].assign(**{column: base.tables[table][column].astype(str)})}
    report = run_quality(tables, base.capabilities)
    assert not report.passed
    assert any(e.startswith(f"{table}.{column}:") and "text" in e for e in report.errors), report.errors
    assert not any("crashed" in e for e in report.errors), report.errors


def test_a_month_refunded_to_zero_has_no_percentages() -> None:
    """January: 5 sales of 10 and 5 refunds of 10 (net 0), 50 of payroll. A share of nothing is unknown, not
    infinite."""
    rows = lambda d: [(12, "P", 1, 10.0), (13, "P", -1, 10.0)] if d.month == 1 else [(12, "P", 1, 10.0)] * 2  # noqa: E731
    pay = [{"month": m, "branch_id": "A", "account_code": "6100", "account_name": "Payroll", "amount": 50.0}
           for m in ("2025-01", "2025-02")]  # fmt: skip
    snap = build({"A": rows}, "2025-01-27", 10, extra={"expenses": pay}, labour_accounts=["6100"])
    out = MetricsEngine().run(ctx(snap))
    json.dumps(out.result, allow_nan=False)  # what .NET receives must be valid JSON
    months = {(r["period_key"], r["metric"]): r["value"] for r in out.result["rows"] if r["grain"] == "month"}
    assert months[("2025-01", "net_sales")] == 0.0 and months[("2025-01", "operating_profit")] == -50.0
    assert not {("2025-01", m) for m in ("labour_pct", "operating_margin_pct", "cost_of_sales_pct")} & set(months)
    # February: 5 days x 2 x 10 = 100 of sales, 10 units x 4 = 40 of cost, 50 of payroll
    feb = {m: v for (k, m), v in months.items() if k == "2025-02"}
    assert (feb["net_sales"], feb["cogs"], feb["labour_pct"], feb["operating_profit"]) == (100.0, 40.0, 50.0, 10.0)
    assert feb["operating_margin_pct"] == 10.0


def test_labour_cost_is_unknown_until_net_declares_the_labour_accounts() -> None:
    """The month has 50 of payroll, but nothing says account 6100 is labour: unknown, never 0 and 0%."""
    pay = {"month": "2025-05", "branch_id": "A", "account_code": "6100", "account_name": "Payroll", "amount": 50.0}
    for accounts, labour in ((None, {}), (["6100"], {"labour_cost": 50.0, "labour_pct": 16.67})):  # 50 / 300
        snap = build({"A": flat(3)}, days=10, extra={"expenses": [pay]}, labour_accounts=accounts)
        rows = {r["metric"]: r["value"] for r in MetricsEngine().run(ctx(snap)).result["rows"] if r["grain"] == "month"}
        assert {k: v for k, v in rows.items() if k.startswith("labour")} == labour
        assert rows["opex"] == 50.0  # the expense itself is known either way


def test_every_metric_against_the_raw_rows(base) -> None:
    """The whole synthetic tenant, added up again with dictionaries and loops: no pandas, no marts."""
    t = {k: v.to_dict("records") for k, v in base.tables.items()}
    recipes = defaultdict(list)
    for r in t["bom"]:
        recipes[str(r["product_id"])].append((str(r["item_id"]), float(r["qty_per_unit"])))
    prices = defaultdict(list)
    for r in t["item-prices"]:
        prices[str(r["item_id"])].append((str(pd.Timestamp(r["effective_from"]).date()), float(r["unit_cost"])))
    flat_item = {str(r["item_id"]): float(r["base_unit_cost"]) for r in t["items"]}
    flat_product = {str(r["product_id"]): float(r["unit_cost"]) for r in t["products"]}

    def cost(product: str, on: str) -> float:
        if product not in recipes:
            return flat_product[product]
        return sum(
            q * max([p for p in prices[i] if p[0] <= on], default=("", flat_item[i]))[1] for i, q in recipes[product]
        )

    sales, units, cogs, waste = (defaultdict(float) for _ in range(4))
    orders = defaultdict(set)
    for r in t["sales-lines"]:
        on = str(pd.Timestamp(r["business_date"]).date())
        for key in ((str(r["branch_id"]), "day", on), (str(r["branch_id"]), "month", on[:7])):
            sales[key] += r["net_amount"]
            units[key] += r["qty"]
            cogs[key] += r["qty"] * cost(str(r["product_id"]), on)
            orders[key].add(r["order_id"])
    for r in t["waste"]:
        on = str(pd.Timestamp(r["waste_date"]).date())
        for key in ((str(r["branch_id"]), "day", on), (str(r["branch_id"]), "month", on[:7])):
            waste[key] += r["cost"]
    opex, labour = defaultdict(float), defaultdict(float)
    for r in t["expenses"]:
        key = (str(r["branch_id"]), "month", str(r["month"]))
        opex[key] += r["amount"]
        labour[key] += r["amount"] if str(r["account_code"]) in base.capabilities.labour_account_codes else 0.0

    got = {(r["branch_id"], r["grain"], r["period_key"], r["metric"]): r["value"]
           for r in MetricsEngine().run(ctx(base)).result["rows"]}  # fmt: skip
    want: dict[tuple, float] = {}
    for k, s in sales.items():
        want |= {(*k, "net_sales"): s, (*k, "orders"): len(orders[k]), (*k, "items_sold"): units[k], (*k,
            "cogs"): cogs[k],
                 (*k, "waste_cost"): waste[k], (*k, "aov"): s / len(orders[k]), (*k, "waste_pct"): waste[k] / s * 100,
                 (*k, "cost_of_sales_pct"): (cogs[k] + waste[k]) / s * 100}  # fmt: skip
        if k[1] == "month":
            profit = s - cogs[k] - waste[k] - opex[k]
            want |= {(*k, "opex"): opex[k], (*k, "labour_cost"): labour[k], (*k, "labour_pct"): labour[k] / s * 100,
                     (*k, "operating_profit"): profit, (*k, "operating_margin_pct"): profit / s * 100}  # fmt: skip
    assert set(got) == set(want)
    wrong = {k: (got[k], v) for k, v in want.items() if abs(got[k] - v) > 0.0101}
    assert not wrong, list(wrong.items())[:5]


def test_a_missing_day_is_not_published_as_zero() -> None:
    gone = pd.Timestamp(START) + pd.Timedelta(days=3)
    snap = build({"A": lambda d: [] if d == gone else flat(3)(d)}, days=7, available=["sales", "orders"])
    days = [
        r for r in MetricsEngine().run(ctx(snap)).result["rows"] if r["grain"] == "day" and r["metric"] == "net_sales"
    ]
    assert {r["period_key"]: r["value"] for r in days} == {day(START, k): 30.0 for k in range(7) if k != 3}


def test_untracked_waste_and_missing_expenses_stay_unknown() -> None:
    snap = build({"A": flat(3)}, days=10, available=["sales", "orders"])
    metrics = {r["metric"] for r in MetricsEngine().run(ctx(snap)).result["rows"]}
    assert not metrics & {"waste_cost", "waste_pct", "opex", "labour_cost", "operating_profit", "operating_margin_pct"}
