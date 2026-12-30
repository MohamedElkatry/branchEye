"""Recommendations (C-071). Ranked action cards from other engines' results: numbers copied, never recomputed."""

from __future__ import annotations

import pytest

from contracts.planned_results import RecommendationsResult
from engines.base import EngineOutput, RunContext
from engines.recommendations import engine as rec
from tests import test_alerts as t


@pytest.fixture(scope="module")
def snap():
    return t._snap(None, days=60)


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setenv("BE_RECOMMENDATIONS", "1")


def _alert(aid: str, sev: str, impact: float | None, state: str = "active", mon: str = "ok") -> dict:
    return {"alert_id": aid, "type": "sales_drop", "severity": sev, "branch_id": "B1", "impact_estimate": impact,
            "params": {"pct": -20.0}, "state": state, "monitoring_status": mon}  # fmt: skip


def _run(snap, **docs):
    outputs = {k: EngineOutput(result=v) for k, v in docs.items()}
    return rec.RecommendationsEngine().run(RunContext(run_id="r", snapshot=snap, outputs=outputs))


def test_off_by_default(snap, monkeypatch) -> None:
    monkeypatch.delenv("BE_RECOMMENDATIONS", raising=False)
    assert _run(snap).status == "skipped"


def test_money_cards_rank_by_impact_times_confidence_then_the_rest_by_confidence(snap, on) -> None:
    alerts = {"items": [_alert("a1", "medium", 1000.0), _alert("a2", "high", 900.0), _alert("a3", "low", None),
                        _alert("gone", "high", 99999.0, state="resolved"),
                        _alert("blind", "high", 99999.0, mon="monitoring_unavailable")]}  # fmt: skip
    inventory = {"items": [{"branch_id": "B1", "item_id": "milk", "status": "stockout_risk", "suggested_qty": 30.0,
                            "unit": "L", "days_of_cover": 1.0, "params": {}}]}  # fmt: skip
    res = RecommendationsResult.model_validate(_run(snap, alerts=alerts, inventory=inventory).result)
    refs = [c.source_ref for c in res.items]
    assert refs[:2] == ["a2", "a1"]  # 900 x 0.9 = 810 > 1000 x 0.7 = 700
    assert "gone" not in refs and "blind" not in refs
    assert refs[2:] == ["milk", "a3"]  # no money impact: by confidence (0.8, then 0.5)
    assert [c.rank for c in res.items] == [1, 2, 3, 4]
    a2 = res.items[0]
    assert a2.impact == 900.0 and a2.impact_unit == "money" and a2.score == pytest.approx(810.0)
    assert a2.params["pct"] == -20.0  # copied from the alert
    stock = res.items[2]
    assert stock.impact == 30.0 and stock.impact_unit == "count" and stock.score == 0.0
    assert res.sources_used == ["alerts", "inventory"]
    assert res.sources_missing == ["menu_engineering", "peak_hours", "labour"]


def test_menu_staffing_and_labour_rules_and_no_duplicates(snap, on) -> None:
    menu = {"scopes": [{"scope": "branch", "branch_id": "B1", "items": [
        {"product_id": "P1", "menu_class": "dog"}, {"product_id": "P2", "menu_class": "puzzle"},
        {"product_id": "P3", "menu_class": "star"}, {"product_id": "P1", "menu_class": "dog"}]},
        {"scope": "network", "items": [{"product_id": "P9", "menu_class": "dog"}]}]}  # fmt: skip
    peak = {
        "scopes": [
            {
                "scope": "branch",
                "branch_id": "B1",
                "staffing": {"status": "suggested", "add_staff": 2, "peak_hour": 13, "staff_needed": 5},
            }
        ]
    }
    labour = {"branches": [{"branch_id": "B1", "status": "available", "days": [{"understaffed_hours": 2},
                                                                              {"understaffed_hours": 1}]},
                           {"branch_id": "B2", "status": "no_labour_data", "days": []}]}  # fmt: skip
    res = RecommendationsResult.model_validate(_run(snap, menu_engineering=menu, peak_hours=peak, labour=labour).result)
    keys = sorted((c.kind, c.text_key, c.source_ref) for c in res.items)
    assert keys == [("labour", "rec.labour.understaffed", "labour:B1"), ("menu", "rec.menu.promote", "P2"),
                    ("menu", "rec.menu.review", "P1"), ("staffing", "rec.staffing.add", "peak:13")]  # fmt: skip
    labour_card = next(c for c in res.items if c.kind == "labour")
    assert labour_card.impact == 3.0 and labour_card.params == {"hours": 3, "days": 2}


def test_no_source_gives_no_card_and_says_what_is_missing(snap, on) -> None:
    res = RecommendationsResult.model_validate(_run(snap).result)
    assert res.items == [] and res.sources_missing == list(rec.SOURCES)
