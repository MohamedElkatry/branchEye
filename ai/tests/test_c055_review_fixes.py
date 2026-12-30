"""Graphify review of PR #5 (30 Dec 2026): findings confirmed real on fix/c055-graphify."""

from __future__ import annotations

import httpx
import pytest

from clients.dotnet_client import _error_code


@pytest.mark.parametrize(
    "body",
    [
        {"error": "older_result"},
        {"detail": {"error": "older_result"}},
        {"error": "older_result", "detail": "a newer result is stored"},
        {"error": "older_result", "detail": None},
    ],
)
def test_the_error_token_is_read_wherever_net_puts_it(body) -> None:
    assert _error_code(httpx.Response(409, json=body)) == "older_result"


def test_a_superseded_result_is_not_used_by_later_engines(snapshot) -> None:
    """A result .NET refused as older is not what .NET holds: weekly_summary and the others must not build on it."""
    from engines.base import Engine, EngineOutput
    from tests.test_c055_publish_order import _client, _Thing
    from connect.orchestrator import Orchestrator

    seen: dict[str, bool] = {}

    class _Reader(Engine):
        name, depends_on = "reader", ("thing",)

        def run(self, ctx):
            seen["thing"] = "thing" in ctx.unpublished
            return EngineOutput()

    client, _ = _client(409, {"detail": {"error": "older_result"}})
    report = Orchestrator([_Thing(), _Reader()], publisher=client, publish_backoff=()).run(snapshot, publish=True)
    assert seen == {"thing": True}
    assert report.unpublished == {} and report.outcome != "partial"  # still not a failure
