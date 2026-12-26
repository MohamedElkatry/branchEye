"""AI strategic assessment (C-051): built only from published results. SYNTHETIC data (planted events)."""

from __future__ import annotations

from dataclasses import replace

import pytest

from connect import i18n
from contracts.results import StrategicAssessmentResult
from engines.anomaly.engine import AnomalyEngine
from engines.base import RunContext
from engines.menu_engineering.engine import MenuEngineeringEngine
from engines.occasion_plans.engine import OccasionPlanEngine
from engines.peak_hours.engine import PeakHoursEngine
from engines.strategic_assessment import engine as sa
from tests import test_alerts as t
from tests.test_anomaly import _snapshot as planted_snapshot

MARGIN = {"impact_days": 28, "impact_basis": "margin"}
RECENT = [("fdx:RUH-01", "2024-08-24", 2, 0.35), ("fdx:JED-02", "2024-08-26", 1, 2.5),
          ("sq:DXB-07", "2024-08-25", 1, 0.3)]  # fmt: skip


@pytest.fixture(scope="module")
def world():
    snap = planted_snapshot(RECENT)
    anomaly = AnomalyEngine().run(RunContext(run_id="r", snapshot=snap, outputs={}))
    outputs = {"alerts": t._run(snap, {"anomaly": anomaly})}
    for name, eng in (("menu_engineering", MenuEngineeringEngine()), ("peak_hours", PeakHoursEngine()),
                      ("occasion_plans", OccasionPlanEngine())):  # fmt: skip
        outputs[name] = eng.run(RunContext(run_id="r", snapshot=snap, outputs=dict(outputs)))
    return snap, outputs


def _run(snap, outputs, unpublished=()):
    ctx = RunContext(run_id="r", snapshot=snap, outputs=dict(outputs))
    ctx.unpublished.update(unpublished)
    return sa.StrategicAssessmentEngine().run(ctx)


def _lines(scope, section):
    return next(s for s in scope.sections if s.kind == section).lines


def test_sections_per_branch_and_tenant_with_texts_in_both_languages(world) -> None:
    snap, outputs = world
    res = StrategicAssessmentResult.model_validate(_run(snap, outputs).result)
    assert [s.scope for s in res.scopes] == ["branch"] * 3 + ["network"]
    assert {x.kind for x in res.sources} == {"alerts", "menu-engineering", "peak-hours", "occasion-plans"}
    for s in res.scopes:
        assert [x.kind for x in s.sections] == ["attention", "opportunities", "outlook"]
        for sec in s.sections:
            for line in sec.lines:
                assert line.source_kind in {x.kind for x in res.sources}
                for lang in ("en", "ar"):
                    assert i18n.render(line.text_key, line.params, lang)
    alerts = outputs["alerts"].result["items"]
    for s in res.scopes:
        mine = [a for a in alerts if s.branch_id is None or a["branch_id"] == s.branch_id]
        high = any(a["severity"] == "high" for a in mine)
        assert (s.headline == "attention_needed") == high
        peak = next((x for x in _lines(s, "outlook") if x.kind == "peak_hour"), None)
        assert peak is not None  # the mock has hourly orders for every branch
        plans = [i for i in outputs["occasion_plans"].result["items"] if s.branch_id in (None, i["branch_id"])]
        assert bool([x for x in _lines(s, "outlook") if x.kind == "occasion"]) == bool(plans)


def test_numbers_are_copied_from_the_documents(world) -> None:
    snap, outputs = world
    res = StrategicAssessmentResult.model_validate(_run(snap, outputs).result)
    ruh = next(s for s in res.scopes if s.branch_id == "fdx:RUH-01")
    doc = next(s for s in outputs["peak_hours"].result["scopes"] if s["branch_id"] == "fdx:RUH-01")
    peak = next(x for x in _lines(ruh, "outlook") if x.kind == "peak_hour")
    assert peak.params == {"hour": doc["busiest_hour"], "share": doc["busiest_hour_share_pct"]}
    menu = next(s for s in outputs["menu_engineering"].result["scopes"] if s["branch_id"] == "fdx:RUH-01")
    ml = [x for x in _lines(ruh, "opportunities") if x.kind == "menu"]
    assert bool(ml) == bool(menu["by_class"].get("puzzle") or menu["by_class"].get("dog"))


