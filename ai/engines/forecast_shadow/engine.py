"""Chronos-3 for all branches, in SHADOW (docs/plans/CHRONOS3_SHADOW_PLAN.md §10), behind BE_FORECAST_CHRONOS3_SHADOW
(off by default; the engine is registered only when it is on).

A separate engine after the forecast engine. The orchestrator publishes each engine's result as soon as it completes,
so the production forecast is already published before this starts: nothing here can block, delay or change it, and
Rule 7 is untouched. The candidate (B) is Chronos-3's forecast at each branch's training cutoff for every eligible
branch (not excluded by the production data checks, at least 56 usable days), batched per cutoff over the tenant's
branches as the production candidate is (cross-learning stays inside one tenant), in its own spawned process:

    budget        BE_FORECAST_SHADOW_BUDGET_S (600 = 10 minutes per tenant): no new batch starts after it
    hard timeout  BE_FORECAST_SHADOW_TIMEOUT_S (900 = 15 minutes): the process is stopped
    outcome       completed | budget_exceeded | timeout | failed, with the reason; per branch scored | timeout | failed
                  | not_eligible, with the reason. A timeout or failure stops only the candidate: the engine still
                  completes and the incumbent's result is preserved as published
    coverage      eligible, scored, timed out, failed, not eligible and the scored share, in the run's warnings, the
                  log and EngineOutput.data["chronos3_shadow"]: timeouts that hit only large tenants would bias the
                  evaluation, so every night's coverage is kept with its results

Nothing is published yet: the result kind waits for C-021 (docs/handoff/FORECAST_SHADOW.md). Chronos-3 stays
pretrained: nothing is trained on tenant data.
"""

from __future__ import annotations

import importlib
import logging
import multiprocessing as mp
import os
import queue as queue_mod
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timezone
from importlib.metadata import PackageNotFoundError, version
from typing import Any

import numpy as np
import pandas as pd

from engines.base import Engine, EngineOutput, RunContext
from engines.forecast.closures import BranchMeta, branch_meta
from engines.forecast.data_checks import branch_frame

log = logging.getLogger(__name__)

MODEL = "chronos3"
DEFAULT_FACTORY = "engines.forecast_shadow.engine:chronos3_quantiles"
Batch = tuple[list[str], list[np.ndarray]]  # branch ids and their contexts, one model call
Predictor = Callable[[list[np.ndarray], int], list[tuple[np.ndarray, np.ndarray]]]  # -> (point, horizon x Q)


def enabled(env: Mapping[str, str]) -> bool:
    return env.get("BE_FORECAST_CHRONOS3_SHADOW", "0") == "1"


def seconds(env: Mapping[str, str], name: str, default: float) -> float:
    try:
        value = float(env.get(name, default))
    except ValueError:
        return default
    return value if value > 0 else default


ENABLED = enabled(os.environ)
BUDGET_S = seconds(os.environ, "BE_FORECAST_SHADOW_BUDGET_S", 600.0)
TIMEOUT_S = seconds(os.environ, "BE_FORECAST_SHADOW_TIMEOUT_S", 900.0)


def chronos3_quantiles() -> Predictor:
    """The pinned Chronos-3 (foundation.MODELS) with the production candidate's settings (quantile levels, point
    method, cross-learning, batch size, threads), returning per series its point path and its quantiles."""
    import torch
    from chronos import Chronos3Pipeline

    from engines.forecast import foundation as f

    torch.set_num_threads(f.TORCH_THREADS)
    spec = f.MODELS[MODEL]
    pipe = Chronos3Pipeline.from_pretrained(spec["repo"], revision=spec["revision"], device_map="cpu")

    def predict(contexts: list[np.ndarray], horizon: int) -> list[tuple[np.ndarray, np.ndarray]]:
        q, _ = pipe.predict_quantiles(
            contexts,
            prediction_length=horizon,
            quantile_levels=list(f.QUANTILES),
            cross_learning=f.CROSS_LEARNING,
            batch_size=f.CHRONOS_BATCH_SIZE,
        )
        paths = [np.asarray(x, dtype=float).reshape(-1, horizon, len(f.QUANTILES))[0] for x in q]  # horizon x Q
        return [(f.point_from_quantiles(p.T, f.POINT), p) for p in paths]

    return predict


def _worker(out: Any, factory: str, batches: list[Batch], horizon: int, budget_s: float) -> None:
    """The candidate's own process: load the model, then one call per batch while the budget lasts."""
    start = time.monotonic()
    try:
        module, _, name = factory.partition(":")
        predict = getattr(importlib.import_module(module), name)()
    except Exception as exc:  # noqa: BLE001 (the candidate's failure, reported, never the run's)
        out.put(("failed", f"the model could not be loaded: {type(exc).__name__}: {exc}"))
        return
    for ids, contexts in batches:
        if time.monotonic() - start > budget_s:
            out.put(("budget", None))
            return
        try:
            paths = predict(contexts, horizon)
        except Exception as exc:  # noqa: BLE001
            out.put(("batch_failed", (ids, f"{type(exc).__name__}: {exc}")))
            continue
        out.put(("batch", (ids, [(np.asarray(p, float).tolist(), np.asarray(q, float).tolist()) for p, q in paths])))
    out.put(("done", None))


