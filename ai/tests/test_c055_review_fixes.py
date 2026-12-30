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


@pytest.mark.parametrize(
    ("msg", "reason"),
    [
        ("make a change to the menu prices", "write"),
        ("change from 5 to 6 the price of the flat white", "write"),
        ("please change it from 12 to 14 for the latte price", "write"),
        ("stocks: good time to buy? our menu is fine", "advice"),
        ("hi\nstocks: good time to buy?", "advice"),
        ("why did prices change?", None),
        ("did the discount make a change to our costs?", None),
        ("Did the new menu make any change to margins?", None),
        ("Do the changes we made to pricing work?", None),
        ("How do I make changes to the menu prices in the app?", None),
        ("Change from 2025 to 2026 in menu prices?", None),
        ("Sales went up. Change from 100 to 120 in costs, why?", None),
        ("what was the change in costs this month?", None),
        ("how did sales change from 500 to 600 last week?", None),
        ("which items are low? stocks of cups look good", None),
        ("are our stocks of milk good for the weekend?", None),
    ],
)
def test_the_words_filter_after_the_review(msg, reason) -> None:
    from agent import policy

    assert policy.refusal_reason(msg) == reason
