"""fix/pre-launch-2 (24 Dec 2026): the remaining launch fix-list items, one section per commit. Each test failed
before its fix. SYNTHETIC inputs only: mechanics, never accuracy."""

from __future__ import annotations

from datetime import date
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from connect.insight_builder import InsightBuilder
from contracts.common import Period, Scope
from contracts.results import EngineRun
from contracts.signals import Insight, InsightsResult, Signal


# ---------------------------------------------------------------- 1. insight ids per tenant, InsightsResult (C-023)
def _unusual_day(tenant: str) -> Signal:
    return Signal(
        type="unusual_day",
        engine="anomaly",
        engine_version="0.1.0",
        tenant_id=tenant,
        scope=Scope(branch_id="br1"),  # branch ids are per tenant: two tenants can both have a "br1"
        period=Period(start=date(2026, 3, 2), end=date(2026, 3, 2)),
        observed=500.0,
        expected=1000.0,
        details={"direction": "drop", "days": 1, "pct_vs_expected": -50.0, "basis": "forecast"},
        input_snapshot_id="snap",
    )


class _Store:
    def __init__(self, signals: list[Signal]) -> None:
        self.signals = signals

    def query(self, tenant_id: str, overlaps: object = None) -> list[Signal]:
        return [s for s in self.signals if s.tenant_id == tenant_id]


def _builder_result(tenant: str, signals: list[Signal]) -> dict:
    snapshot = SimpleNamespace(
        tenant_id=tenant, snapshot_id=f"snap-{tenant}", window=(date(2026, 3, 1), date(2026, 3, 31)), tables={}
    )
    # C-055: the builder uses only signals of THIS snapshot written by an engine that completed in this run
    here = [s.model_copy(update={"input_snapshot_id": snapshot.snapshot_id}) for s in signals]
    ctx = SimpleNamespace(
        run_id=f"run-{tenant}", snapshot=snapshot, signal_store=_Store(here), upstream=lambda engine: object()
    )
    out = InsightBuilder().run(ctx)  # type: ignore[arg-type]
    assert out.result is not None
    return out.result


def test_the_same_finding_in_two_tenants_gets_two_insight_ids():
    """The id hashed kind, title, scope and period only: tenant A's and tenant B's "br1 dropped on 2 March" shared
    one id, so .NET's upsert by id could overwrite one tenant's insight with another's."""
    a = _builder_result("tenant-a", [_unusual_day("tenant-a")])["items"]
    b = _builder_result("tenant-b", [_unusual_day("tenant-b")])["items"]
    assert len(a) == len(b) == 1
    assert a[0]["insight_id"] != b[0]["insight_id"]
    assert (a[0]["tenant_id"], b[0]["tenant_id"]) == ("tenant-a", "tenant-b")
    again = _builder_result("tenant-a", [_unusual_day("tenant-a")])["items"]
    assert again[0]["insight_id"] == a[0]["insight_id"]  # still deterministic within a tenant (upsert by id)


def test_the_insights_result_carries_the_run_envelope():
    """It was {"run_id", "items"}: no tenant, engine, version or snapshot, unlike every other result."""
    result = _builder_result("tenant-a", [_unusual_day("tenant-a")])
    parsed = InsightsResult.model_validate(result)
    assert parsed.run.tenant_id == "tenant-a"
    assert (parsed.run.run_id, parsed.run.input_snapshot_id) == ("run-tenant-a", "snap-tenant-a")
    assert (parsed.run.engine_name, parsed.run.engine_version) == ("insight_builder", InsightBuilder.version)
    assert parsed.run.period == Period(start=date(2026, 3, 1), end=date(2026, 3, 31))


