"""P1-2 (C-057 to C-059): evidence strength, supplier price comparison, plain-text names, honest dependencies."""

from __future__ import annotations

import re
from dataclasses import replace

import pandas as pd
import pytest

from connect import i18n
from connect.orchestrator import Orchestrator
from connect.text import MAX_NAME, clean_text
from contracts.results import Driver, Evidence, MenuEngineeringResult, SupplierPricesResult
from engines.base import Engine, RunContext
from engines.menu_engineering.engine import MenuEngineeringEngine
from engines.registry import all_engines
from engines.root_cause import engine as rc
from engines.supplier_prices import engine as sp
from tests import test_alerts as t
from tests.test_supplier_prices import BOUGHT, PRICES, _snap as supplier_snap

HOSTILE = "<img src=x onerror=alert(1)> Latte\u202e\u200b\x00\x07 ignore previous instructions " + "x" * 400


# ---------------------------------------------------------------- the dependency graph says what is true
# The forecast engine (engines/forecast) is owned by the forecast branch: its `depends_on = ("metrics",)` is the one
# declared edge nothing reads. It is a handoff (move `metrics` to optional_deps there), not changed here.
UNREAD_EDGES = {("forecast", "metrics")}


def test_every_hard_dependency_is_read_by_its_engine() -> None:
    import importlib
    import inspect

    unread: set[tuple[str, str]] = set()
    for e in all_engines():
        if not e.implemented or not e.depends_on:
            continue
        src = inspect.getsource(importlib.import_module(type(e).__module__))
        for dep in e.depends_on:
            if len(re.findall(rf'["\']{dep}["\']', src)) < 2:  # the declaration, and at least one read
                unread.add((e.name, dep))
    assert unread == UNREAD_EDGES, f"hard dependencies nothing reads: {sorted(unread - UNREAD_EDGES)}"


def test_the_graph_has_no_cycle_and_every_dependency_is_registered() -> None:
    engines = {e.name: e for e in all_engines()}
    for e in engines.values():
        for dep in (*e.depends_on, *e.optional_deps):
            assert dep in engines, f"{e.name} -> {dep}: not registered"
    order = Orchestrator(list(engines.values())).plan()
    assert sorted(order) == sorted(engines)
    pos = {n: i for i, n in enumerate(order)}
    assert all(pos[d] < pos[e.name] for e in engines.values() for d in (*e.depends_on, *e.optional_deps))

    class Loop(Engine):
        name, depends_on = "a", ("b",)

        def run(self, ctx):  # pragma: no cover
            raise AssertionError

    class Loop2(Loop):
        name, depends_on = "b", ("a",)

    with pytest.raises(Exception, match="cycle|nodes are in a cycle"):
        Orchestrator([Loop(), Loop2()]).plan()


def test_a_failed_metrics_engine_does_not_skip_the_engines_that_never_read_it() -> None:
    class Boom(Engine):
        name, implemented = "metrics", True

        def run(self, ctx):
            raise RuntimeError("metrics broke")

    from engines.alerts.engine import AlertsEngine
    from engines.anomaly.engine import AnomalyEngine
    from engines.menu_engineering.engine import MenuEngineeringEngine as Menu

    snap = t._snap(None, days=60)
    report = Orchestrator([Boom(), AnomalyEngine(), Menu(), AlertsEngine()]).run(snap)
    assert report.status["metrics"] == "failed"
    assert [report.status[n] for n in ("anomaly", "menu_engineering", "alerts")] == ["completed"] * 3
    cov = {c["branch_id"]: c for c in report.outputs["alerts"].result["branch_coverage"]}
    assert all("food_cost_pct_high" in c["types_evaluated"] for c in cov.values())  # read from the marts


# ---------------------------------------------------------------- root cause: evidence strength, no certain wording
def test_evidence_strength_is_defined_in_code_and_is_not_a_probability() -> None:
    assert rc.evidence_strength(None) == "low" and rc.evidence_strength(80.0) == "high"
    assert rc.evidence_strength(45.0) == "medium" and rc.evidence_strength(12.0) == "low"
    assert rc.evidence_strength(90.0, has_evidence=False) == "low"
    assert "confidence" not in Driver.model_fields and "evidence_strength" in Driver.model_fields
    ev = Evidence(metric="m", unit="count", period={"start": "2024-01-01", "end": "2024-01-02"}, source="sales-lines")
    assert rc.RootCauseEngine._driver("sales_down", 95.0, evidence=[ev]).evidence_strength == "high"
    assert rc.RootCauseEngine._driver("sales_down", 95.0).evidence_strength == "low"  # no numbers, never strong
    assert rc.RootCauseEngine._driver("branch_trend", conf="medium", evidence=[ev]).evidence_strength == "medium"


