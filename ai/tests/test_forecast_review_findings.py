"""Task 2b (pre-launch hardening): review findings F3, F4, F5, F6, F9 and F15 (docs/plans/PRE_LAUNCH_HARDENING.md),
each reproduced by a test that fails on b14d8d3. SYNTHETIC data (eval/runtime_scale.py, seeded): mechanics only."""

from __future__ import annotations

import builtins
from datetime import timedelta

import pandas as pd
import pytest

from engines.forecast import parallel

pytest.importorskip("statsmodels")
pytest.importorskip("lightgbm")
pytestmark = pytest.mark.timeout(900)

MODELS = ("naive", "seasonal_naive", "weekday_mean_4w")


@pytest.fixture(scope="module")
def snap():
    from eval.runtime_scale import synthetic_snapshot

    return synthetic_snapshot(branches=3, days=120)


def _engine():
    from engines.forecast.engine import ForecastEngine
    from engines.forecast.models import CANDIDATES

    engine = ForecastEngine()
    engine.evaluated_models = tuple(CANDIDATES[n] for n in MODELS)
    return engine


def _run(engine, snapshot, **ctx):
    from engines.base import RunContext

    return engine.run(RunContext(run_id="r", snapshot=snapshot, outputs={}, **ctx))


# ---------------------------------------------------------------- F5: an optional target never discards net_sales
def test_a_failing_optional_target_keeps_the_finished_net_sales_forecast(snap, monkeypatch):
    engine = _engine()
    reference = _run(engine, snap)
    engine.targets = ("net_sales", "orders", "aov")
    real = type(engine)._forecast_target

    def orders_break(self, ctx, target, ids, metas):
        if target == "orders":
            raise RuntimeError("orders column corrupt")
        return real(self, ctx, target, ids, metas)

    monkeypatch.setattr(type(engine), "_forecast_target", orders_break)
    out = _run(engine, snap)
    assert out.result is not None and out.result["output_hash"] == reference.result["output_hash"]
    assert out.extra_results == []  # no orders, no aov: never half a set
    assert any("targets orders and aov not published: TARGET_FAILED: RuntimeError" in w for w in out.warnings)
    assert not any("orders column corrupt" in w for w in out.warnings)  # pre-launch 3 (A): the message stays in the log


# ---------------------------------------------------------------- F6: live accuracy never discards the forecast
class _Reader:
    def published_results(self, kind, **filters):
        return [{"target": "net_sales", "points": "not a list"}]  # a malformed stored result


def test_a_failing_live_accuracy_step_keeps_the_forecast(snap, monkeypatch):
    from engines.forecast import accuracy

    engine = _engine()
    reference = _run(engine, snap)
    engine.use_accuracy = True

    def broken(*a, **k):
        raise KeyError("issued_at")

    monkeypatch.setattr(accuracy, "score_published", broken)
    out = _run(engine, snap, results_reader=_Reader())
    assert out.result is not None and out.result["output_hash"] == reference.result["output_hash"]
    assert "accuracy" not in out.data and out.signals == []
    assert any(w.startswith("live accuracy: not scored (LIVE_ACCURACY_FAILED: KeyError") for w in out.warnings)


# ---------------------------------------------------------------- F3: a broken torch install
def test_a_broken_torch_install_turns_the_foundation_models_off_visibly(snap, monkeypatch):
    from engines.forecast import foundation

    real_import = builtins.__import__

    def broken_import(name, *a, **k):
        if name == "torch" or name.startswith("torch."):
            raise OSError("dlopen(libtorch_cpu.dylib): image not found")
        return real_import(name, *a, **k)

    import sys
    import types

    # CI has no foundation extra: stub chronos and tirex2 so only the (broken) torch import decides
    monkeypatch.setitem(sys.modules, "chronos", types.ModuleType("chronos"))
    monkeypatch.setitem(sys.modules, "tirex2", types.ModuleType("tirex2"))
    monkeypatch.setattr(builtins, "__import__", broken_import)
    assert foundation.available() is False
    assert "OSError" in (foundation.unavailable_reason() or "")
    engine = _engine()
    engine.use_foundation = True
    out = _run(engine, snap)  # before the fix the OSError stopped the whole forecast
    assert out.result is not None
    assert any("BE_FORECAST_FOUNDATION on but the foundation models cannot be used" in w and "OSError" in w
               for w in out.warnings)  # fmt: skip


