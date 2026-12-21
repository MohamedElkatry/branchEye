"""Parallel branch runs inside one forecast job (BE_FORECAST_WORKERS): the same output as the serial run, the worker
count from CPU and memory, and one failing branch never stopping the others.

SYNTHETIC data (eval/runtime_scale.py, seeded) and a deterministic stand-in foundation predictor: these check the
mechanics, not accuracy. The worker processes are real (spawned), so the run goes through pickling and re-import."""

from __future__ import annotations

from collections.abc import Iterator

import numpy as np
import pandas as pd
import pytest

from engines.forecast import parallel

pytest.importorskip("statsmodels")
pytest.importorskip("lightgbm")


def test_worker_setting_and_the_safe_default() -> None:
    assert parallel.parse_workers({}) == parallel.auto_workers()  # on by default (Mohamed, 21 Dec 2026)
    assert parallel.parse_workers({"BE_FORECAST_WORKERS": "1"}) == 1  # the override back to serial
    assert parallel.parse_workers({"BE_FORECAST_WORKERS": "4"}) == 4
    assert parallel.parse_workers({"BE_FORECAST_WORKERS": "auto"}) >= 1
    for bad in ("0", "-2", "many", "1.5"):
        with pytest.raises(ValueError, match="BE_FORECAST_WORKERS"):
            parallel.parse_workers({"BE_FORECAST_WORKERS": bad})
    # one core is left to the parent, and the parent's share of memory (foundation models) comes off first
    assert parallel.auto_workers(cpus=4, memory_gb=64) == 3
    budget = (7.7 - parallel.PARENT_GB) / parallel.WORKER_GB
    assert parallel.auto_workers(cpus=18, memory_gb=7.7) == int(budget)
    assert parallel.auto_workers(cpus=1, memory_gb=64) == 1
    assert parallel.auto_workers(cpus=18, memory_gb=1.0) == 1  # never below one
    # few branches: serial (spawning workers costs more than it saves)
    assert parallel.workers_for(parallel.MIN_BRANCHES - 1, configured=8) == 1
    assert parallel.workers_for(50, configured=8) == 8
    assert parallel.workers_for(parallel.MIN_BRANCHES, configured=64) == parallel.MIN_BRANCHES


def test_origins_are_the_weekly_grids_behind_each_cutoff() -> None:
    from engines.forecast.intervals import CALIBRATION_OFFSET_DAYS

    cut = pd.Timestamp("2024-06-30")
    out = parallel.origins_for([cut, cut], pd.Timestamp("2024-01-01"))
    assert cut in out and cut - pd.Timedelta(days=CALIBRATION_OFFSET_DAYS) in out
    assert cut - pd.Timedelta(days=7) in out and cut - pd.Timedelta(days=1) not in out
    assert out == sorted(set(out)) and min(out) >= pd.Timestamp("2024-01-01")


def test_no_explicit_unpickling_in_the_parallel_module() -> None:
    """The worker state reaches the spawned workers as pool initializer arguments (multiprocessing carries them),
    so no pickle.load / loads is in our code (bandit B301 in CI's security job, 21 Dec 2026)."""
    import ast
    import inspect

    tree = ast.parse(inspect.getsource(parallel))
    calls = [
        n.func.attr
        for n in ast.walk(tree)
        if isinstance(n, ast.Call)
        and isinstance(n.func, ast.Attribute)
        and n.func.attr in {"load", "loads"}
        and isinstance(n.func.value, ast.Name)
        and n.func.value.id == "pickle"
    ]
    assert calls == []


def _worker_threads() -> list[tuple[str, int]]:
    from threadpoolctl import threadpool_info

    return [(i["filepath"], i["num_threads"]) for i in threadpool_info()]


def test_a_worker_runs_every_thread_pool_with_one_thread() -> None:
    """Including the BLAS / OpenMP libraries loaded after the limit was first set (unpickling the state imports
    scipy, statsmodels and LightGBM; on Linux scipy brings its own OpenBLAS). Without it 9 workers each ran 18
    BLAS threads in the image and 24 branches did not finish in 90 minutes (21 Dec 2026)."""
    with parallel._spawn(1, parallel._init, {"switches": {}}) as executor:
        pools = executor.submit(_worker_threads).result()
    assert pools and all(n == 1 for _, n in pools), pools


def _fake_predictor(contexts: list[np.ndarray], horizon: int) -> list[np.ndarray]:
    """Deterministic: the mean of each same weekday over the last 4 weeks (NaN-safe)."""
    out = []
    for c in contexts:
        tail = np.asarray(c[-28:], dtype=float)
        by_day = [np.nanmean(tail[i::7]) if np.isfinite(tail[i::7]).any() else 0.0 for i in range(7)]
        out.append(np.array([by_day[h % 7] for h in range(horizon)], dtype=float))
    return out