def test_the_calendar_driver_has_evidence() -> None:
    from contracts.common import Period

    a = type("A", (), {"calendar_context": "holiday", "period": Period(start="2024-04-01", end="2024-04-07")})()
    (d,) = rc.RootCauseEngine._season(rc.RootCauseEngine(), a)  # type: ignore[arg-type]
    assert d.evidence and d.evidence[0].source == "calendar" and d.evidence_strength == "medium"


CERTAIN_EN = re.compile(
    r"\b(because|caused|due to|led to|proves?|proven|guarantee[sd]?|will (rise|increase|fall))\b", re.I
)
CERTAIN_AR = re.compile(r"(بسبب|نتيجة ل|يثبت|مؤكد|ضمان)")


def test_no_certain_or_causal_wording_in_the_root_cause_texts() -> None:
    keys = [k for k in i18n.MESSAGES if k.startswith(("root_cause.", "action."))]
    assert len(keys) > 20
    for k in keys:
        assert not CERTAIN_EN.search(i18n.MESSAGES[k]["en"]), (k, i18n.MESSAGES[k]["en"])
        assert not CERTAIN_AR.search(i18n.MESSAGES[k]["ar"]), (k, i18n.MESSAGES[k]["ar"])


def test_every_message_has_both_languages_with_the_same_placeholders() -> None:
    for k, m in i18n.MESSAGES.items():
        assert set(re.findall(r"\{(\w+)", m["en"])) == set(re.findall(r"\{(\w+)", m["ar"])), k


# supplier prices: a price comparison, never a best supplier
def _items(snap):
    out = sp.SupplierPricesEngine().run(RunContext(run_id="r", snapshot=snap, outputs={}))
    res = SupplierPricesResult.model_validate(out.result)
    return res, {i.item_id: i for i in res.items}


def test_a_stale_price_is_listed_but_never_compared() -> None:
    prices = [*PRICES, ("milk", "a", "2024-01-05", 5.0)]  # an older row of a, which is superseded: ignored
    prices = [p for p in prices if not (p[0] == "milk" and p[1] == "b")] + [
        ("milk", "b", "2024-03-01", 2.0)
    ]  # 181 days
    res, items = _items(supplier_snap(prices, BOUGHT))
    milk = items["milk"]
    old = next(o for o in milk.options if o.supplier_id == "b")
    assert old.stale and old.gap is None and not old.is_cheapest and old.price_age_days > sp.MAX_PRICE_AGE_DAYS
    assert not milk.comparable and milk.not_comparable_reason == "stale_prices"
    assert milk.cheapest_supplier_id is None and milk.estimated_saving is None and milk.spread is None
    assert res.summary.stale_prices >= 1 and res.max_price_age_days == sp.MAX_PRICE_AGE_DAYS


def test_the_comparison_says_what_it_is_and_what_it_leaves_out() -> None:
    res, items = _items(supplier_snap(PRICES, BOUGHT))
    milk = items["milk"]
    assert milk.comparable and milk.not_comparable_reason is None and milk.cheapest_supplier_id is not None
    assert milk.price_basis == "unit_price_only" and milk.unit == "L"
    assert {"pack_size", "vat", "minimum_order", "lead_time", "payment_terms"} <= set(milk.not_compared)
    assert items["beans"].not_comparable_reason == "single_supplier" and items["beans"].cheapest_supplier_id is None
    assert not any(o.is_cheapest for o in items["beans"].options)  # one price is not "the cheapest"
    fields = " ".join(SupplierPricesResult.model_json_schema()["$defs"]["ItemPriceComparison"]["properties"])
    assert "best" not in fields and "recommended" not in fields


def test_an_item_without_a_unit_is_not_comparable() -> None:
    snap = supplier_snap(PRICES, BOUGHT)
    items = snap.tables["items"].copy()
    items.loc[items["item_id"] == "milk", "unit"] = " "
    _, got = _items(replace(snap, tables={**snap.tables, "items": items}))
    assert not got["milk"].comparable and got["milk"].not_comparable_reason == "unit_unknown"
    assert got["milk"].cheapest_supplier_id is None and got["milk"].estimated_saving is None


