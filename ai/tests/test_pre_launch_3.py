"""Pre-launch 3 (26 Dec 2026, owner review of de91b2a).

Phase A: a failure reaches .NET as a code and an exception type only (contracts/failures.py). Before, the raw message
went into branch `reasons` and `run.warnings`, and a failed engine put `traceback.format_exc()` (absolute paths,
source lines) into the run report (connect/orchestrator.py:171 at de91b2a). The tests inject a customer value and
a path into the exception's message and check that nothing sent to .NET carries them, while the AI log does.

SYNTHETIC data only (eval/runtime_scale, the coffee-chain stand-in or the demo files): mechanics, not accuracy.
"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from typing import Any

import pytest

import tests.forecast_faults  # noqa: F401 (installs the fault switches; a no-op until a test sets one)
from contracts import failures
from engines.forecast import parallel

pytest.importorskip("statsmodels")
pytest.importorskip("lightgbm")
pytestmark = pytest.mark.timeout(900)

SECRET = "CUSTOMER-VALUE-7741.25"  # a value of the tenant's own data, as a library's message would quote it
PATH = "/Users/someone/brancheye/ai/engines/forecast/secret_module.py:42"  # a path with a source line
INJECTED = f"net_sales={SECRET} at {PATH}"
FORBIDDEN = (SECRET, "/Users/", ".py:", "Traceback", 'File "')
MODELS = ("naive", "seasonal_naive", "weekday_mean_4w")  # fast baselines; the workers rebuild them by name


def _leaks(sent: Any) -> list[str]:
    text = sent if isinstance(sent, str) else json.dumps(sent, default=str)
    return [f for f in FORBIDDEN if f in text]


def _dump(name: str, sent: Any) -> None:
    """BE_TEST_DUMP_SENT=<folder>: everything a test saw going to .NET, for an outside grep (report evidence)."""
    if folder := os.environ.get("BE_TEST_DUMP_SENT"):
        Path(folder).mkdir(parents=True, exist_ok=True)
        (Path(folder) / f"{name}.json").write_text(json.dumps(sent, default=str, indent=1))


@pytest.fixture(scope="module")
def snapshots():
    from eval.runtime_scale import synthetic_snapshot

    return {n: synthetic_snapshot(branches=n, days=120) for n in (3, 9)}


@pytest.fixture
def faults(monkeypatch):
    for k in ("BE_TEST_FAIL_BRANCHES", "BE_TEST_KILL_BRANCH", "BE_TEST_BREAK_WORKERS", "BE_TEST_FAIL_CHECKS"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("BE_TEST_FAULT_MESSAGE", INJECTED)
    monkeypatch.setenv("BE_TEST_PARENT_PID", str(os.getpid()))
    monkeypatch.setattr(parallel, "MIN_BRANCHES", 8)
    return monkeypatch


def _engine():
    from engines.forecast.models import CANDIDATES
    from tests.forecast_faults import FaultEngine

    engine = FaultEngine()
    engine.evaluated_models = tuple(CANDIDATES[n] for n in MODELS)
    engine.depends_on = []  # alone in the DAG here (it follows metrics in all_engines())
    return engine


class Publisher:
    """Records every result posted to .NET."""

    def __init__(self) -> None:
        self.posted: list[tuple[str, dict]] = []

    def post_result(self, kind: str, payload: dict) -> None:
        self.posted.append((kind, payload))


def _orchestrate(snap, workers: int, faults, publisher: Publisher | None = None):
    from connect.orchestrator import Orchestrator

    faults.setattr(parallel, "WORKERS", workers)
    parallel.last_run.clear()
    return Orchestrator([_engine()], publisher=publisher).run(snap, only=["forecast"], publish=publisher is not None)


def _report(report) -> dict:
    """What GET /internal/runs/{id} shows of a finished run (app/main.py _run), the fields that carry text."""
    return {"status": report.status, "outcome": report.outcome, "warnings": report.warnings}


def _ids(snap) -> list[str]:
    return sorted(snap.tables["sales-lines"]["branch_id"].astype(str).unique())


# ---------------------------------------------------------------- the codes
def test_describe_sends_the_code_and_type_and_logs_the_rest(caplog) -> None:
    with failures.run_context("tenant-x", "run-y"), caplog.at_level(logging.WARNING, "brancheye.failures"):
        try:
            raise ValueError(INJECTED)
        except ValueError as exc:
            text = failures.describe("DATA_CHECK_FAILED", exc, "branch_id=b1")
    assert text == "DATA_CHECK_FAILED: ValueError" and not _leaks(text)
    logged = caplog.text
    assert SECRET in logged and "tenant_id=tenant-x" in logged and "run_id=run-y" in logged
    assert "branch_id=b1" in logged and "Traceback" in logged  # the full diagnostics stay in the AI log


def test_the_codes_are_a_closed_set() -> None:
    from engines.base import MissingDependencyError
    from engines.forecast.engine import AllBranchesFailed

    assert failures.code_of(AllBranchesFailed("x"), "ENGINE_FAILED") == "ALL_BRANCHES_FAILED"
    assert failures.code_of(MissingDependencyError("lightgbm"), "ENGINE_FAILED") == "DEPENDENCY_MISSING"
    odd = RuntimeError("x")
    odd.code = "NOT_A_CODE"  # type: ignore[attr-defined]
    assert failures.code_of(odd, "ENGINE_FAILED") == "ENGINE_FAILED"
    assert len(failures.FAILURE_CODES) == 15  # 14 + RESULT_SUPERSEDED (C-055, 28 Dec 2026)


# ---------------------------------------------------------------- one branch fails
@pytest.mark.parametrize("n, workers", [(3, 1), (9, 2)])  # serial; parallel (the pre-check in the parent)
def test_one_branch_whose_data_check_crashes_sends_only_the_code(snapshots, faults, caplog, n, workers) -> None:
    snap = snapshots[n]
    bad = _ids(snap)[1]
    faults.setenv("BE_TEST_FAIL_CHECKS", bad)
    pub = Publisher()
    with caplog.at_level(logging.WARNING, "brancheye.failures"):
        report = _orchestrate(snap, workers, faults, pub)
    assert report.status["forecast"] == "completed"
    (kind, payload), *_ = pub.posted
    row = next(b for b in payload["branches"] if b["branch_id"] == bad)
    assert row["status"] == "excluded" and row["reasons"] == ["forecast failed: DATA_CHECK_FAILED: ValueError"]
    assert f"branch {bad} not forecast: forecast failed: DATA_CHECK_FAILED: ValueError" in payload["run"]["warnings"]
    sent = {"results": pub.posted, "report": _report(report)}
    _dump(f"one_branch_check_{n}x{workers}", sent)
    assert _leaks(sent) == []
    logged = caplog.text  # the parent logs the check it ran (serial loop, or the parallel pre-check)
    assert SECRET in logged and f"run_id={report.run_id}" in logged and f"tenant_id={snap.tenant_id}" in logged


@pytest.mark.parametrize("n, workers", [(3, 1), (9, 2)])
def test_one_branch_whose_forecast_raises_sends_only_the_code(snapshots, faults, n, workers) -> None:
    snap = snapshots[n]
    bad = _ids(snap)[1]
    faults.setenv("BE_TEST_FAIL_BRANCHES", bad)
    pub = Publisher()
    report = _orchestrate(snap, workers, faults, pub)
    payload = pub.posted[0][1]
    row = next(b for b in payload["branches"] if b["branch_id"] == bad)
    assert row["reasons"][-1] == "forecast failed: BRANCH_FORECAST_FAILED: RuntimeError"
    sent = {"results": pub.posted, "report": _report(report)}
    _dump(f"one_branch_forecast_{n}x{workers}", sent)
    assert _leaks(sent) == []


# ---------------------------------------------------------------- every branch fails
@pytest.mark.parametrize("fault", ["BE_TEST_FAIL_CHECKS", "BE_TEST_FAIL_BRANCHES"])
def test_every_branch_failing_reports_a_code_without_a_traceback(snapshots, faults, caplog, fault) -> None:
    """At de91b2a the report carried str(exc) and traceback.format_exc(limit=3): absolute paths, source lines."""
    snap = snapshots[3]
    faults.setenv(fault, ",".join(_ids(snap)))
    pub = Publisher()
    with caplog.at_level(logging.WARNING):
        report = _orchestrate(snap, 1, faults, pub)
    assert report.status["forecast"] == "failed" and report.outcome == "failed" and pub.posted == []
    assert report.warnings["forecast"] == ["engine forecast failed: ALL_BRANCHES_FAILED: AllBranchesFailed"]
    _dump(f"every_branch_{fault}", _report(report))
    assert _leaks(_report(report)) == []
    logged = caplog.text  # the operator still has everything, by run id
    assert "every branch failed to forecast" in logged and "Traceback" in logged and SECRET in logged
    assert f"run_id={report.run_id}" in logged


def test_an_engine_that_raises_reports_its_code_only(snapshot, caplog) -> None:
    from connect.orchestrator import Orchestrator
    from engines.base import Engine

    class Broken(Engine):
        name, version = "broken", "0"

        def run(self, ctx):
            raise KeyError(INJECTED)

    with caplog.at_level(logging.WARNING):
        report = Orchestrator([Broken()]).run(snapshot)
    assert report.warnings["broken"] == ["engine broken failed: ENGINE_FAILED: KeyError"]
    assert _leaks(_report(report)) == [] and SECRET in caplog.text


def test_a_result_dotnet_refuses_reports_the_status_not_the_body(snapshots, faults) -> None:
    """.NET's error body can echo the payload it refused (customer values): only the HTTP status goes in the report."""
    from clients.dotnet_client import DotNetError

    class Refusing(Publisher):
        def post_result(self, kind, payload):
            raise DotNetError(f"POST /ai/results/{kind} -> 422: {INJECTED}", status=422)

    report = _orchestrate(snapshots[3], 1, faults, Refusing())
    note = [w for w in report.warnings["forecast"] if "not published" in w]
    assert note == ["forecasts result not published: PUBLISH_FAILED: DotNetError (HTTP 422)"]
    assert _leaks(_report(report)) == [] and report.unpublished["forecast"].startswith("forecasts: PUBLISH_FAILED")


