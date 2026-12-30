"""Failure codes: what the AI service says to .NET when something raised, and nothing more (pre-launch 3, phase A).

Everything the service sends out (published results: branch `reasons`, `run.warnings`, a selection's `reason`; the
run report of GET /internal/runs: `warnings`, `quality_errors`; a failed run's `error.detail`) carries a failure as
`<CODE>: <ExceptionType>`. The exception's message never goes out: it can hold a value of the tenant's data, a file
path, a library's internals or, through the orchestrator, a stack trace. The message and the traceback go to the AI
service's own log only, with the tenant and the run (`describe` below), where an operator finds them by run id.

The codes are a closed set (FAILURE_CODES), listed for .NET in docs/dotnet/CONTRACTS_CHANGELOG.md (C-029).
"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Final, Literal, cast

FailureCode = Literal[
    "DATA_CHECK_FAILED",  # a branch's data check raised (forecast; the branch is excluded)
    "BRANCH_FORECAST_FAILED",  # a branch's forecast raised (the branch is excluded)
    "ALL_BRANCHES_FAILED",  # every branch failed: the forecast engine fails
    "BACKTEST_FAILED",  # a branch's backtest raised: it is served without one
    "MODEL_FIT_FAILED",  # the selected model (or the cold start) could not fit the live history
    "FOUNDATION_FAILED",  # a foundation model could not be imported, loaded or run: not used in this run
    "TARGET_FAILED",  # an optional target (orders, aov) could not be built or published
    "LIVE_ACCURACY_FAILED",  # live accuracy could not be scored or built (the forecast stands)
    "CALENDAR_UNAVAILABLE",  # a country's calendar could not be built (anomaly: calendar days scored as usual)
    "INPUT_ROW_INVALID",  # a row .NET sent (promotion, schedule, closure) could not be read: ignored
    "QUALITY_CHECK_FAILED",  # a data quality check raised: the run is blocked
    "DEPENDENCY_MISSING",  # a package an engine needs is missing or cannot load (a deployment error; see health)
    "ENGINE_FAILED",  # an engine raised (orchestrator): that engine is failed, the others go on
    "PUBLISH_FAILED",  # a result could not be delivered to .NET
    "RESULT_SUPERSEDED",  # .NET answered 409 older_result: it holds a newer result of this scope (not a failure)
]
FAILURE_CODES: Final[frozenset[str]] = frozenset(FailureCode.__args__)  # type: ignore[attr-defined]

log = logging.getLogger("brancheye.failures")

_RUN: ContextVar[tuple[str | None, str | None]] = ContextVar("brancheye_run", default=(None, None))


@contextmanager
def run_context(tenant_id: str | None, run_id: str | None) -> Iterator[None]:
    """The tenant and run that `describe` logs with, for the code inside (a thread, or a worker process for life)."""
    token = _RUN.set((tenant_id, run_id))
    try:
        yield
    finally:
        _RUN.reset(token)


def set_run_context(tenant_id: str | None, run_id: str | None) -> None:
    """For a spawned worker: the parent's run, for the whole process (parallel._init)."""
    _RUN.set((tenant_id, run_id))


def current_run() -> tuple[str | None, str | None]:
    return _RUN.get()


def code_of(exc: BaseException, default: FailureCode) -> FailureCode:
    """The code an exception carries (e.g. the forecast's AllBranchesFailed), else `default`."""
    code = getattr(exc, "code", None)
    return cast(FailureCode, code) if code in FAILURE_CODES else default


def code_text(code: FailureCode, exc: BaseException) -> str:
    """The text that goes out: the code and the exception's type, never its message."""
    if code not in FAILURE_CODES:  # pragma: no cover (Literal-checked; kept for callers outside mypy)
        raise ValueError(f"unknown failure code {code}")
    return f"{code}: {type(exc).__name__}"


def describe(code: FailureCode, exc: BaseException, where: str = "", logger: logging.Logger = log) -> str:
    """Log the full diagnostics (message and traceback, with the tenant and run) and return the outgoing text."""
    tenant_id, run_id = _RUN.get()
    logger.warning(
        "%s tenant_id=%s run_id=%s%s: %s: %s",
        code,
        tenant_id,
        run_id,
        f" {where}" if where else "",
        type(exc).__name__,
        exc,
        exc_info=(type(exc), exc, exc.__traceback__),
    )
    return code_text(code, exc)