def test_a_result_that_was_not_delivered_is_left_out_and_alerts_only_is_limited(world) -> None:
    snap, outputs = world
    res = StrategicAssessmentResult.model_validate(_run(snap, outputs, {"peak_hours", "occasion_plans"}).result)
    assert {x.kind for x in res.sources} == {"alerts", "menu-engineering"}
    assert not [x for s in res.scopes for sec in s.sections for x in sec.lines if x.kind in ("peak_hour", "occasion")]
    only = {"alerts": outputs["alerts"]}
    calm = StrategicAssessmentResult.model_validate(_run(snap, only).result)
    assert all(s.headline in ("attention_needed", "limited_information") for s in calm.scopes)
    assert _run(snap, outputs, {"alerts"}).status == "skipped"


def _docs(**extra):
    base = {"alerts": {"run": {"run_id": "a"}, "items": [], "currency": "SAR"}}
    return {**base, **extra}


def test_supplier_price_reconciliation_and_price_lines_from_their_documents() -> None:
    docs = _docs(**{
        "supplier-prices": {"window_days": 28, "summary": {"items_with_cheaper_option": 2, "estimated_saving": 120.5}},
        "reconciliation": {"scopes": [{"scope": "network", "branch_id": None, "open_discrepancies": 3,
                                       "variance": -40.0, "oldest_open_days": 6}]},
        "price-elasticity": {"expected_impact": {"status": "on"},
                             "items": [{"branch_id": "b1", "suggestion": {"expected_impact": 100.0, **MARGIN}},
                                       {"branch_id": "b2", "suggestion": {"expected_impact": 50.0, **MARGIN}},
                                       {"branch_id": "b2", "suggestion": None}]},
    })  # fmt: skip
    eng = sa.StrategicAssessmentEngine()
    tenant = eng._scope(None, [], docs)
    assert tenant.headline == "attention_needed"  # an open POS vs ERP difference, no alerts
    rec = next(x for x in _lines(tenant, "attention") if x.kind == "reconciliation")
    assert rec.params == {"open": 3, "variance": -40.0, "currency": "SAR", "oldest_days": 6}
    sup = next(x for x in _lines(tenant, "opportunities") if x.kind == "supplier_saving")
    assert sup.text_key == "assessment.supplier_saving_amount" and sup.params["saving"] == 120.5
    price = next(x for x in _lines(tenant, "opportunities") if x.kind == "price_suggestions")
    assert price.params["count"] == 2 and price.params["impact"] == 150.0
    b2 = eng._scope("b2", [], docs)
    assert next(x for x in _lines(b2, "opportunities") if x.kind == "price_suggestions").params["count"] == 1
    assert not [x for x in _lines(b2, "opportunities") if x.kind == "supplier_saving"]  # suppliers are tenant-wide
    docs["supplier-prices"]["summary"]["estimated_saving"] = None  # no purchase data: the count only
    plain = next(x for x in _lines(eng._scope(None, [], docs), "opportunities") if x.kind == "supplier_saving")
    assert plain.text_key == "assessment.supplier_saving" and "saving" not in plain.params


def test_switch_off(world, monkeypatch) -> None:
    snap, outputs = world
    monkeypatch.setattr(sa, "ENABLED", False)
    assert _run(snap, outputs).status == "skipped"
    assert replace  # keep the import used by sibling suites


def test_money_is_not_added_across_bases() -> None:
    docs = _docs(**{"price-elasticity": {"expected_impact": {"status": "on"}, "items": [
        {"branch_id": "b1", "suggestion": {"expected_impact": 100.0, **MARGIN}},
        {"branch_id": "b1", "suggestion": {"expected_impact": 50.0, "impact_days": 28, "impact_basis": "revenue"}},
    ]}})  # fmt: skip
    line = next(
        x
        for x in _lines(sa.StrategicAssessmentEngine()._scope("b1", [], docs), "opportunities")
        if x.kind == "price_suggestions"
    )
    assert line.text_key == "assessment.price_suggestions_count" and line.params == {"count": 2}