def test_an_insight_of_another_tenant_is_refused_in_a_result():
    run = EngineRun(
        run_id="r", tenant_id="tenant-a", engine_name="insight_builder", engine_version="0", input_snapshot_id="s"
    )
    foreign = Insight(
        tenant_id="tenant-b",
        kind="risk",
        title_key="insight.unusual_day.drop",
        scope=Scope(branch_id="br1"),
        period=Period(start=date(2026, 3, 2), end=date(2026, 3, 2)),
        signal_ids=[],
    )
    with pytest.raises(ValidationError, match="another tenant"):
        InsightsResult(run=run, items=[foreign])
    with pytest.raises(ValidationError):  # and an insight without its tenant is not a valid insight any more
        Insight(kind="risk", title_key="k", scope=Scope(), period=foreign.period, signal_ids=[])  # type: ignore[call-arg]


# ---------------------------------------------------------------- 2. anomaly: the served forecast by training cutoff
def _published(cutoff: str, point: float, created_at: str, run_id: str, day: str = "2026-03-10") -> dict:
    return {
        "target": "net_sales",
        "run": {"run_id": run_id, "created_at": created_at},
        "branches": [{"branch_id": "br1", "training_cutoff": cutoff}],
        "points": [{"branch_id": "br1", "date": day, "point": point}],
    }


def test_the_latest_training_cutoff_before_the_day_wins_whatever_the_read_order():
    """The last result read won, so a .NET that returns newest first served the OLDEST forecast as `expected`."""
    import pandas as pd

    from engines.anomaly.engine import served_forecasts

    old = _published("2026-03-01", 100.0, "2026-03-02T02:00:00Z", "run_old")
    new = _published("2026-03-08", 200.0, "2026-03-09T02:00:00Z", "run_new")
    late = _published("2026-03-10", 999.0, "2026-03-11T02:00:00Z", "run_late")  # cutoff on the day: not before it
    key = ("br1", pd.Timestamp("2026-03-10"))
    for order in ([old, new, late], [late, new, old], [new, late, old]):
        assert served_forecasts(order)[key] == 200.0


def test_a_rerun_with_the_same_cutoff_is_decided_by_the_later_run_not_the_order():
    import pandas as pd

    from engines.anomaly.engine import served_forecasts

    first = _published("2026-03-08", 200.0, "2026-03-09T02:00:00Z", "run_a")
    rerun = _published("2026-03-08", 210.0, "2026-03-09T08:00:00+03:00", "run_b")  # 05:00 UTC: later
    key = ("br1", pd.Timestamp("2026-03-10"))
    assert served_forecasts([first, rerun])[key] == served_forecasts([rerun, first])[key] == 210.0


# ---------------------------------------------------------------- 3. asynchronous runs (C-024)
KEY = {"X-Internal-Key": "dev-internal-key"}


@pytest.fixture()
def service_api(tmp_path, monkeypatch, mock_http):
    """The AI service wired to the mock .NET backend, with a fresh run queue."""
    import app.main as service
    from app.runs import RunQueue
    from app.settings import Settings, get_settings
    from clients.dotnet_client import DotNetClient
    from fastapi.testclient import TestClient

    monkeypatch.setattr(service, "RUNS", RunQueue())
    service.app.dependency_overrides[get_settings] = lambda: Settings(cache_dir=str(tmp_path))
    monkeypatch.setattr(
        service,
        "tenant_client",
        lambda s, tenant, token=None: DotNetClient(
            "http://mock", token or s.dotnet_service_token, page_size=20000, http=mock_http, tenant_id=tenant
        ),
    )
    yield TestClient(service.app)
    service.app.dependency_overrides.clear()


def test_a_run_answers_202_at_once_and_its_report_is_read_back_by_run_id(service_api):
    """It answered only when the whole run was done: 192 branches took over 90 minutes, far past any HTTP timeout."""
    from tests.runs_helper import run_and_wait

    r, state = run_and_wait(
        service_api, KEY, {"tenant_id": "demo-coffee-chain", "engines": ["metrics"], "publish": False}
    )
    accepted = r.json()
    assert r.status_code == 202 and accepted["status"] in ("queued", "running", "finished")
    assert (
        r.headers["location"]
        == accepted["status_url"]
        == f"/internal/runs/{accepted['run_id']}?tenant_id=demo-coffee-chain"
    )
    assert state["status"] == "finished" and state["finished_at"] >= state["started_at"] >= state["accepted_at"]
    assert state["result"]["run_id"] == accepted["run_id"]  # the orchestrator ran under the accepted id
    assert state["result"]["outcome"] == "completed" and state["result"]["status"]["metrics"] == "completed"


