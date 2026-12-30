"""P1-1 (C-055): one envelope, no mixing of snapshots or periods, monotonic publishing. SYNTHETIC data."""

from __future__ import annotations

import copy
from dataclasses import replace
from datetime import date

import pytest
from fastapi.testclient import TestClient

from connect.insight_builder import InsightBuilder
from connect.orchestrator import Orchestrator
from connect.signal_store import SignalStore
from contracts.common import Period, Scope
from contracts.results import EngineRun
from contracts.signals import Signal
from engines.alerts import engine as al
from engines.anomaly.engine import AnomalyEngine
from engines.base import EngineOutput, RunContext
from engines.metrics.engine import MetricsEngine
from engines.registry import all_engines
from engines.strategic_assessment import engine as sa
from engines.weekly_summary import engine as ws
from mock_dotnet.main import app as mock_app
from tests import test_alerts as t
from tests.test_anomaly import _snapshot as planted_snapshot
from tests.test_engine_blockers_lifecycle import DROP, Reader
from tests.test_engine_blockers_lifecycle import _run as lifecycle_run


class Pub:
    def __init__(self) -> None:
        self.posted: list[tuple[str, dict]] = []

    def post_result(self, kind: str, payload: dict) -> None:
        self.posted.append((kind, payload))


@pytest.fixture(scope="module")
def run_all():
    pub = Pub()
    snap = planted_snapshot(DROP)
    report = Orchestrator(all_engines(), publisher=pub, signal_store=SignalStore()).run(snap, publish=True)  # type: ignore[arg-type]
    return snap, report, dict(pub.posted) | {f"{k}#{i}": v for i, (k, v) in enumerate(pub.posted)}


# ---------------------------------------------------------------- the envelope
def test_every_published_result_carries_the_same_envelope(run_all) -> None:
    snap, report, posted = run_all
    docs = [v for k, v in posted.items() if "#" in k]
    assert len(docs) >= 12
    for doc in docs:
        run = EngineRun.model_validate(doc["run"])
        assert run.tenant_id == snap.tenant_id and run.input_snapshot_id == snap.snapshot_id
        assert run.run_id == report.run_id or run.run_id.startswith("run_")
        assert run.engine_name and run.engine_version and run.status == "completed" and run.created_at
        assert run.data_as_of == snap.window[1] and run.period is not None and run.period.end == snap.window[1]
        assert run.contract_version, f"{run.engine_name}: no contract version"
        assert isinstance(run.result_version, int) and run.result_version > 0
        assert run.coverage is not None and run.coverage.status in ("complete", "partial")
        assert len(run.input_result_ids) == len(run.inputs)


def test_consumers_name_the_results_they_were_built_from(run_all) -> None:
    _, report, posted = run_all
    weekly = EngineRun.model_validate(posted["weekly-summaries"]["run"])
    kinds = {r.kind for r in weekly.inputs}
    assert {"alerts", "root-causes", "action-plans"} <= kinds
    assert all(
        r.input_snapshot_id == weekly.input_snapshot_id and r.data_as_of == weekly.data_as_of for r in weekly.inputs
    )
    assert f"alerts:{report.run_id}" in weekly.input_result_ids
    assert posted["weekly-summaries"]["sources"][0]["data_as_of"] is not None  # each source shows its own date
    rc = EngineRun.model_validate(posted["root-causes"]["run"])
    assert any(r.kind == "alerts" for r in rc.inputs)


def test_an_input_that_is_not_available_is_in_the_coverage(run_all) -> None:
    _, _, posted = run_all
    strategic = EngineRun.model_validate(posted["strategic-assessments"]["run"])
    assert strategic.coverage.status == "partial"
    assert any(m.kind == "reconciliation" for m in strategic.coverage.inputs_missing)  # no ERP data in the mock


def test_the_result_version_orders_runs_of_one_scope() -> None:
    snap = planted_snapshot([])
    first = EngineRun(run_id="a", tenant_id="x", engine_name="e", engine_version="1", input_snapshot_id="s")
    from connect.envelope import result_version

    later = copy.deepcopy(first).created_at.replace(microsecond=first.created_at.microsecond)
    assert result_version(first.created_at.isoformat()) == result_version(later.isoformat())
    assert result_version("2026-12-26T10:00:00.000001Z") > result_version("2026-12-26T10:00:00Z")
    assert snap  # the fixture builds


# ---------------------------------------------------------------- never combine snapshots or periods
def _outputs(snap):
    ctx = RunContext(run_id="r", snapshot=snap, outputs={})
    out = {"metrics": EngineOutput(), "forecast": EngineOutput(data={"accuracy": {}})}
    out["anomaly"] = AnomalyEngine().run(ctx)
    out["alerts"] = al.AlertsEngine().run(RunContext(run_id="r", snapshot=snap, outputs=dict(out)))
    return out