@dataclass
class CandidateRun:
    outcome: str  # completed | budget_exceeded | timeout | failed
    reason: str | None
    wall_s: float
    forecasts: dict[str, tuple[list[float], list[list[float]]]] = field(default_factory=dict)  # points, quantiles
    failed: dict[str, str] = field(default_factory=dict)  # branch -> why its batch failed


def run_candidate(
    batches: list[Batch],
    horizon: int,
    factory: str = DEFAULT_FACTORY,
    budget_s: float = BUDGET_S,
    timeout_s: float = TIMEOUT_S,
) -> CandidateRun:
    """B in its own spawned process under the budget and the hard timeout; whatever finished before the end is kept."""
    t0 = time.monotonic()
    ctx = mp.get_context("spawn")
    out = ctx.Queue()
    proc = ctx.Process(target=_worker, args=(out, factory, batches, horizon, budget_s), daemon=True)
    proc.start()
    run = CandidateRun("completed", None, 0.0)
    deadline = t0 + timeout_s
    try:
        while True:
            left = deadline - time.monotonic()
            if left <= 0:
                run.outcome, run.reason = "timeout", f"hard timeout after {timeout_s:g} s: the candidate was stopped"
                break
            try:
                kind, payload = out.get(timeout=min(left, 0.5))
            except queue_mod.Empty:
                if not proc.is_alive():
                    run.outcome, run.reason = "failed", f"the candidate process stopped (exit code {proc.exitcode})"
                    break
                continue
            if kind == "batch":
                ids, paths = payload
                run.forecasts.update({b: (p, q) for b, (p, q) in zip(ids, paths, strict=True)})
            elif kind == "batch_failed":
                ids, why = payload
                run.failed.update(dict.fromkeys(ids, why))
            elif kind == "budget":
                run.outcome, run.reason = "budget_exceeded", f"no new batch after the {budget_s:g} s budget"
                break
            elif kind == "failed":
                run.outcome, run.reason = "failed", str(payload)
                break
            else:  # done
                break
    finally:
        if proc.is_alive():
            proc.terminate()
        proc.join(5)
        if proc.is_alive():  # pragma: no cover (terminate is enough on the platforms we run)
            proc.kill()
            proc.join(1)
    run.wall_s = time.monotonic() - t0
    return run


def shadow_batches(
    frames: Mapping[str, pd.DataFrame],
    metas: Mapping[str, BranchMeta],
    origins: Mapping[str, pd.Timestamp],
    batch_size: int | None = None,
) -> tuple[list[Batch], dict[str, str]]:
    """Per training cutoff, every branch with a context (sorted ids, cut at the production batch size, so the
    cross-learning groups are the ones serving B would use), and the branches without one (fewer than 56 usable
    days) with that reason."""
    from engines.forecast.foundation import CHRONOS_BATCH_SIZE, FoundationForecasts

    size = batch_size or CHRONOS_BATCH_SIZE
    ctx_of = FoundationForecasts(MODEL, frames, metas, load=False)  # contexts only: never loads a model
    batches: list[Batch] = []
    not_eligible: dict[str, str] = {}
    for origin in sorted(set(origins.values())):
        ids, contexts = [], []
        for b in sorted(k for k, o in origins.items() if o == origin):
            c = ctx_of.context(b, origin)
            if c is None:
                not_eligible[b] = "fewer than 56 usable days at the training cutoff"
                continue
            ids.append(b)
            contexts.append(c)
        batches += [(ids[i : i + size], contexts[i : i + size]) for i in range(0, len(ids), size)]
    return batches, not_eligible


def _model_version() -> str:
    from engines.forecast.foundation import MODELS

    spec = MODELS[MODEL]
    try:
        lib = f"chronos-forecasting {version('chronos-forecasting')}"
    except PackageNotFoundError:
        lib = "chronos-forecasting (not installed)"
    return f"{lib}; {spec['repo']}@{spec['revision'][:12]}"


