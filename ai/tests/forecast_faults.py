"""Fault injection for the parallel forecast tests (test_forecast_parallel_faults.py).

A spawned worker rebuilds the engine from its class (parallel._init), and a monkeypatch made in the test process does
not reach it. So the faults live in this importable engine subclass and are switched by environment variables, which a
spawned worker inherits:

    BE_TEST_FAIL_BRANCHES   comma-separated branch ids whose forecast raises, in any process
    BE_TEST_KILL_BRANCH     a branch id whose worker process dies (os._exit) while forecasting it; in the test
                            process itself (BE_TEST_PARENT_PID) the branch forecasts normally
    BE_TEST_BREAK_WORKERS   "1": a worker's start-up fails (the engine cannot be built), in workers only
    BE_TEST_FAIL_CHECKS     comma-separated branch ids whose data check (data_checks.check_branch) raises, in any
                            process: each branch's frame carries its id (frame.attrs), since the check is not told it
    BE_TEST_FAULT_MESSAGE   text appended to the injected errors' messages above (pre-launch 3: a customer value or a
                            path that must never reach .NET)
"""

from __future__ import annotations

import os
from typing import Any

import pandas as pd

from engines.forecast import data_checks
from engines.forecast import engine as forecast_engine
from engines.forecast.engine import ForecastEngine
from engines.forecast.pooled import PooledLightGBM

_branch_frame, _check_branch = data_checks.branch_frame, data_checks.check_branch


def _stamped_frame(daily: Any, sales: Any, branch_id: str, *args: Any, **kwargs: Any) -> pd.DataFrame:
    frame = _branch_frame(daily, sales, branch_id, *args, **kwargs)
    frame.attrs["branch_id"] = branch_id
    return frame


def _extra() -> str:
    extra = os.environ.get("BE_TEST_FAULT_MESSAGE", "")
    return f": {extra}" if extra else ""


def _faulty_check(frame: pd.DataFrame, *args: Any, **kwargs: Any) -> Any:
    if frame.attrs.get("branch_id") in os.environ.get("BE_TEST_FAIL_CHECKS", "").split(","):
        raise ValueError(f"injected data-check failure in {frame.attrs['branch_id']}{_extra()}")
    return _check_branch(frame, *args, **kwargs)


# installed on import, here and in every spawned worker (they import this module to rebuild FaultEngine); a no-op
# unless BE_TEST_FAIL_CHECKS names a branch. The engine builds frames through its own reference to branch_frame.
setattr(forecast_engine, "branch_frame", _stamped_frame)  # noqa: B010 (the module's own name, replaced)
setattr(data_checks, "check_branch", _faulty_check)  # noqa: B010


def _in_worker() -> bool:
    return str(os.getpid()) != os.environ.get("BE_TEST_PARENT_PID", "")


class FaultEngine(ForecastEngine):
    def __init__(self) -> None:
        if os.environ.get("BE_TEST_BREAK_WORKERS") == "1" and _in_worker():
            raise ImportError("injected: a shared dependency cannot be loaded in the worker")
        super().__init__()

    def forecast_branch(self, ctx: Any, branch_id: str, *args: Any, **kwargs: Any) -> Any:
        if branch_id in os.environ.get("BE_TEST_FAIL_BRANCHES", "").split(","):
            raise RuntimeError(f"injected failure in {branch_id}{_extra()}")
        if branch_id == os.environ.get("BE_TEST_KILL_BRANCH") and _in_worker():
            os._exit(17)  # the worker dies, as when the OS kills it for memory
        return super().forecast_branch(ctx, branch_id, *args, **kwargs)


class FaultPooled(PooledLightGBM):
    """A pooled model whose every origin fit fails, in a prefit worker and here alike."""

    def fit_origin(self, origin: Any, objectives: Any = None) -> None:
        raise RuntimeError(f"injected pooled fit failure at {origin}")