def test_a_run_is_read_only_with_its_own_tenant_and_the_key(service_api):
    from tests.runs_helper import run_and_wait

    r, _ = run_and_wait(service_api, KEY, {"tenant_id": "demo-coffee-chain", "engines": ["metrics"], "publish": False})
    run_id = r.json()["run_id"]
    assert service_api.get(f"/internal/runs/{run_id}?tenant_id=demo-multi-pos", headers=KEY).status_code == 404
    assert service_api.get("/internal/runs/run_unknown?tenant_id=demo-coffee-chain", headers=KEY).status_code == 404
    assert service_api.get(f"/internal/runs/{run_id}", headers=KEY).status_code == 422  # the tenant is required
    assert service_api.get(f"/internal/runs/{run_id}?tenant_id=demo-coffee-chain").status_code == 401


def test_what_can_be_checked_without_dotnet_is_still_answered_at_once(service_api):
    h = KEY
    assert service_api.post("/internal/runs", headers=h, json={"tenant_id": "../x"}).status_code == 400
    r = service_api.post("/internal/runs", headers=h, json={"tenant_id": "demo-coffee-chain", "engines": ["forcast"]})
    assert r.status_code == 400 and "forcast" in r.json()["detail"]


def test_a_second_run_of_the_same_tenant_is_refused_while_the_first_is_queued_or_running():
    import threading

    from app.runs import RunQueue
    from app.tenancy import TenantBusy

    q, gate = RunQueue(), threading.Event()
    first = q.submit("t1", "run_1", lambda run_id: gate.wait(5) and {"run_id": run_id})
    other = q.submit("t2", "run_2", lambda run_id: {"run_id": run_id})  # another tenant queues behind it
    with pytest.raises(TenantBusy):
        q.submit("t1", "run_3", lambda run_id: {})
    assert q.ahead_of(other) == 1
    gate.set()
    q._executor.shutdown(wait=True)
    assert (first.status, other.status) == ("finished", "finished")
    assert first.result == {"run_id": "run_1"}


def test_a_failed_run_reports_a_code_and_the_queue_goes_on():
    from app.runs import RunFailure, RunQueue

    def boom(run_id: str) -> dict:
        raise RuntimeError("secret detail from deep inside")

    def refused(run_id: str) -> dict:
        raise RunFailure("dotnet_error", 502, ".NET backend: GET /ai/data/capabilities -> 403")

    q = RunQueue()
    a, b, c = q.submit("t1", "r1", boom), q.submit("t2", "r2", refused), q.submit("t3", "r3", lambda r: {"ok": r})
    q._executor.shutdown(wait=True)
    assert a.status == "failed" and a.error is not None and a.error["code"] == "internal_error"
    assert a.error["http_status"] == 500 and "secret" not in a.error["detail"] and "r1" in a.error["detail"]
    assert b.error == {
        "code": "dotnet_error",
        "http_status": 502,
        "detail": ".NET backend: GET /ai/data/capabilities -> 403",
    }
    assert c.status == "finished" and c.result == {"ok": "r3"}


def test_only_the_last_finished_runs_are_remembered():
    from app.runs import RunQueue

    q = RunQueue(keep=2)
    for i in range(4):
        q.submit(f"t{i}", f"r{i}", lambda r: {})
    q._executor.shutdown(wait=True)
    assert [q.get(f"r{i}") is None for i in range(4)] == [True, True, False, False]


