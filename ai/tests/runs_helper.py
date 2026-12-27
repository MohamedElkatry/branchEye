"""POST /internal/runs answers 202 and runs in the background (C-024): tests post, then poll until the run ends."""

from __future__ import annotations

import time
from typing import Any


def run_and_wait(client: Any, headers: dict[str, str], json: dict[str, Any], timeout: float = 900) -> tuple[Any, dict]:
    """(the POST response, the run's final state from GET; {} when the POST was not accepted)."""
    r = client.post("/internal/runs", headers=headers, json=json)
    if r.status_code != 202:
        return r, {}
    url = r.json()["status_url"]
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        state = client.get(url, headers=headers).json()
        if state["status"] not in ("queued", "running"):
            return r, state
        time.sleep(0.05)
    raise AssertionError(f"run {r.json()['run_id']} did not end within {timeout} s")
