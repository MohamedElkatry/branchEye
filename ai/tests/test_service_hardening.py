"""PR #2 follow-ups (Mohamed, 23 Dec 2026): the built-in key is refused outside dev, a result that fails to publish is
retried and then recorded without stopping the other engines, and every failed call to .NET is a DotNetError. Each
test failed before its fix."""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest
from fastapi import HTTPException

from app.main import require_internal_key
from app.settings import DEV_INTERNAL_KEY, Settings
from clients.dotnet_client import DotNetClient, DotNetError
from connect.orchestrator import Orchestrator
from engines.base import Engine, EngineOutput, RunContext

STRONG = "k" * 40


# ---------------------------------------------------------------- the internal key
def test_the_built_in_key_is_refused_outside_dev_and_keys_compare_in_constant_time():
    require_internal_key(DEV_INTERNAL_KEY, Settings(environment="dev"))  # local development only
    with pytest.raises(HTTPException) as refused:
        require_internal_key(DEV_INTERNAL_KEY, Settings(environment="test"))
    assert refused.value.status_code == 503
    prod = Settings(environment="prod", internal_api_key=STRONG)
    require_internal_key(STRONG, prod)
    for wrong in (None, DEV_INTERNAL_KEY, STRONG[:-1] + "x"):
        with pytest.raises(HTTPException) as bad:
            require_internal_key(wrong, prod)
        assert bad.value.status_code == 401


def test_the_image_runs_in_production_mode():
    assert "BE_ENVIRONMENT=prod" in (Path(__file__).resolve().parents[1] / "Dockerfile").read_text()


# ---------------------------------------------------------------- publication
class _Engine(Engine):
    def __init__(self, name: str, kind: str) -> None:
        self.name, self.result_kind = name, kind

    def run(self, ctx: RunContext) -> EngineOutput:
        return EngineOutput(result={"engine": self.name})


class _Publisher:
    def __init__(self, failures: dict[str, list[Exception]]) -> None:
        self.failures, self.calls = {k: list(v) for k, v in failures.items()}, []

    def post_result(self, kind: str, payload: dict) -> None:
        self.calls.append(kind)
        if self.failures.get(kind):
            raise self.failures[kind].pop(0)


def _snapshot():
    from eval.runtime_scale import synthetic_snapshot

    return synthetic_snapshot(branches=1, days=30)


def test_a_failed_publication_is_retried_then_recorded_and_the_other_engines_go_on():
    pub = _Publisher({"a": [DotNetError("503", status=503)] * 9, "b": [DotNetError("refused", sent=False)]})
    waits: list[float] = []
    orch = Orchestrator([_Engine("ea", "a"), _Engine("eb", "b")], publisher=pub, publish_backoff=(1, 2, 4),
                        sleep=waits.append)  # fmt: skip
    report = orch.run(_snapshot(), publish=True)
    assert report.status == {"ea": "completed", "eb": "completed"}
    assert pub.calls.count("a") == 4 and pub.calls.count("b") == 2  # a: 1 try + 3 retries; b: delivered on retry
    assert list(report.unpublished) == ["ea"] and report.outcome == "partial"
    assert sorted(waits) == [1, 1, 2, 4]


def test_a_client_error_is_not_retried():
    pub = _Publisher({"a": [DotNetError("400", status=400)]})
    report = Orchestrator([_Engine("ea", "a")], publisher=pub, sleep=lambda s: None).run(_snapshot(), publish=True)
    assert pub.calls == ["a"] and "ea" in report.unpublished


# ---------------------------------------------------------------- the .NET client
def _client(handler) -> DotNetClient:
    return DotNetClient("http://dotnet", "t", http=httpx.Client(base_url="http://dotnet",
                                                                transport=httpx.MockTransport(handler)))  # fmt: skip


