"""P0-1 (C-052): absence of a result is never an all-clear. SYNTHETIC data (the multi-POS mock)."""

from __future__ import annotations

from dataclasses import replace

import pytest

from contracts.results import AlertsResult, StrategicAssessmentResult, WeeklySummaryResult
from engines.alerts import engine as al
from engines.anomaly.engine import AnomalyEngine
from engines.base import EngineOutput, RunContext
from engines.menu_engineering.engine import MenuEngineeringEngine
from engines.product_performance.engine import ProductPerformanceEngine
from engines.strategic_assessment import engine as sa
from engines.weekly_summary import engine as ws
from tests.test_anomaly import _snapshot as planted_snapshot

QUIET: list = []  # no planted events: nothing to alert about


def _done(**data) -> EngineOutput:
    return EngineOutput(status="completed", data=data)


def _upstream(snap, drift: bool = True, anomaly: bool = True) -> dict[str, EngineOutput]:
    ctx = RunContext(run_id="r", snapshot=snap, outputs={})
    out: dict[str, EngineOutput] = {"metrics": _done()}
    if anomaly:
        out["anomaly"] = AnomalyEngine().run(ctx)
    out["product_performance"] = ProductPerformanceEngine().run(RunContext(run_id="r", snapshot=snap, outputs={}))
    if drift:
        out["forecast"] = _done(accuracy={"scored": True})
    return out


def _alerts(snap, **kw) -> EngineOutput:
    outputs = _upstream(snap, **kw)
    out = al.AlertsEngine().run(RunContext(run_id="r", snapshot=snap, outputs=dict(outputs)))
    outputs["alerts"] = out
    return out


def _cov(out: EngineOutput) -> dict:
    return {c.branch_id: c for c in AlertsResult.model_validate(out.result).branch_coverage}


def _composites(snap, alerts_out, extra=(), skip=()):
    outputs = {"alerts": alerts_out}
    for name, eng in (("menu_engineering", MenuEngineeringEngine()),):
        outputs[name] = eng.run(RunContext(run_id="r", snapshot=snap, outputs=dict(outputs)))
    outputs["forecast_screen"] = _done()  # replaced below by a published-like document
    outputs["forecast_screen"].result = {
        "run": {"run_id": "r"},
        "scopes": [{"scope": "branch", "branch_id": b, "next_7_net_sales": 100.0} for b in _cov(alerts_out)]
        + [{"scope": "network", "branch_id": None, "next_7_net_sales": 300.0}],
    }
    for name in skip:
        outputs.pop(name, None)
    outputs.update(dict(extra))
    ctx = RunContext(run_id="r", snapshot=snap, outputs=dict(outputs))
    weekly = ws.WeeklySummaryEngine().run(ctx)
    strategic = sa.StrategicAssessmentEngine().run(ctx)
    return (WeeklySummaryResult.model_validate(weekly.result),
            StrategicAssessmentResult.model_validate(strategic.result))  # fmt: skip


@pytest.fixture(scope="module")
def snap():
    return planted_snapshot(QUIET)


def _kinds(scope) -> list[str]:
    return [x.kind for x in scope.lines]


def test_every_type_evaluated_and_nothing_found_is_no_alerts(snap) -> None:
    out = _alerts(snap)
    cov = _cov(out)
    assert cov and all(c.status == "no_alerts" and not c.types_not_evaluated for c in cov.values())
    weekly, _ = _composites(snap, out)
    assert all(s.alerts_status == "no_alerts" and "no_alerts" in _kinds(s) for s in weekly.scopes)


def test_forecast_drift_not_evaluated_is_partial_never_no_alerts(snap) -> None:
    out = _alerts(snap, drift=False)
    result = AlertsResult.model_validate(out.result)
    assert [(t.type, t.reason) for t in result.types_not_evaluated] == [("forecast_drift", "source_not_run")]
    assert {c.status for c in result.branch_coverage} == {"partial"}
    weekly, strategic = _composites(snap, out)
    for s in weekly.scopes:
        assert "no_alerts" not in _kinds(s) and "alerts_partial" in _kinds(s)
        assert s.alerts_status == "partial"
    assert weekly.completeness == "partial"
    assert all(s.headline != "steady" for s in strategic.scopes) and strategic.completeness == "partial"


