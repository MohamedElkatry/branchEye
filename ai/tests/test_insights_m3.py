"""Insight builder rules for the M3 signals (unusual days, products declining, menu class changes, under budget):
numbers only from engines, ar/en i18n keys, posted as Insight results. SYNTHETIC data (the multi-POS mock over 26
weeks with planted events): mechanics only."""

from __future__ import annotations

import string
from datetime import date

import pandas as pd
import pytest

from connect import i18n
from connect import insight_builder as ib
from contracts.common import Period, Scope
from contracts.signals import Signal


@pytest.fixture(scope="module")
def snapshot():
    """The in-repo synthetic tenant with all 13 tables (tests/synthetic_tenant.py), so CI runs these tests: the
    coffee_chain demo data is git-ignored."""
    from tests.synthetic_tenant import snapshot as synthetic

    return synthetic()


def _sig(kind: str, **kw) -> Signal:
    base = dict(
        type=kind,
        engine="anomaly" if kind == "unusual_day" else "product_performance",
        engine_version="0.1.0",
        tenant_id="t",
        scope=Scope(branch_id="b1"),
        period=Period(start=date(2026, 3, 2), end=date(2026, 3, 2)),
        input_snapshot_id="s",
    )
    base.update(kw)
    return Signal(**base)


def test_an_unusual_drop_is_a_risk_and_a_spike_an_observation() -> None:
    drop = _sig(
        "unusual_day",
        metric="net_sales",
        observed=400.0,
        expected=1000.0,
        details={"direction": "drop", "days": 1, "peak_z": -6.1, "pct_vs_expected": -60.0, "basis": "forecast"},
    )
    spike = _sig(
        "unusual_day",
        metric="net_sales",
        observed=2000.0,
        expected=1000.0,
        period=Period(start=date(2026, 3, 9), end=date(2026, 3, 10)),
        details={
            "direction": "spike",
            "days": 2,
            "peak_z": 4.0,
            "pct_vs_expected": 100.0,
            "basis": "same_weekday_median",
        },
    )
    out = {i.title_key: i for i in ib.build_insights([drop, spike])}
    d, s = out["insight.unusual_day.drop"], out["insight.unusual_day.spike"]
    assert d.kind == "risk" and s.kind == "observation"
    assert d.params["observed"] == 400.0 and d.params["expected"] == 1000.0 and d.params["pct_vs_expected"] == -60.0
    assert d.params["recommendation_key"] == "recommendation.unusual_day.drop"
    assert d.expected_impact == -600.0 and d.signal_ids == [drop.signal_id]
    assert s.params["start"] == "2026-03-09" and s.params["end"] == "2026-03-10"


@pytest.mark.parametrize("cls", ["star", "plowhorse", "puzzle", "dog", None])
def test_a_declining_product_gets_the_recommendation_of_its_menu_class(cls) -> None:
    sig = _sig(
        "product_decline",
        scope=Scope(branch_id="b1", product_id="p1"),
        metric="qty",
        observed=30.0,
        expected=100.0,
        period=Period(start=date(2026, 2, 1), end=date(2026, 2, 28)),
        details={"pct_change": -70.0, "menu_class": cls, "menu_class_before": cls, "window_days": 28},
    )
    (ins,) = ib.build_insights([sig])
    assert ins.kind == "risk" and ins.title_key == "insight.product_declining"
    assert ins.params["recommendation_key"] == f"recommendation.product_declining.{cls or 'unknown'}"
    assert ins.params["units_now"] == 30.0 and ins.params["units_before"] == 100.0 and ins.params["pct_change"] == -70.0
    assert ins.scope.product_id == "p1"


def test_a_menu_class_change_is_an_observation() -> None:
    sig = _sig(
        "product_class_change",
        scope=Scope(branch_id="b1", product_id="p1"),
        metric="qty",
        observed=30.0,
        expected=100.0,
        details={"from": "star", "to": "puzzle", "window_days": 28},
    )
    (ins,) = ib.build_insights([sig])
    assert ins.kind == "observation" and ins.title_key == "insight.menu_class_change"
    assert ins.params["from_class"] == "star" and ins.params["to_class"] == "puzzle"
    assert ins.params["recommendation_key"] == "recommendation.menu_class.puzzle"


def test_every_key_has_arabic_and_english_text_with_the_params_it_uses() -> None:
    """Every title and recommendation key the rules can emit is in the catalog in both languages, and its
    placeholders are params the insight carries (the frontend renders them; numbers are never retyped)."""
    emitted = ib.EMITTED_KEYS
    assert emitted and set(emitted) <= set(i18n.MESSAGES)
    for key, params in emitted.items():
        for lang in ("ar", "en"):
            text = i18n.MESSAGES[key][lang]
            names = {f for _, f, _, _ in string.Formatter().parse(text) if f}
            assert names <= set(params), (key, lang, names - set(params))
            assert text.strip()
        assert any("؀" <= ch <= "ۿ" for ch in i18n.MESSAGES[key]["ar"])  # Arabic script


