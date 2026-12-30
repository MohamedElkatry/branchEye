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