def test_an_input_from_another_snapshot_is_rejected_and_named() -> None:
    snap = planted_snapshot(DROP)
    outputs = _outputs(snap)
    other = copy.deepcopy(outputs["alerts"].result)
    other["run"]["input_snapshot_id"] = "an-older-snapshot"
    ctx = RunContext(run_id="r", snapshot=snap, outputs={**outputs, "alerts": replace(outputs["alerts"], result=other)})
    assert ctx.upstream("alerts") is None and ctx.rejected["alerts"] == "other_snapshot"
    assert ws.WeeklySummaryEngine().run(ctx).status == "skipped"  # alerts are its hard input


def test_root_causes_and_action_plans_refuse_alerts_of_another_snapshot_or_day() -> None:
    from engines.action_plans.engine import ActionPlanEngine
    from engines.root_cause.engine import RootCauseEngine

    snap = planted_snapshot(DROP)
    outputs = _outputs(snap)
    for field, value, reason in (("input_snapshot_id", "an-older-snapshot", "other_snapshot"),
                                 ("data_as_of", "2024-01-01", "other_period")):  # fmt: skip
        foreign = copy.deepcopy(outputs["alerts"].result)
        foreign["run"][field] = value
        ctx = RunContext(
            run_id="r", snapshot=snap, outputs={**outputs, "alerts": replace(outputs["alerts"], result=foreign)}
        )
        for engine in (RootCauseEngine(), ActionPlanEngine()):
            assert engine.run(ctx).status == "skipped"
        assert ctx.rejected["alerts"] == reason


def test_an_input_for_another_data_day_is_rejected_in_best_available_mode_and_listed() -> None:
    snap = planted_snapshot(DROP)
    outputs = _outputs(snap)
    menu = EngineOutput(result={"run": {"run_id": "m", "input_snapshot_id": snap.snapshot_id,
                                        "data_as_of": "2024-01-01",
                                        "engine_version": "9"}, "scopes": []})  # fmt: skip
    ctx = RunContext(run_id="r", snapshot=snap, outputs={**outputs, "menu_engineering": menu})
    res = ws.WeeklySummaryEngine().run(ctx).result
    assert {m["kind"]: m["reason"] for m in res["sources_missing"]}["menu-engineering"] == "other_period"
    assert "menu-engineering" not in {s["kind"] for s in res["sources"]} and res["completeness"] == "partial"
    sres = sa.StrategicAssessmentEngine().run(ctx).result
    assert {m["kind"]: m["reason"] for m in sres["sources_missing"]}["menu-engineering"] == "other_period"


def test_insights_do_not_reuse_signals_from_earlier_runs() -> None:
    snap = planted_snapshot(DROP)
    store = SignalStore()
    tenant = snap.tenant_id
    day = snap.window[1]

    def sig(snapshot_id: str, engine: str, branch: str) -> Signal:
        return Signal(type="unusual_day", engine=engine, engine_version="1", tenant_id=tenant,
                      scope=Scope(branch_id=branch), period=Period(start=day, end=day), metric="net_sales",
                      observed=1.0, expected=2.0, severity="high", input_snapshot_id=snapshot_id,
                      details={"direction": "drop", "days": 1, "pct_vs_expected": -50.0})  # fmt: skip

    store.replace(tenant, "anomaly", snap.window, [sig(snap.snapshot_id, "anomaly", "now")])
    store.replace(tenant, "root_cause", snap.window, [sig("an-older-snapshot", "root_cause", "old")])
    store.replace(tenant, "labour", snap.window, [sig(snap.snapshot_id, "labour", "not-run")])
    outputs = {"anomaly": EngineOutput(), "root_cause": EngineOutput()}  # labour did not run in this run
    ctx = RunContext(run_id="r", snapshot=snap, outputs=outputs, signal_store=store)
    seen = {
        s.scope.branch_id
        for s in store.query(tenant)
        if s.input_snapshot_id == snap.snapshot_id and ctx.upstream(s.engine)
    }
    assert seen == {"now"}  # the filter InsightBuilder applies: this snapshot, engines that completed now
    out = InsightBuilder().run(ctx)
    assert out.status == "completed"
    assert not any(i["scope"]["branch_id"] in ("old", "not-run") for i in out.result["items"])


# ---------------------------------------------------------------- monotonic publishing, duplicates, two tenants
@pytest.fixture()
def http():
    from mock_dotnet import main as mock

    mock._RESULTS.clear()
    mock._RESULT_KEYS.clear()
    return TestClient(mock_app)


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _result(tenant: str, as_of: str, version: int, alerts: list[str]) -> dict:
    return {"run": {"run_id": f"run_{version}", "tenant_id": tenant, "data_as_of": as_of, "result_version": version},
            "items": [{"alert_id": a, "branch_id": "RUH-01", "severity": "high", "type": "sales_drop", "notify": True}
                      for a in alerts]}  # fmt: skip


