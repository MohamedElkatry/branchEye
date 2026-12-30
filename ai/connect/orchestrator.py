"""Intelligence Orchestrator: runs the engines in dependency order and connects their outputs.

- Order comes from each engine's depends_on + optional_deps (a DAG, sorted with graphlib).
- An engine is skipped if its data capability is missing, or a hard dependency did not complete.
- One engine failing never stops the others; the failure is recorded in the run report.
- Signals go to the Signal Store; results can be published to .NET. A publication .NET certainly did not process
  (never sent, 408, 429, 503) is retried with backoff; an ambiguous failure (a timeout after sending, a 500) is
  not, so a result is never stored twice; one that still fails is recorded (`unpublished`, outcome `partial`) and
  the run goes on: one engine's undelivered result never stops the others (PR #2, 23 Dec 2026).
Start with plain function calls in one process. Move to a queue only when runs get slow.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from graphlib import TopologicalSorter
from typing import Literal
from uuid import uuid4

from clients.dotnet_client import DotNetClient, DotNetError
from contracts import failures
from connect import envelope
from connect.signal_store import SignalStore
from data.snapshot import Snapshot
from engines.base import Engine, EngineOutput, RunContext

log = logging.getLogger("brancheye.orchestrator")
FORECAST = "forecast"  # the engine whose empty result is its own outcome (C-025)


@dataclass
class RunReport:
    run_id: str
    snapshot_id: str
    order: list[str]
    status: dict[str, str] = field(default_factory=dict)
    warnings: dict[str, list[str]] = field(default_factory=dict)
    outputs: dict[str, EngineOutput] = field(default_factory=dict)
    quality_blocked: bool = False  # the data quality gate failed, so no engine ran
    unpublished: dict[str, str] = field(default_factory=dict)  # engine -> why its result never reached .NET
    ran: set[str] = field(default_factory=set)  # engines whose run() was called (not skipped by the orchestrator)

    @property
    def no_forecast(self) -> bool:
        """The forecast engine ran (the tenant has sales and its dependencies completed) and published no point: it
        skipped itself because no branch has enough recent history (C-025). Never true when it was not asked for."""
        return FORECAST in self.ran and self.status.get(FORECAST) == "skipped"

    @property
    def outcome(self) -> Literal["completed", "partial", "failed", "no_forecast"]:
        """completed: no engine failed, every result was delivered and a tenant with sales got its forecast.
        partial: an engine failed or a result was not delivered, and some completed. failed: gate blocked or none
        completed. no_forecast: nothing failed, but the forecast engine ran and produced no point (C-025)."""
        statuses = self.status.values()
        if self.quality_blocked:
            return "failed"
        if "failed" not in statuses and not self.unpublished:
            return "no_forecast" if self.no_forecast else "completed"
        return "partial" if "completed" in statuses else "failed"

    @property
    def nothing_to_do(self) -> bool:
        """No engine failed and none completed (every one skipped, e.g. no sales capability). Published as the
        outcome `nothing_to_do` only with BE_OUTCOME_NOTHING_TO_DO, until .NET confirms it (C-010, D-P4)."""
        statuses = set(self.status.values())
        quiet = not self.quality_blocked and bool(statuses) and not statuses & {"failed", "completed"}
        return quiet and not self.no_forecast  # a tenant with sales and no forecast is news, not "nothing to do"


PUBLISH_BACKOFF_S = (1.0, 2.0, 4.0)  # waits before each retry of a result that got no answer or a 5xx


class UnknownEngine(ValueError):
    pass


def new_run_id() -> str:
    return f"run_{uuid4().hex[:12]}"


class Orchestrator:
    def __init__(
        self,
        engines: list[Engine],
        signal_store: SignalStore | None = None,
        publisher: DotNetClient | None = None,
        publish_backoff: tuple[float, ...] = PUBLISH_BACKOFF_S,
        sleep: Callable[[float], object] = time.sleep,
    ):
        self.publish_backoff, self._sleep = publish_backoff, sleep
        self.engines = {e.name: e for e in engines}
        self.signal_store = signal_store
        self.publisher = publisher

    def _publish(self, kind: str, payload: dict) -> str | None:
        """Post one result; retry only what .NET certainly did not process (DotNetError.retryable), with backoff.
        None when delivered, else why it was not."""
        assert self.publisher is not None
        waits = (0.0, *self.publish_backoff)
        for attempt, wait in enumerate(waits):
            if wait:
                self._sleep(wait)
            try:
                self.publisher.post_result(kind, payload)
                return None
            except DotNetError as exc:
                if exc.status == 409 and exc.error_code == "older_result":
                    # .NET holds a newer result of this scope: nothing to retry, nothing lost (C-055)
                    return f"{failures.code_text('RESULT_SUPERSEDED', exc)} (HTTP 409)"
                if not exc.retryable or attempt == len(waits) - 1:
                    # the status only: .NET's body can echo the payload (contracts/failures.py)
                    answer = f"HTTP {exc.status}" if exc.status is not None else "no answer"
                    return f"{failures.describe('PUBLISH_FAILED', exc, f'kind={kind}', log)} ({answer})"
                log.warning("result %s not published (attempt %d of %d): %s", kind, attempt + 1, len(waits), exc)
            except Exception as exc:  # noqa: BLE001 (an unexpected publisher error: recorded, never raised)
                return failures.describe("PUBLISH_FAILED", exc, f"kind={kind}", log)
        return None  # pragma: no cover (the loop always returns)

    def plan(self, only: list[str] | None = None) -> list[str]:
        graph = {}
        for e in self.engines.values():
            deps = [d for d in (*e.depends_on, *e.optional_deps) if d in self.engines]
            graph[e.name] = set(deps)
        order = list(TopologicalSorter(graph).static_order())
        unknown = sorted(set(only or []) - set(self.engines))
        if unknown:
            raise UnknownEngine(f"unknown engine(s): {unknown}; available: {sorted(self.engines)}")
        if only:
            needed: set[str] = set()
            stack = list(only)
            while stack:
                n = stack.pop()
                if n not in needed:
                    needed.add(n)
                    # optional inputs too: an engine run alone still reads what it can use (P2-6)
                    stack.extend(d for d in (*self.engines[n].depends_on, *self.engines[n].optional_deps)
                                 if d in self.engines)  # fmt: skip
            order = [n for n in order if n in needed]
        return order

    def run(
        self, snapshot: Snapshot, only: list[str] | None = None, publish: bool = False, run_id: str | None = None
    ) -> RunReport:
        run_id = run_id or new_run_id()  # given by the caller when the run was accepted earlier (app/runs.py)
        with failures.run_context(snapshot.tenant_id, run_id):  # a failure's log lines name the tenant and run
            return self._run(snapshot, only, publish, run_id)

    def _run(self, snapshot: Snapshot, only: list[str] | None, publish: bool, run_id: str) -> RunReport:
        report = RunReport(run_id=run_id, snapshot_id=snapshot.snapshot_id, order=self.plan(only))
        if not snapshot.quality.passed:
            report.quality_blocked = True
            for n in report.order:
                report.status[n] = "skipped"
                report.warnings[n] = ["data quality gate failed", *snapshot.quality.errors]
            return report

        reader = self.publisher if hasattr(self.publisher, "published_results") else None  # the .NET client
        ctx = RunContext(
            run_id=run_id,
            snapshot=snapshot,
            outputs=report.outputs,
            signal_store=self.signal_store,
            results_reader=reader,
        )
        for name in report.order:
            engine = self.engines[name]
            missing_caps = [c for c in engine.requires if not snapshot.has(c)]
            bad_deps = [d for d in engine.depends_on if report.status.get(d) != "completed"]
            if missing_caps or bad_deps:
                why = ([f"missing data: {missing_caps}"] if missing_caps else []) + (
                    [f"dependency not completed: {bad_deps}"] if bad_deps else []
                )
                out = EngineOutput(status="skipped", warnings=why)
            else:
                report.ran.add(name)
                try:
                    out = engine.run(ctx)
                except Exception as exc:  # one engine failing must not stop the rest
                    # the report gets the code and type only: no message, no traceback, no path (pre-launch 3, A);
                    # the full diagnostics go to the log with the tenant and run
                    text = failures.describe(failures.code_of(exc, "ENGINE_FAILED"), exc, f"engine={name}", log)
                    out = EngineOutput(status="failed", warnings=[f"engine {name} failed: {text}"])
            if out.status == "completed" and out.result is not None:
                envelope.stamp(engine, out, ctx, self.engines)  # C-055: the same envelope on every result
            report.outputs[name] = out
            report.status[name] = out.status
            report.warnings[name] = out.warnings
            if out.status == "completed":
                if self.signal_store is not None:  # replace, even with no signals: stale findings must go
                    self.signal_store.replace(snapshot.tenant_id, name, snapshot.window, out.signals)
                if publish and self.publisher and engine.result_kind and out.result is not None:
                    error = self._publish(engine.result_kind, out.result)
                    if error is not None and error.startswith(
                        "RESULT_SUPERSEDED"
                    ):  # not a failure: nothing unpublished
                        log.warning("engine %s: result %s superseded: %s", name, engine.result_kind, error)
                        report.warnings[name] = [
                            *report.warnings[name],
                            f"{engine.result_kind} result not stored: {error}",
                        ]
                        ctx.unpublished.add(name)  # .NET holds a newer one: later engines must not build on this
                        error = None
                    elif error is not None:  # computed but not delivered: recorded, and the other engines go on
                        log.error("engine %s: result %s not published: %s", name, engine.result_kind, error)
                        report.unpublished[name] = f"{engine.result_kind}: {error}"
                        ctx.unpublished.add(name)  # later engines build only from what was delivered
                        note = f"{engine.result_kind} result not published: {error}"
                        report.warnings[name] = [*report.warnings[name], note]
                        continue
                    for kind, payload in out.extra_results:  # the main result is published: a failed extra is
                        if (error := self._publish(kind, payload)) is not None:  # a warning, never a failed engine
                            verb = (
                                "stored" if error.startswith("RESULT_SUPERSEDED") else "published"
                            )  # superseded: not a failure
                            log.warning("engine %s: extra result %s not %s: %s", name, kind, verb, error)
                            report.warnings[name] = [*report.warnings[name], f"{kind} result not {verb}: {error}"]
        return report