def test_an_input_engine_that_failed_leaves_its_types_unchecked(snap) -> None:
    out = _alerts(snap, anomaly=False)  # the anomaly engine did not complete
    types = {t.type for t in AlertsResult.model_validate(out.result).types_not_evaluated}
    assert types == {"sales_drop", "sales_spike"}
    weekly, strategic = _composites(snap, out)
    assert all("no_alerts" not in _kinds(s) for s in weekly.scopes)
    assert all(s.headline != "steady" for s in strategic.scopes)


def test_pos_vs_erp_missing_is_never_steady(snap) -> None:
    out = _alerts(snap)  # alerts fully evaluated, forecast screen and menu present, reconciliation absent
    _, strategic = _composites(snap, out)
    assert {s.headline for s in strategic.scopes} == {"partial"}
    assert all("reconciliation" in s.inputs_missing for s in strategic.scopes)
    assert strategic.completeness == "partial"
    assert any(m.kind == "reconciliation" for m in strategic.sources_missing)


def test_steady_needs_every_key_input(snap) -> None:
    out = _alerts(snap)
    recon = _done()
    recon.result = {"run": {"run_id": "r"}, "scopes": [
        {"scope": "branch", "branch_id": b, "open_discrepancies": 0} for b in _cov(out)]
        + [{"scope": "network", "branch_id": None, "open_discrepancies": 0}]}  # fmt: skip
    _, strategic = _composites(snap, out, extra=[("reconciliation", recon)])
    assert {s.headline for s in strategic.scopes} == {"steady"}
    assert strategic.completeness == "partial"  # peak hours, supplier prices... are not here: listed, not hidden
    assert {m.kind for m in strategic.sources_missing} >= {"peak-hours", "supplier-prices"}
    _, no_menu = _composites(snap, out, extra=[("reconciliation", recon)], skip=("menu_engineering",))
    assert "steady" not in {s.headline for s in no_menu.scopes}


def test_an_alerts_document_without_coverage_is_not_an_all_clear(snap) -> None:
    out = _alerts(snap)
    legacy = {k: v for k, v in out.result.items() if k not in ("branch_coverage", "types_not_evaluated")}
    weekly, strategic = _composites(snap, replace(out, result=legacy))
    assert all("no_alerts" not in _kinds(s) for s in weekly.scopes)
    assert all(s.headline != "steady" for s in strategic.scopes)


def test_a_missing_input_document_is_listed(snap) -> None:
    out = _alerts(snap)
    weekly, _ = _composites(snap, out, skip=("menu_engineering",))
    assert {m.kind: m.reason for m in weekly.sources_missing}["menu-engineering"] == "not_run"
    assert weekly.completeness == "partial"


def test_a_branch_with_a_pos_outage_is_stale_not_clear() -> None:
    probe = planted_snapshot(QUIET)
    last = probe.tables["sales-lines"].groupby("branch_id")["business_date"].max()
    end = max(last)
    days = sorted(set(probe.tables["sales-lines"]["business_date"]))[-6:]  # the branch sent nothing for 6 days
    broken = planted_snapshot(QUIET, drop_days=[("sq:DXB-07", d) for d in days])
    cov = _cov(_alerts(broken))
    assert end >= days[-1]
    assert cov["sq:DXB-07"].status == "insufficient_data"
    assert {t.reason for t in cov["sq:DXB-07"].types_not_evaluated} == {"stale_data"}
    assert cov["fdx:RUH-01"].status == "no_alerts"
    weekly, _ = _composites(broken, _alerts(broken))
    dxb = next(s for s in weekly.scopes if s.branch_id == "sq:DXB-07")
    assert "no_alerts" not in _kinds(dxb) and "alerts_unknown" in _kinds(dxb)


def test_a_partial_day_does_not_make_the_window_look_complete() -> None:
    probe = planted_snapshot(QUIET)
    days = sorted(set(probe.tables["sales-lines"]["business_date"]))[-3:]
    short = planted_snapshot(QUIET, drop_days=[("fdx:JED-02", d) for d in days[:2]])  # 2 of the 7 days missing
    cov = _cov(_alerts(short))
    assert cov["fdx:JED-02"].status in ("no_alerts", "partial")  # 5 trading days left: still evaluated
    short = planted_snapshot(
        QUIET, drop_days=[("fdx:JED-02", d) for d in sorted(set(probe.tables["sales-lines"]["business_date"]))[-5:-1]]
    )
    assert _cov(_alerts(short))["fdx:JED-02"].status != "no_alerts"  # 4 trading days: not enough to say "none"