class ForecastShadowEngine(Engine):
    name = "forecast_shadow"
    version = "0.1.0"
    depends_on = ("forecast",)
    requires = ("sales",)
    result_kind = None  # C-021: nothing is published until .NET stores shadow results

    def __init__(
        self,
        factory: str = DEFAULT_FACTORY,
        budget_s: float | None = None,
        timeout_s: float | None = None,
        batch_size: int | None = None,
    ) -> None:
        """factory: "module:function" returning the predictor, loaded in the candidate's process (tests pass fakes)."""
        self.factory, self.batch_size = factory, batch_size
        self.budget_s = BUDGET_S if budget_s is None else budget_s
        self.timeout_s = TIMEOUT_S if timeout_s is None else timeout_s

    def run(self, ctx: RunContext) -> EngineOutput:
        from engines.forecast.foundation import CROSS_LEARNING, HORIZON, QUANTILES

        upstream = ctx.outputs.get("forecast")
        if upstream is None or upstream.result is None:
            return EngineOutput(status="skipped", warnings=["no production forecast in this run: nothing to shadow"])
        incumbent = upstream.result
        snap, m = ctx.snapshot, ctx.marts
        metas = branch_meta(snap)
        records: dict[str, dict[str, Any]] = {}
        frames: dict[str, pd.DataFrame] = {}
        origins: dict[str, pd.Timestamp] = {}
        for b in incumbent.get("branches", []):
            bid, cutoff = str(b["branch_id"]), str(b.get("training_cutoff"))
            records[bid] = {"branch_id": bid, "training_cutoff": cutoff}
            if b.get("status") == "excluded":
                records[bid].update(status="not_eligible", reason="excluded by the production data checks")
                continue
            frames[bid] = branch_frame(m.branch_daily, m.sales, bid, "net_sales", metas.get(bid, BranchMeta()))
            origins[bid] = pd.Timestamp(cutoff)
        batches, short = shadow_batches(frames, metas, origins, self.batch_size)
        for bid, why in short.items():
            records[bid].update(status="not_eligible", reason=why)
        run = run_candidate(batches, HORIZON, self.factory, self.budget_s, self.timeout_s) if batches else None
        for ids, _ in batches:
            for bid in ids:
                if run is not None and bid in run.forecasts:
                    points, quantiles = run.forecasts[bid]
                    days = pd.date_range(origins[bid] + pd.Timedelta(days=1), periods=HORIZON, freq="D")
                    records[bid].update(
                        status="scored",
                        reason=None,
                        points=[
                            {"date": d.date().isoformat(), "point": max(float(p), 0.0),
                             "quantiles": {str(level): max(float(v), 0.0) for level, v in zip(QUANTILES, q, strict=True)}}
                            for d, p, q in zip(days, points, quantiles, strict=True)
                        ],
                    )  # fmt: skip
                elif run is not None and bid in run.failed:
                    records[bid].update(status="failed", reason=run.failed[bid])
                elif run is not None and run.outcome == "failed":
                    records[bid].update(status="failed", reason=run.reason)
                else:
                    records[bid].update(status="timeout", reason=run.reason if run else "not run")
        payload = self._payload(ctx, incumbent, records, run, CROSS_LEARNING)
        cov = payload["coverage"]
        line = (
            f"chronos3 shadow: {cov['scored']}/{cov['eligible']} eligible branches scored ({cov['scored_share']:.0%}), "
            f"{cov['timed_out']} timed out, {cov['failed']} failed, {cov['not_eligible']} not eligible; "
            f"{payload['runtime']['outcome']} in {payload['runtime']['wall_s']:.1f} s (budget {self.budget_s:g} s, "
            f"hard timeout {self.timeout_s:g} s); kept in the run only (C-021 pending)"
        )
        log.info("%s [tenant %s, run %s]", line, snap.tenant_id, ctx.run_id)
        warnings = [line] + ([f"chronos3 shadow {run.outcome}: {run.reason}"] if run is not None and run.reason else [])
        return EngineOutput(status="completed", data={"chronos3_shadow": payload}, warnings=warnings)

    def _payload(
        self,
        ctx: RunContext,
        incumbent: Mapping[str, Any],
        records: Mapping[str, dict[str, Any]],
        run: CandidateRun | None,
        cross_learning: bool,
    ) -> dict[str, Any]:
        """forecast_shadow.v1 (docs/handoff/FORECAST_SHADOW.md)."""
        statuses = [r["status"] for r in records.values()]
        eligible = sum(s in ("scored", "timeout", "failed") for s in statuses)
        scored = statuses.count("scored")
        provenance = incumbent.get("provenance") or {}
        return {
            "contract_version": "forecast_shadow.v1",
            "tenant_id": ctx.snapshot.tenant_id,
            "run_id": ctx.run_id,
            "snapshot_id": ctx.snapshot.snapshot_id,
            "issued_at": datetime.now(timezone.utc).isoformat(),
            "engine_version": incumbent.get("engine_version"),
            "config_hash": provenance.get("config_hash"),
            "candidate": {
                "model": MODEL,
                "model_version": _model_version(),
                "strategy": "chronos3_all_eligible",
                "cross_learning": cross_learning,
            },  # fmt: skip
            "incumbent": {"strategy": "rule7", "run_id": incumbent.get("run_id")},
            "runtime": {
                "budget_s": self.budget_s,
                "hard_timeout_s": self.timeout_s,
                "wall_s": round(run.wall_s, 2) if run else 0.0,
                "outcome": run.outcome if run else "completed",
                "reason": run.reason if run else None,
            },
            "coverage": {
                "eligible": eligible,
                "scored": scored,
                "timed_out": statuses.count("timeout"),
                "failed": statuses.count("failed"),
                "not_eligible": statuses.count("not_eligible"),
                "scored_share": round(scored / eligible, 4) if eligible else 0.0,
            },
            "branches": [records[b] for b in sorted(records)],
        }


def engines_when_enabled(env: Mapping[str, str] | None = None) -> Sequence[Engine]:
    """The registry's hook: the shadow engine only when BE_FORECAST_CHRONOS3_SHADOW=1."""
    return [ForecastShadowEngine()] if enabled(os.environ if env is None else env) else []