def test_render_fills_the_numbers_from_params() -> None:
    sig = _sig(
        "unusual_day",
        metric="net_sales",
        observed=400.0,
        expected=1000.0,
        details={"direction": "drop", "days": 1, "peak_z": -6.1, "pct_vs_expected": -60.0, "basis": "forecast"},
    )
    (ins,) = ib.build_insights([sig])
    en, ar = i18n.render(ins.title_key, ins.params, "en"), i18n.render(ins.title_key, ins.params, "ar")
    assert "b1" in en and "60" in en and "b1" in ar and "60" in ar


# ---------------------------------------------------------------- step 5: under budget (switch, off)
def _budget_ctx(snapshot, budgets: pd.DataFrame | None):
    import copy

    from engines.base import RunContext

    snap = copy.copy(snapshot)
    snap.tables = {**snapshot.tables, **({"budgets": budgets} if budgets is not None else {})}
    return RunContext(run_id="r", snapshot=snap, outputs={})


def test_under_budget_is_off_by_default(snapshot) -> None:
    assert ib.BUDGET_ENABLED is False
    budgets = pd.DataFrame({"month": ["2024-02"], "branch_id": ["B1"], "net_sales_budget": [10**9]})
    assert ib.budget_insights(_budget_ctx(snapshot, budgets)) == []


def test_under_budget_rule_behind_its_switch(snapshot, monkeypatch) -> None:
    from data.marts import Marts

    monkeypatch.setattr(ib, "BUDGET_ENABLED", True)
    month = Marts(snapshot).branch_month
    whole = month[month["is_complete_month"]]
    row = whole[whole["branch_id"] == whole["branch_id"].iloc[0]].sort_values("month").iloc[-1]  # its latest month
    budgets = pd.DataFrame(
        {
            "month": [row["month"], row["month"]],
            "branch_id": [row["branch_id"], "nope"],
            "net_sales_budget": [row["net_sales"] * 1.25, 1.0],
        }
    )
    (ins,) = ib.budget_insights(_budget_ctx(snapshot, budgets))
    assert ins.kind == "risk" and ins.title_key == "insight.branch_under_budget"
    assert ins.params["branch_id"] == str(row["branch_id"]) and ins.params["pct_vs_budget"] == pytest.approx(-20.0)
    assert ins.params["recommendation_key"] == "recommendation.branch_under_budget"
    assert ib.budget_insights(_budget_ctx(snapshot, None)) == []  # no budgets dataset: nothing, no error


# ---------------------------------------------------------------- end to end: engines -> signal store -> insights
def test_planted_events_become_published_insights(tmp_path) -> None:
    from connect.orchestrator import Orchestrator
    from connect.signal_store import SignalStore
    from engines.anomaly.engine import AnomalyEngine
    from engines.metrics.engine import MetricsEngine
    from engines.product_performance.engine import ProductPerformanceEngine
    from tests.test_anomaly import _snapshot

    snap = _snapshot()

    class Spy:
        posted: dict[str, list] = {}

        def post_result(self, kind, body):
            self.posted.setdefault(kind, []).append(body)

    spy = Spy()
    engines = [MetricsEngine(), AnomalyEngine(), ProductPerformanceEngine(), ib.InsightBuilder()]
    store = SignalStore(tmp_path / "signals.db", tenant_id=snap.tenant_id)
    report = Orchestrator(engines, store, publisher=spy).run(snap, publish=True)
    assert report.status["insight_builder"] == "completed", report.warnings
    (doc,) = spy.posted["insights"]
    keys = [i["title_key"] for i in doc["items"]]
    assert keys.count("insight.unusual_day.drop") + keys.count("insight.unusual_day.spike") >= 7
    assert "alerts" not in spy.posted and "products" not in spy.posted


# ---------------------------------------------------------------- menu class labels, not codes (review of 0e7b6f3)
@pytest.mark.parametrize("code", ["star", "plowhorse", "puzzle", "dog"])
def test_every_menu_class_has_an_arabic_and_english_label(code) -> None:
    label = i18n.MESSAGES[f"menu_class.{code}"]
    assert any("؀" <= ch <= "ۿ" for ch in label["ar"]) and label["en"].strip()


def test_a_class_change_renders_the_class_labels_not_the_codes() -> None:
    sig = _sig(
        "product_class_change",
        scope=Scope(branch_id="b1", product_id="p1"),
        metric="qty",
        observed=30.0,
        expected=100.0,
        details={"from": "star", "to": "plowhorse", "window_days": 28},
    )
    (ins,) = ib.build_insights([sig])
    assert ins.params["from_class"] == "star"  # params keep the code; the text shows the label
    ar, en = i18n.render(ins.title_key, ins.params, "ar"), i18n.render(ins.title_key, ins.params, "en")
    assert i18n.MESSAGES["menu_class.star"]["ar"] in ar and i18n.MESSAGES["menu_class.plowhorse"]["ar"] in ar
    assert not any(code in ar for code in ("star", "plowhorse", "puzzle", "dog"))
    assert "Star" in en and "Plowhorse" in en
