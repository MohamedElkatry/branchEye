"""Task 1 (pre-launch hardening): a failure in one branch stays in that branch in the parallel path too, as in the
serial loop; a dead worker loses no branch; a failure shared by every branch still fails the run, visibly.

Before this fix the worker called forecast_branch, not safe_forecast_branch: from MIN_BRANCHES (8) branches up, one
branch's error stopped the whole tenant (review finding 1, parallel.py:188), and a killed worker did too (finding 2,
parallel.py:302). The faults come from tests/forecast_faults.py, switched by environment variables that the spawned
workers inherit. SYNTHETIC data (eval/runtime_scale.py, seeded), baselines only: mechanics, not accuracy."""

from __future__ import annotations

import os

import pandas as pd
import pytest

from engines.forecast import parallel

pytest.importorskip("statsmodels")
pytest.importorskip("lightgbm")
pytestmark = pytest.mark.timeout(900)

MODELS = ("naive", "seasonal_naive", "weekday_mean_4w")  # registered baselines: fast, and the workers rebuild them
DAYS = 120


@pytest.fixture(scope="module")
def snapshots():
    from eval.runtime_scale import synthetic_snapshot

    return {n: synthetic_snapshot(branches=n, days=DAYS) for n in (7, 8, 9)}


@pytest.fixture
def faults(monkeypatch):
    """Clean fault switches, the test process marked as the parent, and the real 8-branch parallel threshold."""
    for k in ("BE_TEST_FAIL_BRANCHES", "BE_TEST_KILL_BRANCH", "BE_TEST_BREAK_WORKERS", "BE_TEST_FAIL_CHECKS"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("BE_TEST_PARENT_PID", str(os.getpid()))
    monkeypatch.setattr(parallel, "MIN_BRANCHES", 8)
    return monkeypatch


def _run(snap, workers: int, monkeypatch):
    from engines.base import RunContext
    from engines.forecast.models import CANDIDATES
    from tests.forecast_faults import FaultEngine

    monkeypatch.setattr(parallel, "WORKERS", workers)
    parallel.last_run.clear()
    engine = FaultEngine()
    engine.evaluated_models = tuple(CANDIDATES[n] for n in MODELS)
    return engine.run(RunContext(run_id="r", snapshot=snap, outputs={}))


def _ids(snap) -> list[str]:
    return sorted(snap.tables["sales-lines"]["branch_id"].astype(str).unique())


def _failed(out) -> list[str]:
    return [b["branch_id"] for b in out.result["branches"] if any("forecast failed" in r for r in b["reasons"])]


def _numbers(out) -> tuple[list, list]:
    """What a forecast says: every branch row and every point, in published order (no run time, no warnings)."""
    return out.result["branches"], out.result["points"]


@pytest.mark.parametrize("n", [7, 8, 9])
def test_one_failing_branch_is_isolated_at_7_8_and_9_branches(snapshots, faults, n) -> None:
    snap = snapshots[n]
    bad = _ids(snap)[n // 2]
    faults.setenv("BE_TEST_FAIL_BRANCHES", bad)
    serial = _run(snap, 1, faults)
    par = _run(snap, 2, faults)
    if n < 8:
        assert not parallel.last_run  # below the threshold the run stays serial: the same guarantee as before
    else:
        assert parallel.last_run["workers"] == 2 and parallel.last_run["lost"] == 0
    assert _failed(par) == [bad]
    row = next(b for b in par.result["branches"] if b["branch_id"] == bad)
    assert row["status"] == "excluded" and "forecast failed: BRANCH_FORECAST_FAILED: RuntimeError" in row["reasons"]
    assert not any("injected failure" in r for r in row["reasons"])  # pre-launch 3 (A): the message stays in the log
    assert not [p for p in par.result["points"] if p["branch_id"] == bad]  # no number for the failed branch
    assert sum(b["status"] != "excluded" for b in par.result["branches"]) == n - 1
    assert _numbers(par) == _numbers(serial) and par.warnings == serial.warnings
    assert any(w.startswith(f"branch {bad} not forecast") for w in par.warnings)


def test_several_failing_branches_are_each_isolated(snapshots, faults) -> None:
    snap = snapshots[9]
    bad = _ids(snap)[::3]  # 3 of 9
    faults.setenv("BE_TEST_FAIL_BRANCHES", ",".join(bad))
    serial, par = _run(snap, 1, faults), _run(snap, 2, faults)
    assert _failed(par) == bad and _numbers(par) == _numbers(serial) and par.warnings == serial.warnings


def test_every_branch_failing_still_fails_the_run_in_parallel(snapshots, faults) -> None:
    snap = snapshots[8]
    faults.setenv("BE_TEST_FAIL_BRANCHES", ",".join(_ids(snap)))
    with pytest.raises(RuntimeError, match="every branch failed"):
        _run(snap, 2, faults)
    assert parallel.last_run["workers"] == 2  # it went through the workers, and still failed visibly


def test_without_failures_parallel_equals_serial_in_branch_order(snapshots, faults) -> None:
    snap = snapshots[9]
    serial, par = _run(snap, 1, faults), _run(snap, 2, faults)
    assert parallel.last_run["workers"] == 2
    assert _numbers(par) == _numbers(serial) and par.warnings == serial.warnings
    assert [b["branch_id"] for b in par.result["branches"]] == _ids(snap)  # deterministic: sorted branch ids
    assert par.result["output_hash"] == serial.result["output_hash"]
    # Task 2, mixed day states through both paths: br000 is empty on Fridays (undeclared: suspected closure); no
    # branch declares hours, so every other day's schedule is unknown
    fridays = [p for p in par.result["points"] if p["branch_id"] == "br000" and pd.Timestamp(p["date"]).weekday() == 4]
    assert fridays and {p["day_status"] for p in fridays} == {"suspected_closure"}
    assert {p["day_status"] for p in par.result["points"]} == {"suspected_closure", "schedule_unknown"}


def test_a_dead_worker_loses_no_branch(snapshots, faults) -> None:
    snap = snapshots[9]
    reference = _run(snap, 1, faults)
    victim = _ids(snap)[2]
    faults.setenv("BE_TEST_KILL_BRANCH", victim)
    par = _run(snap, 2, faults)
    lost = parallel.last_run["lost"]
    assert lost >= 1  # the dead worker's branch, and whatever the broken pool had not returned
    assert _numbers(par) == _numbers(reference)  # every branch forecast, with the serial run's numbers
    moved = [w for w in par.warnings if "a parallel worker stopped (BrokenProcessPool" in w]
    assert len(moved) == lost and any(w.startswith(f"branch {victim} forecast in the parent") for w in moved)


def test_workers_that_cannot_start_fall_back_to_the_parent_visibly(snapshots, faults) -> None:
    snap = snapshots[8]
    reference = _run(snap, 1, faults)
    faults.setenv("BE_TEST_BREAK_WORKERS", "1")
    par = _run(snap, 2, faults)
    assert parallel.last_run["lost"] == 8
    assert _numbers(par) == _numbers(reference)
    assert sum("a parallel worker stopped" in w for w in par.warnings) == 8  # said for every branch, not hidden


def test_a_dependency_broken_everywhere_fails_the_run(snapshots, faults) -> None:
    """Workers cannot start AND the parent's forecasts fail too (a broken install): the run fails, not N silent
    exclusions."""
    snap = snapshots[8]
    faults.setenv("BE_TEST_BREAK_WORKERS", "1")
    faults.setenv("BE_TEST_FAIL_BRANCHES", ",".join(_ids(snap)))
    with pytest.raises(RuntimeError, match="every branch failed"):
        _run(snap, 2, faults)


def test_a_failed_pooled_prefit_is_left_to_the_branch_that_needs_it(faults) -> None:
    """A pooled origin whose fit fails in a prefit worker is counted and not preloaded; fitting it on demand meets the
    same error, as in the serial run (it is then a failed candidate or an excluded branch, never a lost tenant)."""
    from tests.forecast_faults import FaultPooled

    pool = FaultPooled({}, {})
    origins = [pd.Timestamp("2026-11-01"), pd.Timestamp("2026-11-08")]
    phases = parallel.prefit([pool], origins, workers=2)
    assert phases["prefit_failed"] == len(origins)  # one prefit task per origin and pool
    assert pool.fitted() == {}
    with pytest.raises(RuntimeError, match="injected pooled fit failure"):
        pool.fit_origin(origins[0], parallel._objectives(pool))


# ---------------------------------------------------------------- A1 (launch audit, 26 Dec): the data check itself
@pytest.mark.parametrize("n, workers", [(7, 1), (9, 2)])  # the serial loop, and the parallel path's pre-check
def test_a_data_check_that_crashes_on_one_branch_excludes_only_that_branch(snapshots, faults, n, workers) -> None:
    """At 9ddaa44 the crash escaped: the parallel path checks every branch before any isolation (parallel.py:315),
    and safe_forecast_branch's own handler ran the same check again (engine.py:455), so one branch failed the tenant."""
    snap = snapshots[n]
    ids = _ids(snap)
    bad = ids[n // 2]
    faults.setenv("BE_TEST_FAIL_CHECKS", bad)
    out = _run(snap, workers, faults)
    rows = {b["branch_id"]: b for b in out.result["branches"]}
    assert out.status == "completed" and sorted(rows) == ids
    assert rows[bad]["status"] == "excluded"
    assert rows[bad]["reasons"] == ["forecast failed: DATA_CHECK_FAILED: ValueError"]  # pre-launch 3 (A): no message
    assert {b for b, r in rows.items() if r["status"] == "excluded"} == {bad}
    assert {p["branch_id"] for p in out.result["points"]} == set(ids) - {bad}
    assert any(bad in w and "DATA_CHECK_FAILED" in w for w in out.warnings)
    faults.delenv("BE_TEST_FAIL_CHECKS")
    clean = _run(snap, workers, faults)  # the other branches are forecast exactly as without the fault
    assert [p for p in out.result["points"]] == [p for p in clean.result["points"] if p["branch_id"] != bad]


def test_a_data_check_crashing_on_every_branch_fails_the_run_visibly(snapshots, faults) -> None:
    from engines.forecast.data_checks import CHECK_FAILED
    from engines.forecast.engine import FAILED

    assert CHECK_FAILED.startswith(FAILED)  # so a crashed check counts as a failed branch, never a silent skip
    snap = snapshots[9]
    faults.setenv("BE_TEST_FAIL_CHECKS", ",".join(_ids(snap)))
    with pytest.raises(RuntimeError, match="every branch failed.*DATA_CHECK_FAILED: ValueError"):
        _run(snap, 2, faults)