@pytest.fixture(scope="module")
def runs() -> Iterator[dict[str, object]]:
    """The same snapshot forecast serially and with 2 workers; pooled, foundation (stand-in) and bias on."""
    from engines.base import RunContext
    from engines.forecast import bias, foundation
    from engines.forecast.engine import ForecastEngine
    from eval.runtime_scale import synthetic_snapshot

    snap = synthetic_snapshot(branches=5, days=200)
    out: dict[str, object] = {}
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(bias, "ENABLED", True)
        mp.setattr(foundation, "available", lambda: True)
        for name in foundation.MODELS:
            mp.setitem(foundation.LOADERS, name, lambda: _fake_predictor)
        mp.setattr(parallel, "MIN_BRANCHES", 2)

        def run(workers: int, run_id: str = "r") -> object:
            mp.setattr(parallel, "WORKERS", workers)
            engine = ForecastEngine()
            engine.use_pool = engine.use_foundation = True
            return engine.run(RunContext(run_id=run_id, snapshot=snap, outputs={}))

        parallel.last_run.clear()
        out["serial"] = run(1)
        assert not parallel.last_run  # serial: the workers never started
        out["parallel"] = run(2)
        out["stats"] = dict(parallel.last_run)
        # every foundation origin missed in the workers: those branches are redone in the parent, same output
        mp.setattr(parallel, "origins_for", lambda cutoffs, first: [])
        out["missed"] = run(2)
        out["missed_stats"] = dict(parallel.last_run)
        mp.undo()  # origins_for back; the rest set again for the threaded run
        mp.setattr(bias, "ENABLED", True)
        mp.setattr(foundation, "available", lambda: True)
        for name in foundation.MODELS:
            mp.setitem(foundation.LOADERS, name, lambda: _fake_predictor)
        mp.setattr(parallel, "MIN_BRANCHES", 2)
        # the API runs engines in a thread-pool thread (sync FastAPI endpoint): the workers start from there too
        import threading

        box: dict[str, object] = {}
        t = threading.Thread(target=lambda: box.update(result=run(2)))
        t.start()
        t.join()
        out["threaded"], out["threaded_stats"] = box["result"], dict(parallel.last_run)
    yield out


def _same(result: dict) -> dict:
    """The result without the time it was made (run.created_at)."""
    return {**result, "run": {k: v for k, v in result["run"].items() if k != "created_at"}}


def test_parallel_output_equals_the_serial_run(runs) -> None:
    serial, par = runs["serial"], runs["parallel"]
    assert serial.result is not None and par.result is not None
    served = {b["model"] for b in serial.result["branches"] if b["status"] != "excluded"}
    assert served and len(serial.result["points"]) > 0
    assert _same(par.result) == _same(serial.result)  # every branch, point, interval, score; the output hash
    assert par.warnings == serial.warnings
    stats = runs["stats"]
    assert stats["workers"] == 2 and stats["branches"] == 5 and stats["origins"] > 0 and stats["redone"] == 0


def test_parallel_from_a_thread_pool_thread_as_the_api_runs_it(runs) -> None:
    assert runs["threaded_stats"]["workers"] == 2
    assert _same(runs["threaded"].result) == _same(runs["serial"].result)


def test_foundation_origins_missed_in_workers_are_redone_in_the_parent(runs) -> None:
    assert runs["missed_stats"]["redone"] > 0
    assert _same(runs["missed"].result) == _same(runs["serial"].result)


def test_one_failing_branch_is_reported_and_the_others_finish(snapshot, monkeypatch) -> None:
    from engines.base import RunContext
    from engines.forecast import engine as eng

    real, calls = eng.backtest_branch, []

    def flaky(*a, **k):  # the first branch that reaches the backtest fails with an unexpected error
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("unexpected column")
        return real(*a, **k)

    monkeypatch.setattr(eng, "backtest_branch", flaky)
    out = eng.ForecastEngine().run(RunContext(run_id="r", snapshot=snapshot, outputs={}))
    failed = [b for b in out.result["branches"] if any("forecast failed: RuntimeError" in r for r in b["reasons"])]
    assert len(failed) == 1 and failed[0]["status"] == "excluded"
    assert any(b["status"] != "excluded" for b in out.result["branches"])
    assert any(f"branch {failed[0]['branch_id']}" in w and "forecast failed" in w for w in out.warnings)


def test_every_branch_failing_fails_the_engine(snapshot, monkeypatch) -> None:
    from engines.base import RunContext
    from engines.forecast import engine as eng

    def broken(*a, **k):
        raise RuntimeError("broken install")

    monkeypatch.setattr(eng, "backtest_branch", broken)
    with pytest.raises(RuntimeError, match="every branch failed"):
        eng.ForecastEngine().run(RunContext(run_id="r", snapshot=snapshot, outputs={}))