# ---------------------------------------------------------------- end to end: everything .NET receives
class Recording:
    """The mock .NET's HTTP client, recording every request the AI service sends."""

    def __init__(self, http) -> None:
        self.http, self.sent = http, []

    def get(self, path, **kw):
        self.sent.append(("GET", str(path), kw.get("params")))
        return self.http.get(path, **kw)

    def post(self, path, **kw):
        self.sent.append(("POST", str(path), kw.get("json")))
        return self.http.post(path, **kw)


@pytest.fixture()
def recorded_api(tmp_path, monkeypatch, mock_http):
    import app.main as service
    from app.runs import RunQueue
    from app.settings import Settings, get_settings
    from clients.dotnet_client import DotNetClient
    from fastapi.testclient import TestClient

    rec = Recording(mock_http)
    monkeypatch.setattr(service, "RUNS", RunQueue())
    service.app.dependency_overrides[get_settings] = lambda: Settings(cache_dir=str(tmp_path))
    monkeypatch.setattr(
        service,
        "tenant_client",
        lambda s, tenant, token=None: DotNetClient(
            "http://mock", token or s.dotnet_service_token, page_size=20000, http=rec, tenant_id=tenant
        ),
    )
    yield TestClient(service.app), rec
    service.app.dependency_overrides.clear()


