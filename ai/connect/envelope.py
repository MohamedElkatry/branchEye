"""The result envelope (C-055), stamped by the orchestrator on every published result.

One place, so no engine can forget a field: `data_as_of`, `period`, `contract_version`, `result_version`, the
results the engine consumed (`input_result_ids`, `inputs`) and how complete they were (`coverage`). Engines keep
building their own `run` block; this fills what they did not and never overwrites what they set.
"""

from __future__ import annotations

import threading
from datetime import datetime, timezone
from typing import Any

from connect.coverage import missing_sources
from contracts.results import InputRef, RunCoverage
from engines.base import Engine, EngineOutput, RunContext


def result_version(created_at: str) -> int:
    """Microseconds since the epoch of the run's creation (raw clock; `next_result_version` makes it monotonic)."""
    dt = datetime.fromisoformat(created_at.replace("Z", "+00:00"))
    return int(dt.timestamp() * 1_000_000)


_last_version = 0
_version_lock = threading.Lock()


def next_result_version(created_at: str) -> int:
    """`max(last + 1, now_us)`: strictly increasing within this process, even for one microsecond or a clock that
    stepped back (NTP). Across containers it is only as good as their clocks;
    .NET orders by (data_as_of, result_version)."""
    global _last_version
    with _version_lock:
        _last_version = max(_last_version + 1, result_version(created_at))
        return _last_version


def _inputs(engine: Engine, ctx: RunContext, engines: dict[str, Engine]) -> list[InputRef]:
    refs: list[InputRef] = []
    for dep in (*engine.depends_on, *engine.optional_deps):
        up = ctx.upstream(dep)
        if up is None or dep in ctx.unpublished or dep not in engines:
            continue
        run = (up.result or {}).get("run") or {}
        refs.append(InputRef(
            engine=dep, kind=engines[dep].result_kind, run_id=str(run.get("run_id") or ctx.run_id),
            input_snapshot_id=str(run.get("input_snapshot_id") or ctx.snapshot.snapshot_id),
            engine_version=str(run.get("engine_version") or engines[dep].version),
            data_as_of=run.get("data_as_of"), period=run.get("period"),
        ))  # fmt: skip
    return refs


def stamp(engine: Engine, out: EngineOutput, ctx: RunContext, engines: dict[str, Engine]) -> None:
    """Fill the `run` block of the engine's result and of its extra results (in place).
    It keeps what the engine already set in `created_at`, `data_as_of`, `period`, `contract_version` and
    `result_version`, and fills each only when it is empty. It always overwrites `inputs`, `input_result_ids` and
    `coverage`: only the orchestrator knows what this run consumed."""
    snap = ctx.snapshot
    refs = _inputs(engine, ctx, engines)
    declared = {d: (engines[d].result_kind or d) for d in (*engine.depends_on, *engine.optional_deps)
                if d in engines and engines[d].implemented}  # fmt: skip
    table = snap.tables.get("branches")
    branches = sorted({str(b) for b in table["branch_id"]}) if table is not None and "branch_id" in table else []
    missing = missing_sources(ctx, declared)
    coverage = RunCoverage(status="partial" if missing else "complete", branches=branches, inputs_missing=missing)
    payloads: list[dict[str, Any]] = [p for p in (out.result, *(r for _, r in out.extra_results)) if p is not None]
    for payload in payloads:
        run = payload.get("run")
        if not isinstance(run, dict):  # a result without an envelope (insights): give it one
            run = {"run_id": ctx.run_id, "tenant_id": snap.tenant_id, "engine_name": engine.name,
                   "engine_version": engine.version, "input_snapshot_id": snap.snapshot_id,
                   "status": "completed", "warnings": list(out.warnings)}  # fmt: skip
            payload["run"] = run
        run.setdefault("created_at", datetime.now(timezone.utc).isoformat())
        run["data_as_of"] = run.get("data_as_of") or snap.window[1].isoformat()
        if run.get("period") is None:
            run["period"] = {"start": snap.window[0].isoformat(), "end": snap.window[1].isoformat()}
        run["contract_version"] = (run.get("contract_version") or payload.get("contract_version")
                                   or payload.get("metric_version"))  # fmt: skip
        run["result_version"] = run.get("result_version") or next_result_version(str(run["created_at"]))
        run["inputs"] = [r.model_dump(mode="json") for r in refs]
        run["input_result_ids"] = [f"{r.kind or r.engine}:{r.run_id}" for r in refs]
        run["coverage"] = coverage.model_dump(mode="json")
