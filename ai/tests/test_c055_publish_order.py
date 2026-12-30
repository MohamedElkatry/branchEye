"""C-055 publishing order: a 409 `older_result` (.NET already holds a newer result) is RESULT_SUPERSEDED, not a failure.
A 409 for any other reason (Idempotency-Key reused for another payload) is still PUBLISH_FAILED. Body never echoed."""

import httpx
import pytest

from clients.dotnet_client import DotNetClient
from connect.orchestrator import Orchestrator
from contracts import failures
from engines.base import Engine, EngineOutput

SECRET = "Password=FAKE-FOR-TEST customer 777777"


class _Thing(Engine):
    name, result_kind = "thing", "things"

    def run(self, ctx):
        return EngineOutput(result={"x": 1}, extra_results=[("others", {"y": 2})])


def _client(status: int, body: object) -> tuple[DotNetClient, list[str]]:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.path)
        return httpx.Response(status, json=body)

    http = httpx.Client(base_url="http://dotnet", transport=httpx.MockTransport(handler))
    return DotNetClient(base_url="http://dotnet", service_token="s", tenant_id="t", http=http), seen


def _run(snapshot, status, body):
    client, seen = _client(status, body)
    return Orchestrator([_Thing()], publisher=client, publish_backoff=()).run(snapshot, publish=True), seen


def test_result_superseded_is_a_closed_failure_code() -> None:
    assert "RESULT_SUPERSEDED" in failures.FAILURE_CODES


def test_an_older_result_409_is_superseded_not_a_failure(snapshot) -> None:
    report, seen = _run(snapshot, 409, {"detail": {"error": "older_result", "stored": SECRET}})
    assert report.status["thing"] == "completed" and report.unpublished == {} and report.outcome != "partial"
    assert report.warnings["thing"] == [  # the extra result is its own scope and was superseded too
        "things result not stored: RESULT_SUPERSEDED: DotNetError (HTTP 409)",
        "others result not stored: RESULT_SUPERSEDED: DotNetError (HTTP 409)",
    ]
    assert seen == ["/ai/results/things", "/ai/results/others"]  # the extra result is its own scope: still sent
    assert SECRET not in repr(report.warnings)


def test_a_key_reuse_409_stays_publish_failed(snapshot) -> None:
    report, _ = _run(snapshot, 409, {"detail": "Idempotency-Key was used for a different payload " + SECRET})
    assert report.warnings["thing"] == ["things result not published: PUBLISH_FAILED: DotNetError (HTTP 409)"]
    assert "thing" in report.unpublished and SECRET not in repr(report.warnings)


@pytest.mark.parametrize(
    "body", ["older_result", {"error": "other"}, {"detail": {"error": "older_result_" + "x" * 80}}]
)
def test_only_the_exact_older_result_answer_counts(snapshot, body) -> None:
    report, _ = _run(snapshot, 409, body)
    assert "thing" in report.unpublished