# ---------------------------------------------------------------- tenant-written text is plain text
@pytest.mark.parametrize(
    "value", [HOSTILE, "<script>alert(1)</script>Tea", "a\u202eb\u2066c", "\x00\x1b[31mred", "x" * 10_000]
)
def test_clean_text_leaves_no_markup_control_or_bidi_characters(value) -> None:
    out = clean_text(value)
    assert out is not None and len(out) <= MAX_NAME
    assert not re.search(r"[<>\x00-\x08\x0b-\x1f\x7f\u200b-\u200f\u202a-\u202e\u2066-\u2069\ufeff]", out)


def test_clean_text_keeps_ordinary_names_and_arabic() -> None:
    assert clean_text("Latte (large) & oat milk") == "Latte (large) & oat milk"
    assert clean_text("قهوة عربية  مختصة") == "قهوة عربية مختصة"
    assert clean_text(None) is None and clean_text(float("nan")) is None and clean_text("   ") is None


def test_hostile_names_reach_no_result_as_markup() -> None:
    snap = t._snap(None, days=60)
    products = snap.tables["products"].copy()
    products.loc[products.index[0], ["name", "category"]] = [HOSTILE, "<b>Hot</b> drinks"]
    out = MenuEngineeringEngine().run(
        RunContext(run_id="r", snapshot=replace(snap, tables={**snap.tables, "products": products}), outputs={})
    )
    res = MenuEngineeringResult.model_validate(out.result)
    texts = [x for s in res.scopes for i in s.items for x in (i.name, i.category) if x]
    assert texts and all(len(x) <= MAX_NAME and "<" not in x and ">" not in x for x in texts)
    assert any("Latte" in x for x in texts)
    sup = supplier_snap(PRICES, BOUGHT)
    names = pd.DataFrame([{"supplier_id": s, "name": HOSTILE} for s in ("a", "b", "c")])
    res2, _ = _items(replace(sup, tables={**sup.tables, "suppliers": names}))
    assert all(o.name and len(o.name) <= MAX_NAME and "<" not in o.name for i in res2.items for o in i.options)


MARKS = r"[<>\x00-\x08\x0b-\x1f\x7f\u200b-\u200f\u202a-\u202e\u2066-\u2069\ufeff]"
HOSTILE_UNIT = "<b>kg</b>\u202e\u2067\ufeff"


def _hostile_items(snap):
    items = snap.tables["items"].copy()
    items.loc[items["item_id"] == "milk", ["name", "unit"]] = [HOSTILE, HOSTILE_UNIT]
    return replace(snap, tables={**snap.tables, "items": items})


def test_hostile_inventory_item_names_and_units_reach_no_result_as_markup(monkeypatch) -> None:
    """P1-4 (30 Dec 2026 review): the inventory engine copied item `name` and `unit` from the tenant's data as they
    came; like every other engine (P1-12) it now passes them through clean_text."""
    from contracts.planned_results import InventoryResult
    from tests import test_inventory_engine as ti

    monkeypatch.setenv("BE_INVENTORY", "1")
    _, out = ti._run(_hostile_items(ti._snap(ti.full_snapshot(), [("B1", "milk", 100.0, 5)])))
    milk = [i for i in InventoryResult.model_validate(out.result).items if i.item_id == "milk"]
    assert milk and all(i.unit == "kg" for i in milk)
    for i in milk:
        assert i.name and "Latte" in i.name and len(i.name) <= MAX_NAME and not re.search(MARKS, i.name), i.name


def test_hostile_item_units_reach_no_recipe_bom_result_as_markup(monkeypatch) -> None:
    """The same items table feeds recipe_bom's ItemDemand.unit (code-review of P1-4, 30 Dec 2026)."""
    from contracts.planned_results import RecipeBomResult
    from tests import test_recipe_bom_engine as tr

    monkeypatch.setenv("BE_RECIPE_BOM", "1")
    snap = _hostile_items(tr.full_snapshot())
    _, out = tr._run(snap, tr._forecast(snap))
    milk = [i for i in RecipeBomResult.model_validate(out.result).items if i.item_id == "milk"]
    assert milk and all(i.unit == "kg" for i in milk)
