"""Branches in parallel inside one forecast job (BE_FORECAST_WORKERS); the published output is the serial run's.

    BE_FORECAST_WORKERS   "auto" (default since 21 Dec 2026, Mohamed): from CPU and memory (auto_workers). "1":
                          serial, as before. N: N worker processes. Runs with fewer than MIN_BRANCHES branches stay
                          serial (spawning costs more).

How the work splits, so every branch gets exactly the serial run's forecasts, intervals and scores:
1. The pools (pooled LightGBM, foundation models; one fit per origin over ALL branches) are fitted first, once per
   origin, on the weekly grids behind each branch's cutoff (origins_for): the selection, holdout, live and Tweedie
   power-fold origins, and the calibration origins CALIBRATION_OFFSET_DAYS before. The foundation models run in this
   process (torch, its own threads; loaded once per run, never in a worker) while the workers fit the pooled origins.
2. Each worker gets the run's frames, pools (with their fits), switches and cold-start inputs once, then forecasts
   branches with the same `forecast_branch` code. A pooled origin it was not given is fitted on demand (LightGBM is
   deterministic: one thread, fixed seed); a foundation origin it was not given is recorded, and that branch is
   forecast again here in the parent, which loads the model like the serial run.
3. A foundation model that fails while fitted in step 1 is a failed candidate for every branch (the workers get the
   recorded failure). A failure while redoing a branch here makes the whole target run serially, so no branch serves
   a model the run reports as not used (engine._forecast_branches).
4. Failures stay where they happen, as in the serial run. Every branch, in a worker or here, goes through
   engine.safe_forecast_branch: an unexpected error excludes that branch with its reason, and the others go on (every
   branch failing still fails the engine). The data checks run here first go through data_checks.safe_check_branch,
   so a check that crashes on one branch excludes only that branch too. A pooled origin whose prefit fails is not
   preloaded: the branch that needs it fits it on demand, as the serial run does. A worker that dies
   (BrokenProcessPool: killed, out of memory) loses no branch: the branches it had not returned are forecast here,
   each with a warning. A failure shared by every branch (a broken install) then fails every branch here too, so it
   still fails the run, visibly.
Spawned processes, not forked: torch and OpenMP are not fork-safe, and macOS does not allow it. Not part of the
config hash: the output does not depend on it (tests/test_forecast_parallel.py).
"""

from __future__ import annotations

import importlib
import math
import multiprocessing
import os
import pickle
import sys
import time
from collections.abc import Iterable, Mapping, Sequence
from concurrent.futures import Future, ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool
from dataclasses import is_dataclass
from types import SimpleNamespace
from typing import Any

import pandas as pd

from contracts import failures

MIN_BRANCHES = 8
PARENT_GB = 3.0  # the parent: both foundation models, the snapshot and every branch's frame
WORKER_GB = 0.5  # one worker: pandas, statsmodels, LightGBM, the run's frames and pool fits (about 0.3 GB measured)


CPU_MAX_FILES = ("/sys/fs/cgroup/cpu.max",)  # cgroup v2: "<quota> <period>" or "max <period>"
CPU_V1_FILES = ("/sys/fs/cgroup/cpu/cpu.cfs_quota_us", "/sys/fs/cgroup/cpu/cpu.cfs_period_us")


def _affinity_cpus() -> int:
    if hasattr(os, "sched_getaffinity"):
        return len(os.sched_getaffinity(0))
    return os.cpu_count() or 1


def _cgroup_cpu_limit() -> float | None:
    """The container's CPU limit in CPUs (docker --cpus, a Kubernetes limit), or None when there is none (F15)."""
    for path in CPU_MAX_FILES:
        try:
            parts = open(path).read(256).split()  # noqa: SIM115 (one read, bounded: a one-line kernel file)
        except OSError:
            continue
        if len(parts) == 2 and parts[0].isdigit() and parts[1].isdigit() and int(parts[1]) > 0:
            return int(parts[0]) / int(parts[1])
        return None  # "max": no limit, or a line we do not understand
    try:
        quota, period = (int(open(p).read(64).strip()) for p in CPU_V1_FILES)  # noqa: SIM115 (bounded)
    except (OSError, ValueError):
        return None
    return quota / period if quota > 0 and period > 0 else None