def test_an_older_result_never_replaces_a_newer_one(http) -> None:
    newer = _result("demo-coffee-chain", "2024-08-29", 200, ["a"])
    assert http.post("/ai/results/alerts", json=newer, headers=_auth("test-token")).status_code == 200
    older_run = _result("demo-coffee-chain", "2024-08-29", 100, ["b"])  # a slow retry of an earlier run
    r = http.post("/ai/results/alerts", json=older_run, headers=_auth("test-token"))
    assert r.status_code == 409 and r.json()["detail"]["error"] == "older_result"
    older_day = _result("demo-coffee-chain", "2024-08-20", 900, ["c"])  # an earlier data day wins over a later version
    assert http.post("/ai/results/alerts", json=older_day, headers=_auth("test-token")).status_code == 409
    got = http.get("/ai/results/alerts", headers=_auth("test-token")).json()["items"]
    assert [d["run"]["run_id"] for d in got] == ["run_200"]
    later = _result("demo-coffee-chain", "2024-08-30", 300, ["d"])
    assert http.post("/ai/results/alerts", json=later, headers=_auth("test-token")).status_code == 200


def test_a_duplicate_result_is_answered_and_stored_once(http) -> None:
    doc = _result("demo-coffee-chain", "2024-08-29", 200, ["a"])
    h = {**_auth("test-token"), "Idempotency-Key": "k1"}
    assert http.post("/ai/results/alerts", json=doc, headers=h).json()["stored"] is True
    again = http.post("/ai/results/alerts", json=doc, headers=h).json()
    assert again["stored"] is False and again["duplicate"] is True
    assert len(http.get("/ai/results/alerts", headers=_auth("test-token")).json()["items"]) == 1


def test_two_tenants_with_the_same_branch_id_never_cross(http) -> None:
    a = _result("demo-coffee-chain", "2024-08-29", 200, ["same-id"])
    b = _result("demo-multi-pos", "2024-08-20", 50, ["same-id"])  # older, but another tenant: not compared with a
    h = {"Idempotency-Key": "same-key"}
    assert http.post("/ai/results/alerts", json=a, headers={**_auth("test-token"), **h}).status_code == 200
    assert http.post("/ai/results/alerts", json=b, headers={**_auth("multi-pos-token"), **h}).status_code == 200
    assert http.post("/ai/results/alerts", json=b, headers=_auth("test-token")).status_code == 403  # not its tenant
    mine = http.get("/ai/results/alerts", headers=_auth("test-token")).json()["items"]
    theirs = http.get("/ai/results/alerts", headers=_auth("multi-pos-token")).json()["items"]
    assert [d["run"]["tenant_id"] for d in mine] == ["demo-coffee-chain"]
    assert [d["run"]["tenant_id"] for d in theirs] == ["demo-multi-pos"]
    assert [d["run"]["run_id"] for d in theirs] == ["run_50"]
    one = http.get("/ai/results/alerts", params={"branch_id": "RUH-01"}, headers=_auth("test-token")).json()["items"]
    assert [d["run"]["tenant_id"] for d in one] == ["demo-coffee-chain"]


def test_the_lifecycle_never_reads_another_tenants_history() -> None:
    snap = planted_snapshot(DROP)
    mine = Reader()
    lifecycle_run(snap, mine, 1)  # builds a document for this tenant
    foreign = copy.deepcopy(mine.docs[-1])
    foreign["run"]["tenant_id"] = "someone-else"  # the same branch id and alert ids, another tenant
    other = Reader()
    other.docs.append(foreign)
    res = lifecycle_run(snap, other, 2)
    drop = next(a for a in res.items if a.type == "sales_drop")
    assert drop.state == "new" and [x.state for x in drop.state_history] == ["new"]


def test_the_orchestrator_stamps_even_an_engine_that_forgot(monkeypatch) -> None:
    pub = Pub()
    snap = t._snap(None, days=60)
    Orchestrator([MetricsEngine()], publisher=pub).run(snap, publish=True)  # type: ignore[arg-type]
    run = pub.posted[0][1]["run"]
    assert run["data_as_of"] == snap.window[1].isoformat() and run["contract_version"] and run["result_version"]
    assert date.fromisoformat(run["period"]["end"]) == snap.window[1]


def test_the_result_version_is_strictly_increasing_in_a_process_even_for_one_timestamp_or_a_clock_step_back() -> None:
    """C-055: two results stamped in the same microsecond, or after the clock stepped back (NTP), still order."""
    from connect.envelope import next_result_version

    same = [next_result_version("2026-12-26T10:00:00Z") for _ in range(3)]
    assert same[0] < same[1] < same[2]
    back = next_result_version("2026-12-26T09:59:59Z")  # the clock stepped back one second
    assert back > same[2]
