"""Fault injection for the parallel forecast tests (test_forecast_parallel_faults.py).

A spawned worker rebuilds the engine from its class (parallel._init), and a monkeypatch made in the test process does
not reach it. So the faults live in this importable engine subclass and are switched by environment variables, which a
spawned worker inherits:

    BE_TEST_FAIL_BRANCHES   comma-separated branch ids whose forecast raises, in any process
    BE_TEST_KILL_BRANCH     a branch id whose worker process dies (os._exit) while forecasting it; in the test
                            process itself (BE_TEST_PARENT_PID) the branch forecasts normally
    BE_TEST_BREAK_WORKERS   "1": a worker's start-up fails (the engine cannot be built), in workers only
"""

from __future__ import annotations

import os
from typing import Any

from engines.forecast.engine import ForecastEngine
from engines.forecast.pooled import PooledLightGBM


def _in_worker() -> bool:
    return str(os.getpid()) != os.environ.get("BE_TEST_PARENT_PID", "")


class FaultEngine(ForecastEngine):
    def __init__(self) -> None:
        if os.environ.get("BE_TEST_BREAK_WORKERS") == "1" and _in_worker():
            raise ImportError("injected: a shared dependency cannot be loaded in the worker")
        super().__init__()

    def forecast_branch(self, ctx: Any, branch_id: str, *args: Any, **kwargs: Any) -> Any:
        if branch_id in os.environ.get("BE_TEST_FAIL_BRANCHES", "").split(","):
            raise RuntimeError(f"injected failure in {branch_id}")
        if branch_id == os.environ.get("BE_TEST_KILL_BRANCH") and _in_worker():
            os._exit(17)  # the worker dies, as when the OS kills it for memory
        return super().forecast_branch(ctx, branch_id, *args, **kwargs)


class FaultPooled(PooledLightGBM):
    """A pooled model whose every origin fit fails, in a prefit worker and here alike."""

    def fit_origin(self, origin: Any, objectives: Any = None) -> None:
        raise RuntimeError(f"injected pooled fit failure at {origin}")