# ---------------------------------------------------------------- F4: a foundation failure while redoing a branch
def _failing_predictor(contexts, horizon):
    raise RuntimeError("model crashed")


def test_a_foundation_failure_in_the_parent_reruns_the_branches_in_parallel_not_serially(monkeypatch):
    """Every foundation origin is missed in the workers (origins_for -> []), the parent redoes those branches and the
    model fails there: the branches are forecast again without it. Before the fix that second pass ran serially (a
    large tenant ran twice, the second time on one core); now it goes through the workers again. Same output as the
    serial run either way."""
    from engines.forecast import foundation
    from eval.runtime_scale import synthetic_snapshot

    snapshot = synthetic_snapshot(branches=4, days=120)
    monkeypatch.setattr(foundation, "available", lambda: True)
    for name in foundation.MODELS:
        monkeypatch.setitem(foundation.LOADERS, name, lambda: _failing_predictor)
    monkeypatch.setattr(parallel, "MIN_BRANCHES", 2)

    def run(workers):
        monkeypatch.setattr(parallel, "WORKERS", workers)
        engine = _engine()
        engine.use_foundation = True
        return _run(engine, snapshot)

    serial = run(1)
    calls = []
    real = parallel.forecast_branches
    monkeypatch.setattr(parallel, "origins_for", lambda cutoffs, first: [])
    monkeypatch.setattr(parallel, "forecast_branches", lambda *a, **k: calls.append(1) or real(*a, **k))
    par = run(2)
    assert len(calls) == 2  # the first pass, and the pass without the failed model: both in the workers
    assert par.result["branches"] == serial.result["branches"] and par.result["points"] == serial.result["points"]
    assert any("failed to forecast: FOUNDATION_FAILED: RuntimeError" in w for w in par.warnings)
    assert not any("model crashed" in w for w in par.warnings)  # pre-launch 3 (A): the message stays in the log


# ---------------------------------------------------------------- F9: Saudi moon sightings stay Saudi
def test_saudi_moon_sightings_do_not_move_egypt_or_the_uae(monkeypatch, tmp_path):
    from data import calendar as cal
    from engines.forecast import calendar_features as cf
    from engines.forecast.closures import BranchMeta

    ramadan_1447 = cal.umm_al_qura_month_start(1447, 9)
    shifted = ramadan_1447 + timedelta(days=1)
    overrides = tmp_path / "sa_overrides.csv"
    row = {"event": "ramadan", "hijri_year": "1447", "month_start": str(shifted),
           "announced_at": "2026-02-17T20:00:00+03:00", "source": "test"}  # fmt: skip
    header = cal.OVERRIDES.read_text().splitlines()[0].split(",")  # the committed file's columns, in its order
    overrides.write_text(",".join(header) + "\n" + ",".join(row[c] for c in header) + "\n")
    monkeypatch.setattr(cal, "OVERRIDES", overrides)
    start, end = pd.Timestamp(ramadan_1447) - pd.Timedelta(days=3), pd.Timestamp(ramadan_1447) + pd.Timedelta(days=3)

    monkeypatch.setattr(cf, "CALENDAR", True)  # the inputs themselves (pre-launch 3, B: no force= bypass any more)

    def first_ramadan_day(country):
        f = cf.features_for(BranchMeta(country=country), start, end, as_of=None)
        return f.index[f["ramadan"] == 1].min().date()

    assert first_ramadan_day("SA") == shifted  # the Saudi announcement moves Saudi branches
    for country in ("EG", "AE"):
        assert first_ramadan_day(country) == ramadan_1447  # their own authority's date is not the Saudi one


# ---------------------------------------------------------------- F15: a container CPU limit
def test_the_worker_count_respects_a_container_cpu_limit(monkeypatch):
    monkeypatch.setattr(parallel, "_affinity_cpus", lambda: 16)
    monkeypatch.setattr(parallel, "_cgroup_cpu_limit", lambda: 2.5)  # docker --cpus=2.5
    assert parallel._cpus() == 3  # rounded up: 2.5 CPUs keep 3 processes busy part of the time
    assert parallel.auto_workers(memory_gb=64) == 2  # one core left to the parent
    monkeypatch.setattr(parallel, "_cgroup_cpu_limit", lambda: None)  # no limit (max): the machine's CPUs
    assert parallel._cpus() == 16


