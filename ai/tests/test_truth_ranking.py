"""What the weekly summary, the assessment and the recommendations put first (docs/plans/AI_FULL_CHECK.md W1, W2, R1,
R2): the biggest loss, every branch with a critical alert counted, and what runs out before a menu idea."""

from __future__ import annotations

import pytest

from engines.base import EngineOutput
from engines.recommendations.engine import RecommendationsEngine
from engines.strategic_assessment.engine import StrategicAssessmentEngine
from engines.weekly_summary.engine import WeeklySummaryEngine
from tests.mini_tenant import build, ctx, flat


def _doc(alerts: list[tuple[str, str, float | None]], branches: list[str] | None = None) -> EngineOutput:
    """A published alerts document: (branch, severity, money) per alert, everything else checked and fine."""
    rows = [{"alert_id": f"a{k}", "branch_id": b, "type": "sales_drop" if (m or 0) < 0 else "food_cost_pct_high",
             "severity": s, "impact_estimate": m, "params": {}, "title_key": "alert.title.sales_drop"}
            for k, (b, s, m) in enumerate(alerts)]  # fmt: skip
    cover = [{"branch_id": b, "status": "alerts_found", "types_evaluated": [], "types_not_evaluated": []}
             for b in branches or sorted({a[0] for a in alerts})]  # fmt: skip
    return EngineOutput(result={"run": {"run_id": "a"}, "items": rows, "branch_coverage": cover, "currency": "SAR"})


def test_the_biggest_loss_is_the_most_important_alert() -> None:
    """Three high alerts: 9,000 of sales lost, 120 of cost over the limit, and one without an estimate."""
    snap = build({"A": flat(20)})
    doc = _doc([("A", "high", 120.0), ("A", "high", None), ("A", "high", -9000.0), ("A", "medium", -50000.0)])
    for engine in (WeeklySummaryEngine(), StrategicAssessmentEngine()):
        out = engine.run(ctx(snap, alerts=doc))
        assert out.result is not None
        for scope in out.result["scopes"]:
            lines = scope["lines"] if "lines" in scope else scope["sections"][0]["lines"]
            top = next(x for x in lines if x["kind"] == "top_alert")
            assert (top["refs"], top["params"]["impact"]) == (["a2"], -9000.0), engine.name


def test_every_branch_with_a_critical_alert_is_counted() -> None:
    names = [f"B{k}" for k in range(8)]
    out = WeeklySummaryEngine().run(ctx(build({"B0": flat(20)}), alerts=_doc([(b, "high", -10.0) for b in names])))
    assert out.result is not None
    line = next(x for x in out.result["scopes"][-1]["lines"] if x["kind"] == "attention_branches")
    assert line["params"]["count"] == 8 and line["refs"] == names[:5]  # all counted, five named


@pytest.fixture
def cards(monkeypatch):
    monkeypatch.setenv("BE_RECOMMENDATIONS", "1")

    def go(**docs):
        out = RecommendationsEngine().run(ctx(build({"A": flat(20)}), **docs))
        assert out.result is not None
        return out.result["items"]

    return go


def test_the_biggest_loss_is_the_first_card(cards) -> None:
    """0.9 x 9,000 lost, 0.7 x 1,000 lost, 0.9 x 120 over the limit; then the alert without an estimate."""
    got = cards(
        alerts=_doc([("A", "high", 120.0), ("A", "high", None), ("A", "medium", -1000.0), ("A", "high", -9000.0)])
    )
    assert [(c["source_ref"], c["impact"], c["score"]) for c in got] == [
        ("a3", -9000.0, 8100.0), ("a2", -1000.0, 700.0), ("a0", 120.0, 108.0), ("a1", None, 0.0)]  # fmt: skip


def test_a_big_loss_is_never_cut_by_small_ones(cards) -> None:
    got = cards(alerts=_doc([("A", "high", 100.0 + k) for k in range(60)] + [("A", "high", -9000.0)]))
    assert (len(got), got[0]["source_ref"]) == (50, "a60")


def test_orders_to_place_are_not_buried_by_menu_ideas(cards) -> None:
    """200 menu ideas, three items to reorder and one hour short of staff, all with the same confidence."""
    menu = EngineOutput(result={"scopes": [{"scope": "branch", "branch_id": "A", "items": [
        {"product_id": f"P{k}", "name": "x", "menu_class": "dog", "margin_pct": 1.0, "popularity_share": 1.0}
        for k in range(200)]}]})  # fmt: skip
    stock = EngineOutput(result={"items": [{"status": "reorder_now", "suggested_qty": 5.0, "branch_id": "A",
        "item_id": f"i{k}",
                                            "unit": "kg", "days_of_cover": 2.0,
                                            "params": {}} for k in range(3)]})  # fmt: skip
    peak = EngineOutput(result={"scopes": [{"scope": "branch", "branch_id": "A", "staffing": {
        "status": "suggested", "add_staff": 1, "peak_hour": 12, "staff_needed": 3}}]})  # fmt: skip
    got = cards(menu_engineering=menu, inventory=stock, peak_hours=peak)
    assert sorted(c["kind"] for c in got[:4]) == ["staffing", "stock", "stock", "stock"]
    assert {c["kind"] for c in got[4:]} == {"menu"} and len(got) == 50
