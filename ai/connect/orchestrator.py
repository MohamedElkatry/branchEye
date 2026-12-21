"""Intelligence Orchestrator: runs the engines in dependency order and connects their outputs.

- Order comes from each engine's depends_on + optional_deps (a DAG, sorted with graphlib).
- An engine is skipped if its data capability is missing, or a hard dependency did not complete.
- One engine failing never stops the others; the failure is recorded in the run report.
- Signals go to the Signal Store; results can be published to .NET.
Start with plain function calls in one process. Move to a queue only when runs get slow.
"""

from __future__ import annotations

import logging
import traceback
from dataclasses import dataclass, field
from graphlib import TopologicalSorter
from typing import Literal
from uuid import uuid4

from clients.dotnet_client import DotNetClient
from connect.signal_store import SignalStore
from data.snapshot import Snapshot
from engines.base import Engine, EngineOutput, RunContext

log = logging.getLogger("brancheye.orchestrator")


@dataclass
class RunReport:
    run_id: str
    snapshot_id: str
    order: list[str]
    status: dict[str, str] = field(default_factory=dict)
    warnings: dict[str, list[str]] = field(default_factory=dict)
    outputs: dict[str, EngineOutput] = field(default_factory=dict)
    quality_blocked: bool = False  # the data quality gate failed, so no engine ran

    @property
    def outcome(self) -> Literal["completed", "partial", "failed"]:
        """completed: no engine failed. partial: some failed, some completed. failed: gate blocked or none completed."""
        statuses = self.status.values()
        if self.quality_blocked:
            return "failed"
        if "failed" not in statuses:
            return "completed"
        return "partial" if "completed" in statuses else "failed"

    @property
    def nothing_to_do(self) -> bool:
        """No engine failed and none completed (every one skipped, e.g. no sales capability). Published as the
        outcome `nothing_to_do` only with BE_OUTCOME_NOTHING_TO_DO, until .NET confirms it (C-010, D-P4)."""
        statuses = set(self.status.values())
        return not self.quality_blocked and bool(statuses) and not statuses & {"failed", "completed"}


class UnknownEngine(ValueError):
    pass


class Orchestrator:
    def __init__(
        self, engines: list[Engine], signal_store: SignalStore | None = None, publisher: DotNetClient | None = None
    ):
        self.engines = {e.name: e for e in engines}
        self.signal_store = signal_store
        self.publisher = publisher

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
                    stack.extend(self.engines[n].depends_on)
            order = [n for n in order if n in needed]
        return order

    def run(self, snapshot: Snapshot, only: list[str] | None = None, publish: bool = False) -> RunReport:
        run_id = f"run_{uuid4().hex[:12]}"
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
                try:
                    out = engine.run(ctx)
                except Exception as exc:  # one engine failing must not stop the rest
                    log.exception("engine %s failed", name)
                    out = EngineOutput(status="failed", warnings=[f"{exc}", traceback.format_exc(limit=3)])
            report.outputs[name] = out
            report.status[name] = out.status
            report.warnings[name] = out.warnings
            if out.status == "completed":
                if self.signal_store is not None:  # replace, even with no signals: stale findings must go
                    self.signal_store.replace(snapshot.tenant_id, name, snapshot.window, out.signals)
                if publish and self.publisher and engine.result_kind and out.result is not None:
                    self.publisher.post_result(engine.result_kind, out.result)
                    for kind, payload in out.extra_results:  # the main result is published: a failed extra is
                        try:  # a warning on the run, never a failed engine
                            self.publisher.post_result(kind, payload)
                        except Exception as exc:  # noqa: BLE001
                            log.warning("engine %s: extra result %s not published: %s", name, kind, exc)
                            report.warnings[name] = [*report.warnings[name], f"{kind} result not published: {exc}"]
        return report