def _cpus() -> int:
    """CPUs this process may use: its affinity, capped by a container CPU limit (rounded up). Before F15 a container
    limited to 2 CPUs on a 16-core host started 15 workers that fought for 2 CPUs."""
    cpus = _affinity_cpus()
    limit = _cgroup_cpu_limit()
    return max(1, min(cpus, math.ceil(limit))) if limit else cpus


def _memory_gb() -> float:
    """The container's memory limit when there is one (cgroup v2, then v1), else the machine's memory."""
    limits = []
    for path in ("/sys/fs/cgroup/memory.max", "/sys/fs/cgroup/memory/memory.limit_in_bytes"):
        try:
            raw = open(path).read().strip()  # noqa: SIM115 (one read)
        except OSError:
            continue
        if raw.isdigit() and int(raw) < 2**60:
            limits.append(int(raw))
    try:
        limits.append(os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES"))
    except (ValueError, OSError, AttributeError):
        pass
    return min(limits) / 2**30 if limits else 8.0


def auto_workers(cpus: int | None = None, memory_gb: float | None = None) -> int:
    """One core left to the parent; the parent's memory first, then WORKER_GB per worker; at least 1."""
    cpus = _cpus() if cpus is None else cpus
    memory_gb = _memory_gb() if memory_gb is None else memory_gb
    return max(1, min(cpus - 1, int((memory_gb - PARENT_GB) / WORKER_GB)))


def parse_workers(env: Mapping[str, str]) -> int:
    raw = env.get("BE_FORECAST_WORKERS", "auto").strip().lower()
    if raw == "auto":
        return auto_workers()
    if not raw.isdigit() or int(raw) < 1:
        raise ValueError(f"BE_FORECAST_WORKERS must be 'auto' or a whole number of at least 1, not {raw!r}")
    return int(raw)


WORKERS = parse_workers(os.environ)


def workers_for(branches: int, configured: int | None = None) -> int:
    n = WORKERS if configured is None else configured
    return 1 if branches < MIN_BRANCHES else max(1, min(n, branches))


def origins_for(cutoffs: Iterable[pd.Timestamp], first: pd.Timestamp) -> list[pd.Timestamp]:
    """Every origin the branches' backtests, intervals and Tweedie folds ask the pools for: the weekly grid back from
    each cutoff and from CALIBRATION_OFFSET_DAYS before it, down to the first day with two of each weekday."""
    from engines.forecast.data_checks import MIN_OBSERVED_DAYS
    from engines.forecast.intervals import CALIBRATION_OFFSET_DAYS

    earliest = pd.Timestamp(first) + pd.Timedelta(days=MIN_OBSERVED_DAYS - 1)
    out: set[pd.Timestamp] = set()
    for cut in {pd.Timestamp(c) for c in cutoffs}:
        for offset in (0, CALIBRATION_OFFSET_DAYS):
            o = cut - pd.Timedelta(days=offset)
            while o >= earliest:
                out.add(o)
                o -= pd.Timedelta(days=7)
    return sorted(out)


# ---------------------------------------------------------------- what a worker needs from the parent


def _switches() -> dict[str, dict[str, Any]]:
    """The forecast modules' settings as they are in this process (environment, decisions, test patches): upper-case
    module values that are plain data. Registries (dicts, lists) are left alone: imports rebuild them."""
    plain = (bool, int, float, str, type(None), tuple, frozenset)
    out: dict[str, dict[str, Any]] = {}
    for name, module in list(sys.modules.items()):
        if module is None or not (name == "engines.forecast" or name.startswith("engines.forecast.")):
            continue
        values = {}
        for k, v in vars(module).items():
            if k.isupper() and (isinstance(v, plain) or (is_dataclass(v) and not isinstance(v, type))):
                try:
                    pickle.dumps(v)
                except Exception:  # noqa: BLE001, S112 (a value that cannot travel is rebuilt by the import)
                    continue
                values[k] = v
        out[name] = values
    return out


def _apply_switches(switches: Mapping[str, Mapping[str, Any]]) -> None:
    for name, values in switches.items():
        module = importlib.import_module(name)
        for k, v in values.items():
            setattr(module, k, v)


_STATE: dict[str, Any] = {}
_STATE_LIMITS: list[Any] = []  # the worker's thread limit, kept alive for the worker's life
last_run: dict[str, int] = {}  # the last parallel run in this process: workers, origins, branches, redone (eval)


def _spawn(workers: int, initializer: Any, *initargs: Any) -> ProcessPoolExecutor:
    ctx = multiprocessing.get_context("spawn")
    return ProcessPoolExecutor(max_workers=workers, mp_context=ctx, initializer=initializer, initargs=initargs)


def _init(state: dict[str, Any]) -> None:
    """`state` arrives as the pool's initializer argument: multiprocessing carries it to the spawned worker."""
    # one BLAS / OpenMP thread per worker: N workers already fill the cores; without this every worker started a
    # thread per core and they fought for them (24 branches ran slower in parallel than serially, 20 Dec 2026).
    # The limit only reaches libraries already loaded, so the numeric packages are imported first: on Linux scipy
    # brings its own OpenBLAS and LightGBM its own OpenMP (21 Dec 2026: 9 workers x 18 threads in the image).
    import lightgbm  # noqa: F401
    import scipy.linalg  # noqa: F401
    import statsmodels.tsa.statespace.sarimax  # noqa: F401
    from threadpoolctl import threadpool_limits

    _STATE_LIMITS.append(threadpool_limits(limits=1))
    _apply_switches(state.pop("switches"))
    failures.set_run_context(*state.pop("run", (None, None)))  # a failure logged here names the parent's run
    if "engine" in state:  # the engine class, with the parent's candidates by name (they hold closures)
        from engines.forecast.models import CANDIDATES

        engine = state["engine"]()
        engine.evaluated_models = tuple(CANDIDATES[n] for n in state.pop("models"))
        state["engine"] = engine
    _STATE.clear()
    _STATE.update(state)


def _fit_pooled(task: tuple[int, pd.Timestamp]) -> tuple[int, dict]:
    import warnings

    i, origin = task
    pool = _STATE["pooled"][i]
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        pool.fit_origin(origin, _STATE["objectives"][i])
    return i, {k: v for k, v in pool.fitted().items() if k[0] == origin}


def _branch(branch_id: str) -> tuple[str, Any, set[tuple[str, pd.Timestamp]]]:
    from engines.forecast.closures import BranchMeta

    s = _STATE
    for m in s["members"]:
        m.missed.clear()
    out = s["engine"].safe_forecast_branch(  # as the serial loop: one branch's error excludes only that branch
        s["ctx"],
        branch_id,
        s["metas"].get(branch_id, BranchMeta()),
        s["pools"],
        s["cold"],
        s["target"],
        s["frames"][branch_id],
    )
    missed = {(m.name, o) for m in s["members"] for o in m.missed}
    return branch_id, out, missed


# ---------------------------------------------------------------- the parent


def _members(pools: Sequence[Any]) -> list[Any]:
    from engines.forecast.blend import BlendForecasts
    from engines.forecast.foundation import FoundationForecasts

    members = [p for p in pools if isinstance(p, FoundationForecasts)]
    members += [m for p in pools if isinstance(p, BlendForecasts) for m in p.members if m not in members]
    return members


def _objectives(pool: Any) -> tuple[str, ...]:
    """The pooled objectives worth fitting at every grid origin: with Tweedie, its powers (every grid origin is a
    power fold of a later one); L2 only where chosen, so it is left to the worker that needs it."""
    objectives = tuple(pool.objectives())
    return objectives[1:] if pool.options.tweedie and len(objectives) > 1 else objectives


def prefit(pools: Sequence[Any], origins: list[pd.Timestamp], workers: int) -> dict[str, int]:
    """Step 1 (module doc): pooled origins in the workers while the foundation models run here. Returns seconds:
    the foundation fits, and the wait for the pooled fits after them."""
    import warnings

    from engines.forecast.baselines import ModelError
    from engines.forecast.pooled import PooledLightGBM

    pooled = [p for p in pools if isinstance(p, PooledLightGBM)]
    futures: list[Future] = []
    executor = None
    if pooled and origins:
        objectives = [_objectives(p) for p in pooled]
        state = {"pooled": pooled, "objectives": objectives, "switches": _switches(), "run": failures.current_run()}
        executor = _spawn(workers, _init, state)
        futures = [executor.submit(_fit_pooled, (i, o)) for o in origins for i in range(len(pooled))]
    t0 = time.perf_counter()
    failed = 0
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            for m in _members(pools):
                for o in origins:
                    try:
                        m.fit_origin(o)
                    except ModelError:  # recorded on the member: a failed candidate for every branch
                        break
        t1 = time.perf_counter()
        for f in futures:
            try:
                i, fits = f.result()
            except Exception:  # noqa: BLE001 (the fit's own error or a dead worker: not preloaded, so the branch that
                failed += 1  # needs this origin fits it on demand and meets the same error as the serial run; counted)
                continue
            pooled[i].preload(fits)
    finally:
        if executor is not None:
            executor.shutdown(cancel_futures=True)
    return {"foundation_s": round(t1 - t0), "pooled_wait_s": round(time.perf_counter() - t1), "prefit_failed": failed}


def forecast_branches(
    engine: Any,
    ctx: Any,
    ids: list[str],
    metas: Mapping[str, Any],
    pools: Sequence[Any],
    cold: Any,
    target: str,
    frames: Mapping[str, pd.DataFrame],
    workers: int,
) -> list[tuple[Any, list[Any], list[str]]]:
    """forecast_branch for every branch in `ids` order, in `workers` processes (module doc)."""
    from engines.forecast.closures import BranchMeta
    from engines.forecast.data_checks import safe_check_branch, trained_cutoff

    window_end = ctx.snapshot.window[1]
    cutoffs, firsts = [], []
    for b in ids:
        check = safe_check_branch(frames[b], window_end, metas.get(b, BranchMeta()), b)  # a crash excludes only b
        if check.status != "excluded" and not check.day_class.empty:
            cutoffs.append(pd.Timestamp(trained_cutoff(check.day_class, window_end)))
            firsts.append(check.day_class.index.min())

    def here(b: str) -> Any:  # one branch in this process, isolated like the serial loop
        return engine.safe_forecast_branch(ctx, b, metas.get(b, BranchMeta()), pools, cold, target, frames[b])

    if not cutoffs:
        return [here(b) for b in ids]
    origins = origins_for(cutoffs, min(firsts))
    t0 = time.perf_counter()
    phases = prefit(pools, origins, workers)
    t1 = time.perf_counter()

    members = _members(pools)
    light = SimpleNamespace(marts=None, snapshot=SimpleNamespace(window=ctx.snapshot.window))
    state = {
        "engine": type(engine),
        "models": model_names(engine),
        "ctx": light,
        "metas": dict(metas),
        "pools": list(pools),
        "members": members,
        "cold": cold,
        "target": target,
        "frames": dict(frames),
        "switches": _switches(),
        "run": failures.current_run(),
    }
    results: dict[str, Any] = {}
    redo: list[str] = []
    stopped: BrokenProcessPool | None = None
    try:
        with _spawn(workers, _init, state) as executor:
            for branch_id, out, missed in executor.map(_branch, ids, chunksize=1):
                results[branch_id] = out
                if missed:
                    redo.append(branch_id)
    except BrokenProcessPool as exc:  # a worker died (step 4 of the module doc): its branches are forecast here
        stopped = exc
    for b in redo:  # a foundation origin the grid did not cover: forecast here, loading the model like the serial run
        results[b] = here(b)
    lost = [b for b in ids if b not in results]
    for b in lost:
        branch, points, notes = here(b)
        why = f"branch {b} forecast in the parent: a parallel worker stopped ({type(stopped).__name__}: {stopped})"
        results[b] = (branch, points, [*notes, why])
    t2 = time.perf_counter()
    last_run.clear()
    last_run.update(workers=workers, origins=len(origins), branches=len(ids), redone=len(redo), lost=len(lost),
                    prefit_s=round(t1 - t0), **phases, branches_s=round(t2 - t1))  # fmt: skip
    return [results[b] for b in ids]


def model_names(engine: Any) -> list[str] | None:
    """The engine's candidates by name when each is the registered one (a worker rebuilds them from the registry);
    None otherwise (a test's ad hoc model): then the run stays serial."""
    from engines.forecast.models import CANDIDATES

    names = [m.name for m in engine.evaluated_models]
    return names if all(CANDIDATES.get(n) is m for n, m in zip(names, engine.evaluated_models, strict=True)) else None


def picklable(*objects: Any) -> bool:
    try:
        pickle.dumps(objects)
    except Exception:  # noqa: BLE001 (any object that cannot travel keeps the run serial)
        return False
    return True