KEY = {"X-Internal-Key": "dev-internal-key"}
RUN = {"tenant_id": "demo-coffee-chain", "engines": ["metrics", "forecast"], "publish": True}


def _sent(rec, state) -> dict:
    return {"requests": rec.sent, "run_state": state}


def test_end_to_end_a_crashed_check_reaches_dotnet_as_a_code_only(recorded_api, faults, caplog) -> None:
    from tests.runs_helper import run_and_wait

    api, rec = recorded_api
    faults.setenv("BE_TEST_FAIL_CHECKS", "5")
    with caplog.at_level(logging.WARNING, "brancheye.failures"):
        _, state = run_and_wait(api, KEY, RUN)
    assert state["status"] == "finished" and state["result"]["status"]["forecast"] == "completed"
    posted = [body for method, path, body in rec.sent if method == "POST" and path.endswith("/forecasts")]
    row = next(b for b in posted[0]["branches"] if b["branch_id"] == "5")
    assert row["reasons"] == ["forecast failed: DATA_CHECK_FAILED: ValueError"]
    _dump("e2e_one_branch", _sent(rec, state))
    assert _leaks(_sent(rec, state)) == []
    assert SECRET in caplog.text and f"run_id={state['run_id']}" in caplog.text


def test_end_to_end_every_branch_failing_reaches_dotnet_without_a_traceback(recorded_api, faults) -> None:
    from tests.runs_helper import run_and_wait

    api, rec = recorded_api
    faults.setenv("BE_TEST_FAIL_CHECKS", "3,5,8")
    _, state = run_and_wait(api, KEY, RUN)
    assert state["status"] == "finished" and state["result"]["outcome"] == "partial"  # metrics completed
    assert state["result"]["warnings"]["forecast"] == ["engine forecast failed: ALL_BRANCHES_FAILED: AllBranchesFailed"]
    _dump("e2e_every_branch", _sent(rec, state))
    assert _leaks(_sent(rec, state)) == []


def test_end_to_end_a_crashed_quality_check_reaches_dotnet_as_a_code_only(recorded_api, faults, caplog) -> None:
    """quality_errors are shown to tenant admins (DOTNET_INTEGRATION §7): a crashed check said its message there."""
    from data import quality
    from tests.runs_helper import run_and_wait

    def crash(tables, report):
        raise RuntimeError(INJECTED)

    api, rec = recorded_api
    faults.setattr(quality, "check_business_rules", crash)
    with caplog.at_level(logging.WARNING, "brancheye.failures"):
        _, state = run_and_wait(api, KEY, RUN)
    errors = state["result"]["quality_errors"]
    assert "check_business_rules ran: crashed: QUALITY_CHECK_FAILED: RuntimeError" in errors
    _dump("e2e_quality", _sent(rec, state))
    assert _leaks(_sent(rec, state)) == []
    assert SECRET in caplog.text and f"run_id={state['run_id']}" in caplog.text