def test_no_answer_a_timeout_or_a_bad_body_is_a_dotnet_error():
    def down(request):
        raise httpx.ConnectError("refused", request=request)

    def slow(request):
        raise httpx.ReadTimeout("slow", request=request)

    cases = [
        (down, None, True),
        (slow, None, False),  # sent, then no answer: .NET may have stored it, so it is not retried
        (lambda r: httpx.Response(200, text="<html>"), 200, False),
        (lambda r: httpx.Response(503, text="busy"), 503, True),
        (lambda r: httpx.Response(404, text="nope"), 404, False),
        (lambda r: httpx.Response(429, text="slow down"), 429, True),
        (lambda r: httpx.Response(408, text="timeout"), 408, True),
        (lambda r: httpx.Response(500, text="boom"), 500, False),
        (lambda r: httpx.Response(502, text="bad gateway"), 502, False),  # a gateway may answer after .NET stored it
        (lambda r: httpx.Response(504, text="gateway timeout"), 504, False),
    ]
    for handler, status, retryable in cases:
        with pytest.raises(DotNetError) as e:
            _client(handler).post_result("forecasts", {"x": 1})
        assert (e.value.status, e.value.retryable) == (status, retryable)


def test_the_client_closes_only_the_connection_pool_it_opened():
    own = DotNetClient("http://dotnet", "t")
    with own:
        pass
    assert own.http.is_closed
    injected = httpx.Client(base_url="http://dotnet")
    with DotNetClient("http://dotnet", "t", http=injected):
        pass
    assert not injected.is_closed
    injected.close()


# ---------------------------------------------------------------- Graphify's second review (71b7fbf)
def test_an_ambiguous_failure_is_never_retried_so_no_result_is_stored_twice():
    """A timeout after sending, or a 500, may have been stored by .NET: retrying could store it twice."""
    for error in (DotNetError("read timeout"), DotNetError("500", status=500)):
        pub = _Publisher({"a": [error]})
        report = Orchestrator([_Engine("ea", "a")], publisher=pub, sleep=lambda s: None).run(_snapshot(), publish=True)
        assert pub.calls == ["a"] and "ea" in report.unpublished


def test_a_result_post_carries_the_same_idempotency_key_for_the_same_result():
    keys: list[str] = []

    def capture(request):
        keys.append(request.headers.get("Idempotency-Key", ""))
        return httpx.Response(200, json={"stored": True})

    client = _client(capture)
    client.post_result("forecasts", {"run": {"run_id": "r1"}, "x": 1})
    client.post_result("forecasts", {"x": 1, "run": {"run_id": "r1"}})  # the same result, keys in another order
    client.post_result("forecasts", {"run": {"run_id": "r2"}, "x": 1})
    assert keys[0] and keys[0] == keys[1] != keys[2]


def test_the_mock_stores_a_repeated_result_once(mock_http):
    client = DotNetClient("http://mock", "multi-pos-token", http=mock_http, tenant_id="demo-multi-pos")
    kind = "idempotency-test"
    body = {"target": "net_sales", "run": {"created_at": "2026-12-01T08:00:00+00:00"}}
    first, second = client.post_result(kind, body), client.post_result(kind, body)
    assert first["stored"] is True and second.get("duplicate") is True
    assert len(client.published_results(kind)) == 1


def test_the_image_smoke_tests_run_in_production_mode(monkeypatch):
    import importlib

    import scripts.container_smoke as smoke_script

    workflow = (Path(__file__).resolve().parents[2] / ".github" / "workflows" / "ai.yml").read_text()
    smoke = [line for line in workflow.splitlines() if "container_smoke" in line or "brancheye-ai" in line]
    assert "BE_ENVIRONMENT=dev" not in workflow and any("BE_INTERNAL_API_KEY" in line for line in smoke)
    monkeypatch.setenv("BE_INTERNAL_API_KEY", STRONG)  # restored (or removed) by monkeypatch afterwards
    try:
        assert importlib.reload(smoke_script).KEY == {"X-Internal-Key": STRONG}
    finally:
        monkeypatch.undo()
        importlib.reload(smoke_script)  # the module goes back to the environment as it was


def test_concurrent_repeats_of_one_result_are_stored_once(mock_http):
    from concurrent.futures import ThreadPoolExecutor

    client = DotNetClient("http://mock", "multi-pos-token", http=mock_http, tenant_id="demo-multi-pos")
    kind, body = "idempotency-race-test", {"target": "net_sales", "run": {"created_at": "2026-12-02T08:00:00+00:00"}}
    with ThreadPoolExecutor(max_workers=8) as pool:
        answers = list(pool.map(lambda _: client.post_result(kind, body), range(16)))
    assert sum(a.get("stored") is True for a in answers) == 1
    assert len(client.published_results(kind)) == 1