@pytest.mark.parametrize(
    ("text", "expected"),
    [("200000 100000\n", 2.0), ("150000 100000", 1.5), ("max 100000", None), ("", None), ("garbage", None)],
)
def test_cgroup_cpu_max_is_parsed(tmp_path, monkeypatch, text, expected):
    f = tmp_path / "cpu.max"
    f.write_text(text)
    monkeypatch.setattr(parallel, "CPU_MAX_FILES", (str(f), str(tmp_path / "missing")))
    assert parallel._cgroup_cpu_limit() == expected


@pytest.mark.parametrize(("quota", "expected"), [("50000", 0.5), ("400000", 4.0), ("-1", None)])
def test_cgroup_v1_quota_is_read_when_there_is_no_v2_file(tmp_path, monkeypatch, quota, expected):
    (tmp_path / "quota").write_text(quota + "\n")
    (tmp_path / "period").write_text("100000\n")
    monkeypatch.setattr(parallel, "CPU_MAX_FILES", (str(tmp_path / "no-v2"),))
    monkeypatch.setattr(parallel, "CPU_V1_FILES", (str(tmp_path / "quota"), str(tmp_path / "period")))
    assert parallel._cgroup_cpu_limit() == expected


# ---------------------------------------------------------------- Chronos-3 batch isolation: stated, not defaulted
def test_chronos3_gets_cross_learning_and_batch_size_explicitly(monkeypatch):
    """The real model's isolation is measured by eval/foundation_isolation.py (needs the weights, not in CI). Here: the
    engine states both settings to the library instead of relying on its defaults, and they are in the config hash."""
    import sys
    import types

    import numpy as np

    from engines.forecast import foundation, versioning

    calls = []

    class Pipe:
        def predict_quantiles(self, contexts, **kwargs):
            calls.append(kwargs)
            shape = (1, kwargs["prediction_length"], len(foundation.QUANTILES))
            return [np.full(shape, float(i)) for i in range(len(contexts))], None

    fake = types.ModuleType("chronos")
    fake.Chronos3Pipeline = types.SimpleNamespace(from_pretrained=lambda *a, **k: Pipe())
    monkeypatch.setitem(sys.modules, "chronos", fake)
    monkeypatch.setitem(sys.modules, "torch", types.SimpleNamespace(set_num_threads=lambda n: None))
    predict = foundation._chronos3()
    paths = predict([np.ones(60, dtype=np.float32), np.ones(70, dtype=np.float32)], 14)
    assert len(paths) == 2 and paths[1].shape == (14,)
    assert calls[-1]["cross_learning"] is True and calls[-1]["batch_size"] == foundation.CHRONOS_BATCH_SIZE == 128
    before = versioning.config_hash()
    monkeypatch.setattr(foundation, "CROSS_LEARNING", False)
    predict([np.ones(60, dtype=np.float32)], 14)
    assert calls[-1]["cross_learning"] is False
    assert foundation.config()["cross_learning"] is False and versioning.config_hash() != before
    assert foundation.cross_learning_from({}) is True  # 0.14.0 behaviour until Mohamed decides
    assert foundation.cross_learning_from({"BE_FORECAST_FOUNDATION_CROSS_LEARNING": "0"}) is False
    with pytest.raises(ValueError, match="must be 0 or 1"):
        foundation.cross_learning_from({"BE_FORECAST_FOUNDATION_CROSS_LEARNING": "off"})


# ---------------------------------------------------------------- F14: the calendar tables are in the config hash
def test_a_new_calendar_row_changes_the_config_hash(monkeypatch, tmp_path):
    """The pooled model takes calendar inputs with BE_FORECAST_CALENDAR=0 too, so a moon-sighting row entered by an
    operator changes forecasts: the config hash must change with it."""
    import shutil

    from data import calendar as cal
    from engines.forecast import versioning

    tables = tmp_path / "calendars"
    shutil.copytree(cal.TABLES, tables)
    monkeypatch.setattr(cal, "TABLES", tables)
    before_version, before_hash = cal.calendar_version(), versioning.config_hash()
    assert before_version.startswith("cal-") and versioning.config()["calendar_tables"] == before_version
    with open(tables / "sa_overrides.csv", "a") as f:
        f.write("ramadan,1448,2027-02-09,2027-02-07T20:00:00+03:00,test announcement\n")
    assert cal.calendar_version() != before_version and versioning.config_hash() != before_hash
    assert cal.calendar_version(tables) == cal.calendar_version()  # same tables, same version