# ---------------------------------------------------------------- 4. a tenant with sales and no forecast point (C-025)
def test_a_tenant_whose_branches_are_all_too_young_gets_no_forecast_not_completed():
    """The forecast engine skips itself when no branch can be forecast, and a skip counted as fine: the run said
    "completed" while the tenant got no forecast at all, so .NET had nothing to alert on."""
    from connect.orchestrator import Orchestrator
    from engines.forecast.engine import ForecastEngine
    from engines.metrics.engine import MetricsEngine
    from eval.runtime_scale import synthetic_snapshot

    report = Orchestrator([MetricsEngine(), ForecastEngine()]).run(synthetic_snapshot(branches=2, days=8))
    assert report.status == {"metrics": "completed", "forecast": "skipped"}
    assert report.outcome == "no_forecast" and not report.nothing_to_do


def _engine(name: str, status: str, requires: tuple[str, ...] = ("sales",)):
    from engines.base import Engine, EngineOutput

    class E(Engine):
        def run(self, ctx):  # type: ignore[no-untyped-def]
            if status == "raise":
                raise RuntimeError("boom")
            return EngineOutput(status=status)  # type: ignore[arg-type]

    E.name, E.requires = name, requires
    return E()


@pytest.mark.parametrize(
    ("engines", "outcome"),
    [
        ([("forecast", "skipped", ("appointments",))], "completed"),  # not run: the tenant has no such data
        ([("metrics", "completed", ("sales",))], "completed"),  # forecast not asked for
        ([("forecast", "skipped", ("sales",)), ("metrics", "raise", ("sales",))], "failed"),  # a failure decides
        ([("forecast", "skipped", ("sales",)), ("x", "completed", ("sales",)), ("y", "raise", ("sales",))], "partial"),
        ([("forecast", "skipped", ("sales",))], "no_forecast"),
    ],
)
def test_no_forecast_only_when_the_forecast_ran_and_nothing_failed(engines, outcome):
    from connect.orchestrator import Orchestrator
    from eval.runtime_scale import synthetic_snapshot

    report = Orchestrator([_engine(*e) for e in engines]).run(synthetic_snapshot(branches=1, days=8))
    assert report.outcome == outcome
    assert not report.nothing_to_do or outcome == "completed"  # never "nothing to do" when the forecast is missing


def test_the_api_reports_no_forecast_even_with_the_nothing_to_do_flag(service_api, monkeypatch, tmp_path):
    import app.main as service
    from app.settings import Settings, get_settings
    from tests.runs_helper import run_and_wait

    monkeypatch.setattr(service, "all_engines", lambda: [_engine("forecast", "skipped")])
    service.app.dependency_overrides[get_settings] = lambda: Settings(
        cache_dir=str(tmp_path), outcome_nothing_to_do=True
    )
    _, state = run_and_wait(service_api, KEY, {"tenant_id": "demo-coffee-chain", "publish": False})
    assert state["result"]["outcome"] == "no_forecast"


# ---------------------------------------------------------------- 5. the demo tenant's end-to-end tests run on CI
def test_the_synthetic_stand_in_is_seeded_and_passes_the_quality_gate(tmp_path, monkeypatch):
    """Without the git-ignored demo files about 100 end-to-end tests skipped on CI; tests/conftest.py now serves this
    stand-in through the mock (BE_MOCK_DATA_DIR) when the files are absent."""
    import pandas as pd
    from fastapi.testclient import TestClient

    from clients.dotnet_client import DotNetClient
    from data.snapshot import build_snapshot
    from mock_dotnet.main import app as mock_app
    from tests.synthetic_coffee_chain import write

    a, b = write(tmp_path / "a"), write(tmp_path / "b")
    names = sorted(p.name for p in a.iterdir())
    assert names == sorted(p.name for p in b.iterdir()) and len(names) == 13
    assert all((a / n).read_bytes() == (b / n).read_bytes() for n in names)  # the same files every time
    monkeypatch.setenv("BE_MOCK_DATA_DIR", str(a))  # the path the API takes: the mock's adapter, then the snapshot
    snap = build_snapshot(DotNetClient("http://mock", "test-token", page_size=20000, http=TestClient(mock_app)))
    assert snap.quality.passed, snap.quality.errors
    sales = snap.tables["sales-lines"]
    assert sorted(sales["branch_id"].astype(str).unique()) == ["3", "5", "8"]
    days = pd.to_datetime(sales["business_date"])
    assert (days.min(), days.max(), days.nunique()) == (pd.Timestamp("2023-01-01"), pd.Timestamp("2023-06-30"), 181)
    monthly = sales.assign(m=days.dt.month).groupby("m")["net_amount"].sum()
    assert monthly[6] > 1.5 * monthly[1]  # sales roughly double, like the real file
    milk = snap.tables["item-prices"].query("item_id == 'MK01'").sort_values("effective_from")["unit_cost"].tolist()
    assert milk[-1] == pytest.approx(milk[0] * 1.08, rel=1e-3)  # milk +8% from 1 March


def test_the_mock_serves_the_stand_in_only_when_the_real_files_are_absent():
    import os

    from tests.synthetic_coffee_chain import REAL_DEMO

    if REAL_DEMO.is_file():
        assert "synthetic-coffee-chain-" not in os.environ.get("BE_MOCK_DATA_DIR", "")
    else:
        assert "synthetic-coffee-chain-" in os.environ["BE_MOCK_DATA_DIR"]


# ---------------------------------------------------------------- 7. one forecast run per container (C-026)
def test_two_queues_in_one_process_never_run_side_by_side():
    """Each run already uses every core; RUN_SLOT keeps a second queue (a test client, a future caller) from starting
    a run while another is in progress."""
    import threading

    from app.runs import RunQueue

    live, peak, lock = [0], [0], threading.Lock()

    def work(run_id: str) -> dict:
        with lock:
            live[0] += 1
            peak[0] = max(peak[0], live[0])
        threading.Event().wait(0.05)
        with lock:
            live[0] -= 1
        return {"run_id": run_id}

    queues = [RunQueue(), RunQueue(), RunQueue()]
    jobs = [q.submit(f"t{i}{j}", f"r{i}{j}", work) for i, q in enumerate(queues) for j in range(2)]
    for q in queues:
        q._executor.shutdown(wait=True)
    assert peak[0] == 1 and all(j.status == "finished" for j in jobs)


def test_runs_beyond_the_queue_limit_are_refused_not_started():
    import threading

    from app.runs import QueueFull, RunQueue

    q, gate = RunQueue(), threading.Event()
    q.submit("t0", "r0", lambda r: gate.wait(5) and {})  # running
    q.submit("t1", "r1", lambda r: {}, max_queued=2)
    q.submit("t2", "r2", lambda r: {}, max_queued=2)
    with pytest.raises(QueueFull, match="limit 2"):
        q.submit("t3", "r3", lambda r: {}, max_queued=2)
    assert q.get("r3") is None  # refused, not remembered
    gate.set()
    q._executor.shutdown(wait=True)
    assert [q.get(f"r{i}").status for i in range(3)] == ["finished"] * 3


def test_the_api_answers_429_when_the_container_queue_is_full(service_api, tmp_path):
    import threading

    import app.main as service
    from app.settings import Settings, get_settings

    gate = threading.Event()
    service.RUNS.submit("busy-tenant", "run_busy", lambda r: gate.wait(5) and {})
    service.app.dependency_overrides[get_settings] = lambda: Settings(cache_dir=str(tmp_path), max_queued_runs=0)
    try:
        r = service_api.post("/internal/runs", headers=KEY, json={"tenant_id": "demo-coffee-chain", "publish": False})
        assert r.status_code == 429 and r.headers["retry-after"] == "600" and "limit 0" in r.json()["detail"]
    finally:
        gate.set()


def test_the_image_starts_one_uvicorn_process():
    from pathlib import Path

    cmd = [
        line
        for line in (Path(__file__).parent.parent / "Dockerfile").read_text().splitlines()
        if line.startswith("CMD")
    ]
    assert len(cmd) == 1 and '"--workers", "1"' in cmd[0] and "gunicorn" not in cmd[0]
