"""Public forecast benchmarks: the engine on Sandwich and Recruit, prequential (forecast plan step 1).

    python -m eval.forecast_benchmark run --dataset sandwich --part dev
    python -m eval.forecast_benchmark run --dataset recruit --part dev
    python -m eval.forecast_benchmark report            # rebuilds the report from saved results, no recompute
    python -m eval.forecast_benchmark run --dataset sandwich --part test --final   # step 12, keys in test_freeze.json

At each weekly origin the UNCHANGED ForecastEngine.forecast_branch sees the canonical daily rows up to that origin
only. No sales lines and nothing declared (BranchMeta()), so a day without data is `missing`, never 0. Its
published 14 days are scored against the actuals that exist, next to seasonal naive and the best eligible baseline
fitted on the same usable history, with the engine's own MASE scale. Recruit's visitors go through the engine's
net_sales column inside this runner only; the report says "visitors".

Every number is "public benchmark, not client accuracy". The test window runs at step 12 only, for the two engine keys
named in eval/benchmarks/test_freeze.json: v0.7.1 (the before), then the final engine (the after), once each. Recruit's
test stores never overlap a development run's; Sandwich is a time split (same stores, later dates). No model or rule
may be tuned on the test (CLAUDE.md rule 7). Sample sizes are fixed in SAMPLES.
"""

from __future__ import annotations

import argparse
import dataclasses
import hashlib
import importlib
import inspect
import json
import shutil
import subprocess
import time
import warnings
from collections.abc import Callable, Iterator
from contextlib import contextmanager, nullcontext
from concurrent.futures import ProcessPoolExecutor
from datetime import UTC, date, datetime
from functools import lru_cache, partial
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pandas as pd

from eval.benchmarks import common, recruit, sandwich
from eval.benchmarks.common import LABEL, Benchmark, Part

RESULTS = common.EXTERNAL / "results"  # git-ignored: rows hold the datasets' actuals
REPORT = common.ROOT / "docs" / "review" / "PUBLIC_DATA_BACKTEST.md"
LOADERS: dict[str, Callable[[], Benchmark]] = {"sandwich": sandwich.load, "recruit": recruit.load}
PRIMARY_TARGET = {"sandwich": "net_sales", "recruit": "orders"}
COUNTRY = {"sandwich": "US", "recruit": "JP"}  # step 4: the calendar the engine gets (holidays: the dataset's list)
# fixed in code, so every engine is developed and tested on the same stores (D15: at least 100 per sample)
SAMPLES: dict[str, int | None] = {"sandwich": None, "recruit": 200}
FREEZE = common.ROOT / "eval" / "benchmarks" / "test_freeze.json"  # committed: the two keys allowed on the test
MAX_TEST_RUNS = 2  # hard limit in code, whatever the freeze file says
SAMPLE_SEED = 20261216
BOOTSTRAP = 2000
PROCESSES = 16  # parallelism only: does not change any result
_POOLS: list[Any] = []  # step 7/7b: this worker's models fitted once per origin (pooled, foundation), when on


# ---------------------------------------------------------------- engine versions (step 12: the frozen v0.7.1 run)
# The final harness drives older engines too (the `before` run of the frozen test, FORECAST_COMPLETE.md step 12):
# it passes an argument or builds a field only where that engine version has it, and treats a module it lacks as off.
def _supported_kwargs(fn: Callable[..., Any], **kwargs: Any) -> dict[str, Any]:
    params = inspect.signature(fn).parameters
    return {k: v for k, v in kwargs.items() if k in params}


def _supported(cls: Any, **kwargs: Any) -> Any:
    names = {f.name for f in dataclasses.fields(cls)}
    return cls(**{k: v for k, v in kwargs.items() if k in names})


def _optional_module(name: str) -> Any:
    """engines.forecast.<name>, or a stand-in with the switch off when this engine version has no such module."""
    try:
        return importlib.import_module(f"engines.forecast.{name}")
    except ModuleNotFoundError:
        return SimpleNamespace(ENABLED=False, NAME=name)


# ---------------------------------------------------------------- one branch at one origin
def evaluate_branch(
    branch_id: str, series: pd.Series, origin: date, country: str | None = None, holidays: tuple[date, ...] = ()
) -> dict[str, Any]:
    """The unchanged engine on `series` (date -> value, days with data only) up to `origin`, plus seasonal naive
    and the best eligible baseline on the same usable history. Model warnings are silenced for this call only."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return _evaluate_branch(branch_id, series, origin, country, holidays)


def _evaluate_branch(
    branch_id: str, series: pd.Series, origin: date, country: str | None, holidays: tuple[date, ...]
) -> dict[str, Any]:
    from engines.forecast.backtest import HORIZON_DAYS
    from engines.forecast.baselines import ModelError
    from engines.forecast.closures import BranchMeta
    from engines.forecast.data_checks import branch_frame, check_branch
    from engines.forecast.engine import ForecastEngine
    from engines.forecast.metrics import mase_scale
    from engines.forecast.models import CANDIDATES, SEASONAL_NAIVE

    known = series[series.index <= pd.Timestamp(origin)].dropna()
    meta = _supported(BranchMeta, country=country, holidays=holidays)  # no payday: unknown in these datasets
    daily = pd.DataFrame({"business_date": known.index, "branch_id": branch_id, "net_sales": known.to_numpy()})
    window = (known.index.min().date(), origin)
    marts = SimpleNamespace(branch_daily=daily, sales=None)
    ctx = SimpleNamespace(marts=marts, snapshot=SimpleNamespace(window=window))
    misses = sum(getattr(p, "misses", 0) for p in _POOLS)
    t0 = time.perf_counter()
    # forecast_branch reads only ctx.marts.branch_daily / .sales and ctx.snapshot.window, so a stand-in context
    # feeds it canonical rows without changing the engine. Step 5 (per-target engine) gives it a plain entry point.
    # step 7: the pooled model sees every store of the run, but only origins up to this one (pool_until)
    engine = ForecastEngine()
    extra = _supported_kwargs(engine.forecast_branch, pools=_POOLS, pool_until=pd.Timestamp(origin))
    branch, points, _ = engine.forecast_branch(ctx, branch_id, meta, **extra)  # type: ignore[arg-type]
    runtime = time.perf_counter() - t0

    summary: dict[str, Any] = {
        "branch_id": branch_id,
        "origin": pd.Timestamp(origin),
        "status": branch.status,
        "served": branch.model,
        "decision": branch.selection.decision if branch.selection else None,
        "intervals_accepted": bool(branch.intervals and branch.intervals.accepted),
        "best_baseline": None,
        "runtime_s": round(runtime, 2),
        "foundation_misses": sum(getattr(p, "misses", 0) for p in _POOLS) - misses,  # origins skipped (not preloaded)
    }
    if not points:
        return {"rows": pd.DataFrame(), "branch": summary}

    frame = branch_frame(daily, None, branch_id, "net_sales", meta)
    usable = check_branch(frame, origin, meta).usable(frame)
    cutoff = pd.Timestamp(branch.training_cutoff)  # the engine's own trained cutoff
    sn = SEASONAL_NAIVE.forecast(usable, [], cutoff, HORIZON_DAYS)["point"]
    baselines = [
        c
        for c in (branch.selection.candidates if branch.selection else [])
        if c.model_kind == "baseline" and c.eligible and c.selection_mase is not None
    ]
    best_name = min(baselines, key=lambda c: (c.selection_mase, c.method)).method if baselines else "seasonal_naive"
    best = sn
    if best_name != "seasonal_naive":
        try:
            best = CANDIDATES[best_name].forecast(usable, [], cutoff, HORIZON_DAYS)["point"]
        except ModelError:  # the comparator can't fit the live history: compare with seasonal naive instead
            best_name = f"seasonal_naive ({best_name} failed)"
    summary["best_baseline"] = best_name
    pooled_pts = pd.Series(dtype=float)  # the pooled model on its own, for information (step 7)
    for p in _POOLS:
        if p.name == "pooled_lightgbm":
            try:
                pooled_pts = p.model_for(branch_id, cutoff).forecast(usable, [], cutoff, HORIZON_DAYS)["point"]
            except ModelError:
                pass
    rows = pd.DataFrame([p.model_dump() for p in points])
    rows["date"] = pd.to_datetime(rows["date"])
    # when the engine's cutoff is before the origin (the origin day has no usable data) it forecasts from the day
    # after its cutoff: only origin+1 .. origin+14 count, with the horizon measured from the origin
    o = pd.Timestamp(origin)
    rows = rows[(rows["date"] > o) & (rows["date"] <= o + pd.Timedelta(days=HORIZON_DAYS))]
    summary["cutoff_before_origin"] = cutoff < o
    rows = rows.assign(
        branch_id=branch_id,
        origin=o,
        horizon=(rows["date"] - o).dt.days,
        seasonal_naive=rows["date"].map(sn),
        best_baseline_point=rows["date"].map(best),
        pooled_point=rows["date"].map(pooled_pts),
        scale=mase_scale(usable),
    )
    return {"rows": rows[ROW_COLUMNS], "branch": summary}


ROW_COLUMNS = [
    "branch_id", "origin", "date", "horizon", "point", "lower", "upper",
    "seasonal_naive", "best_baseline_point", "pooled_point", "scale",
]  # fmt: skip


# ---------------------------------------------------------------- datasets, samples, execution
@lru_cache(maxsize=2)
def benchmark(name: str) -> Benchmark:
    return LOADERS[name]()


def store_series(b: Benchmark, target: str) -> dict[str, pd.Series]:
    """branch_id -> date-indexed values of `target` (days with data only), built once per run."""
    return {
        str(bid): pd.Series(g[target].to_numpy(dtype=float), index=pd.DatetimeIndex(g["date"])).dropna()
        for bid, g in b.daily.groupby("branch_id")
    }


def stores_for(name: str, part: Part) -> list[str]:
    """Sandwich: all stores. Recruit: two disjoint seeded samples of SAMPLES[name] stores (dev, test), drawn among
    stores whose first KNOWN target value leaves room for a development origin (data up to dev_end only)."""
    b = benchmark(name)
    eligible = sorted(
        s
        for s, v in store_series(b, PRIMARY_TARGET[name]).items()
        if len(v) and common.origins(v.index.min().date(), b.split, "dev")
    )
    n = SAMPLES[name]
    if n is None:
        return eligible
    dev, test = common.sample_pair(eligible, n, SAMPLE_SEED)
    return dev if part == "dev" else test


def _worker(task: tuple[Any, ...]) -> dict[str, Any]:
    """One store-origin: (branch_id, series, origin[, country, holidays]). An exception is recorded as that
    store-origin's status, never fatal to the run."""
    branch_id, series, origin, *calendar = task
    try:
        return evaluate_branch(branch_id, series, origin, *calendar)
    except Exception as exc:  # noqa: BLE001 - recorded per task and reported; the other tasks must survive
        status = f"error: {type(exc).__name__}: {exc}"[:300]
        return {
            "rows": pd.DataFrame(),
            "branch": {"branch_id": branch_id, "origin": pd.Timestamp(origin), "status": status},
        }


def combine(results: list[dict[str, Any]]) -> tuple[pd.DataFrame, pd.DataFrame]:
    parts = [r["rows"] for r in results if not r["rows"].empty]
    rows = pd.concat(parts, ignore_index=True) if parts else pd.DataFrame(columns=ROW_COLUMNS)
    return rows, pd.DataFrame([r["branch"] for r in results])


def _set_pool(
    frames: dict[str, pd.DataFrame],
    metas: dict[str, Any],
    fits: dict | None = None,
    foundation_fits: dict | None = None,
    *,
    orders: dict[str, pd.DataFrame] | None = None,
    orders_fits: dict | None = None,
) -> None:
    """Process initializer (step 7/7b/5a): this worker's pooled, foundation and orders x AOV models over the run's
    stores, with the fits made earlier (a foundation model is loaded in a worker only for an origin that was not
    fitted first). `orders`: the stores' orders frames, only when the orders x AOV candidate is on."""
    decompose, foundation, pooled = (_optional_module(n) for n in ("decompose", "foundation", "pooled"))
    blend = _optional_module("blend")

    _POOLS.clear()
    if pooled.ENABLED:
        _POOLS.append(pooled.PooledLightGBM(frames, metas))
        _POOLS[-1].preload(fits or {})
    if foundation.ENABLED or blend.ENABLED:
        members = []
        for name in foundation.MODELS:
            members.append(foundation.FoundationForecasts(name, frames, metas, load=False))  # never torch in a worker
            members[-1].preload({k: v for k, v in (foundation_fits or {}).items() if k[1] == name})
        _POOLS.extend(members if foundation.ENABLED else [])
        if blend.ENABLED and pooled.ENABLED:
            _POOLS.append(blend.BlendForecasts(_POOLS[0], members))
    if decompose.ENABLED and orders is not None:
        _POOLS.append(decompose.OrdersTimesAOV(orders, frames, metas))
        _POOLS[-1].preload(orders_fits or {})


def _fit_origin(origin: pd.Timestamp, kind: str = "pooled_lightgbm") -> dict:
    """Fit this worker's pool named `kind` (its candidate name) at one origin; its fits there."""
    p = next(p for p in _POOLS if p.name == kind)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        p.fit_origin(origin)
    return {k: v for k, v in p.fitted().items() if k[0] == origin}


def fit_pool(kind: str, init: Callable[[], None], origins: list[pd.Timestamp], processes: int) -> dict:
    """Every origin of one pooled model (`kind`), fitted once, in parallel; `init` sets up each worker's pools."""
    t0 = time.perf_counter()
    fits: dict = {}
    with ProcessPoolExecutor(max_workers=processes, initializer=init) as pool:
        for part_fits in pool.map(partial(_fit_origin, kind=kind), origins, chunksize=1):
            fits.update(part_fits)
    print(f"{kind}: {len(origins)} origins in {time.perf_counter() - t0:.0f} s", flush=True)
    return fits


def foundation_cache_key(frames: dict[str, pd.DataFrame]) -> str:
    """Model settings and data behind cached foundation forecasts. A setting enters the key only when it is not the
    default it had when the cache files were written (the median point, cross_learning on, Chronos batch size 128), so
    existing files stay valid and a run with another setting never reuses them (Task 2b: an off run would otherwise
    have read the on forecasts)."""
    from engines.forecast import foundation

    point = getattr(foundation, "POINT", "median")  # engines before 0.13.0 have the median only
    key: list[Any] = [foundation.MODELS, foundation.CONTEXT_DAYS] + ([point] if point != "median" else [])
    if not getattr(foundation, "CROSS_LEARNING", True):
        key.append({"cross_learning": False})
    if getattr(foundation, "CHRONOS_BATCH_SIZE", 128) != 128:
        key.append({"chronos_batch_size": foundation.CHRONOS_BATCH_SIZE})
    h = hashlib.sha256(json.dumps(key, sort_keys=True).encode())  # the median keeps the 0.10.0 cache files
    for b in sorted(frames):
        h.update(b.encode() + pd.util.hash_pandas_object(frames[b]["value"]).to_numpy().tobytes())
    return h.hexdigest()[:16]


def fit_foundation(frames: dict[str, pd.DataFrame], metas: dict[str, Any], origins: list[pd.Timestamp]) -> dict:
    """Every origin of every foundation model, in this process (torch uses its own threads), one batch per origin.
    Cached on disk under RESULTS (git-ignored) by model, revision, context length, stores and data: a second run on
    the same data (another switch) reuses the forecasts instead of recomputing them. Deterministic either way."""
    import pickle

    from engines.forecast import foundation
    from engines.forecast.foundation import FoundationForecasts

    cache = RESULTS / ".foundation_cache" / f"{foundation_cache_key(frames)}.pkl"
    fits: dict = pickle.loads(cache.read_bytes()) if cache.exists() else {}  # written by this function only
    for name in foundation.MODELS:
        t0 = time.perf_counter()
        fm = FoundationForecasts(name, frames, metas)
        fm.preload({k: v for k, v in fits.items() if k[1] == name})
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            for o in origins:
                fm.fit_origin(o)
        fits.update(fm.fitted())
        print(f"{name}: {len(origins)} origins in {time.perf_counter() - t0:.0f} s", flush=True)
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_bytes(pickle.dumps(fits))
    return fits


def pool_inputs(
    name: str, series: dict[str, pd.Series], stores: list[str], until: pd.Timestamp
) -> tuple[dict[str, pd.DataFrame], dict[str, Any]]:
    """The pooled model's view of the run: the run's stores only (never another sample's), data up to the last
    origin of the run (`until`), the same BranchMeta the engine gets per store."""
    from engines.forecast.closures import BranchMeta
    from engines.forecast.data_checks import branch_frame

    pooled = _optional_module("pooled")

    b = benchmark(name)
    weather = store_weather(name) if getattr(getattr(pooled, "OPTIONS", None), "weather", False) else {}
    frames, metas = {}, {}
    for s in stores:
        known = series[s][series[s].index <= until].dropna()
        meta = _supported(BranchMeta, country=COUNTRY[name], holidays=tuple(b.holidays), weather=weather.get(s))
        daily = pd.DataFrame({"business_date": known.index, "branch_id": s, "net_sales": known.to_numpy()})
        frames[s], metas[s] = branch_frame(daily, None, s, "net_sales", meta), meta
    return frames, metas


@lru_cache(maxsize=2)
def store_weather(name: str) -> dict[str, pd.DataFrame]:
    """Daily weather per store where the dataset has it (Sandwich: observed, so its gain is an upper bound)."""
    if name != "sandwich":
        print(f"weather is on but {name} has no weather: the weather columns stay unknown (NaN)", flush=True)
        return {}
    return sandwich.weather()


def pool_origins(origins: list[date], first: date) -> list[pd.Timestamp]:
    """Every origin a store-origin run can ask the pooled models for: the weekly grid back from each benchmark
    origin (selection, holdout, Tweedie power folds) and the calibration origins 3 days before (intervals.py), for
    a cutoff on the origin or the day before. Any other origin is fitted on demand
    in the worker (pooled LightGBM) or skipped there (foundation models: counted, `foundation_misses`)."""
    from engines.forecast.data_checks import MIN_OBSERVED_DAYS
    from engines.forecast.intervals import CALIBRATION_OFFSET_DAYS

    last = pd.Timestamp(max(origins))
    earliest = pd.Timestamp(first) + pd.Timedelta(days=MIN_OBSERVED_DAYS - 1)
    out = set()
    for offset in (0, 1, CALIBRATION_OFFSET_DAYS, CALIBRATION_OFFSET_DAYS + 1):
        o = last - pd.Timedelta(days=offset)
        while o >= earliest:
            out.add(o)
            o -= pd.Timedelta(days=7)
    return sorted(out)


def execute(name: str, part: Part, target: str, stores: list[str], processes: int) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Each task carries its own store series, so workers never reload the dataset. With the pooled model on (step 7),
    every origin is fitted once first (in parallel) and the store-origin workers start with those fits."""
    decompose, foundation, pooled = (_optional_module(n) for n in ("decompose", "foundation", "pooled"))
    use_foundation = foundation.ENABLED or _optional_module("blend").ENABLED  # the blend needs the foundation fits

    b = benchmark(name)
    series = store_series(b, target)
    tasks = []
    for s in stores:
        tasks += [
            (s, series[s], o, COUNTRY[name], tuple(b.holidays))
            for o in common.origins(series[s].index.min().date(), b.split, part)
        ]
    init: dict[str, Any] = {}
    # step 5a: orders x AOV needs net_sales and orders (Recruit has no money): elsewhere it does not run, and says so
    use_orders = decompose.ENABLED and target == "net_sales" and "orders" in b.daily.columns
    if decompose.ENABLED and not use_orders:
        print(f"orders x AOV is on but {name} has no net sales and orders: not run", flush=True)
    if pooled.ENABLED or use_foundation or use_orders:
        until = pd.Timestamp(max(t[2] for t in tasks))
        frames, metas = pool_inputs(name, series, stores, until)
        orders = pool_inputs(name, store_series(b, "orders"), stores, until)[0] if use_orders else None
        first = min(series[s].index.min() for s in stores).date()
        origins = pool_origins([t[2] for t in tasks], first)
        fits = fit_pool(pooled.NAME, partial(_set_pool, frames, metas), origins, processes) if pooled.ENABLED else {}
        foundation_fits = fit_foundation(frames, metas, origins) if use_foundation else {}
        orders_fits = (
            fit_pool(decompose.NAME, partial(_set_pool, frames, metas, orders=orders), origins, processes)
            if use_orders
            else {}
        )
        init = dict(
            initializer=partial(_set_pool, frames, metas, fits, foundation_fits, orders=orders, orders_fits=orders_fits)
        )
    with ProcessPoolExecutor(max_workers=processes, **init) as pool:
        results = list(pool.map(_worker, tasks, chunksize=1))
    rows, branches = combine(results)
    return attach_actuals(rows, b, target), branches


def attach_actuals(rows: pd.DataFrame, b: Benchmark, target: str) -> pd.DataFrame:
    """Actual value where the day has data; NaN (not scored) otherwise. Segment from the public-holiday weeks."""
    actual = b.daily.set_index(["branch_id", "date"])[target]
    weeks = common.holiday_weeks(b.holidays)
    idx = pd.MultiIndex.from_arrays([rows["branch_id"], rows["date"]])
    segments = {d: common.segment(d.date(), weeks) for d in rows["date"].unique()}
    # only days the engine itself would score: a 0 or negative day without a confirmed genuine zero is not usable
    values = actual.reindex(idx).to_numpy()
    return rows.assign(actual=np.where(values > 0, values, np.nan), segment=rows["date"].map(segments))


# The engine's main modules: engines/forecast and what engine.py imports directly (not the full transitive closure;
# data/quality.py, contracts/signals.py and clients stay out, as they don't shape a forecast from canonical rows). The
# benchmark harness is NOT the engine: at step 12 the "before" run uses a worktree at the v0.7.1 commit (sharing the
# main checkout's data and results through BE_EXTERNAL_DIR), so its key matches whatever the harness becomes.
ENGINE_SOURCES = (
    "engines/forecast",
    "engines/base.py",
    "contracts/results.py",
    "contracts/data.py",
    "contracts/common.py",
    "data/snapshot.py",
)


def _config(folder: Path) -> dict[str, Any]:
    return json.loads((folder / "config.json").read_text())


def _git(*args: str) -> str:
    try:
        return subprocess.run(["git", *args], cwd=common.ROOT, capture_output=True, text=True, check=True).stdout
    except (subprocess.CalledProcessError, FileNotFoundError) as exc:
        raise SystemExit(f"the engine fingerprint needs a git checkout with git on PATH ({exc})") from None


def tracked_engine_files() -> list[Path]:
    """The engine's .py files that git knows of or would add (tracked, plus untracked and not ignored), and that
    exist on disk. Untracked files count, so a new module the engine imports changes the key on a dev run too."""
    out = _git("ls-files", "--cached", "--others", "--exclude-standard", "--", *ENGINE_SOURCES)
    return sorted({common.ROOT / f for f in out.splitlines() if f.endswith(".py") and (common.ROOT / f).is_file()})


def dirty_engine_files() -> list[str]:
    """Untracked or modified files in the engine's import closure: a test run refuses them."""
    return [line[3:] for line in _git("status", "--porcelain", "--", *ENGINE_SOURCES).splitlines()]


def engine_source_sha256() -> str:
    """sha256 of the engine's tracked source files. Library versions are recorded in config.json and pinned by
    uv.lock; they are not part of the key."""
    h = hashlib.sha256()
    for f in tracked_engine_files():
        h.update(str(f.relative_to(common.ROOT)).encode() + b"\0" + f.read_bytes() + b"\0")
    return h.hexdigest()


def check_source_unchanged(before: str, after: str) -> None:
    """Workers import the engine from disk when they start: refuse results if the code changed during the run."""
    if after != before:
        raise SystemExit("the engine source changed during the run: results not saved")


def check_libraries(name: str, key: str, now: dict[str, str]) -> None:
    """A test run uses exactly the library versions this key's development run recorded, and every model library
    is installed: otherwise a broken or different environment would spend the once-only slot."""
    if missing := sorted(k for k, v in now.items() if v == "not installed"):
        raise SystemExit(f"model libraries not installed: {missing} (install the ml extra)")
    for p in dev_runs(name, key):
        recorded = _config(p).get("libraries")
        if recorded is not None and recorded != now:
            raise SystemExit(f"library versions differ from the development run of {key}: {recorded} vs {now}")


def engine_key(source_sha: str | None = None) -> str:
    """Engine version - config hash - source fingerprint. Results are kept per key, so a later engine never
    overwrites the v0.7.1 baseline; the test window accepts only the keys in the freeze file."""
    from engines.forecast.engine import ForecastEngine
    from engines.forecast.versioning import config_hash

    sha = source_sha or engine_source_sha256()
    return f"{ForecastEngine.version}-{config_hash()[:8]}-{sha[:8]}"


def result_dir(name: str, part: Part, target: str, key: str) -> Path:
    return RESULTS / f"{name}_{part}_{target}_{key}"


def result_dirs(pattern: str) -> list[Path]:
    """Results folders matching `pattern`. A `.partial` folder (a run killed while writing) never counts."""
    if not RESULTS.exists():
        return []
    return sorted(p for p in RESULTS.glob(pattern) if p.is_dir() and not p.name.endswith(".partial"))


def finished_runs(pattern: str) -> list[Path]:
    return [p for p in result_dirs(pattern) if (p / "config.json").exists()]


def dev_runs(name: str, key: str = "*") -> list[Path]:
    return finished_runs(f"{name}_dev_*_{key}")


def _key_of(folder: Path) -> str:
    return folder.name.rsplit("_", 1)[1]


def check_test_stores(name: str, stores: list[str]) -> None:
    """Refuse a test run whose stores overlap the stores ANY development run of this dataset used, whatever the
    engine, or when no development run exists."""
    devs = [_config(p) for p in dev_runs(name)]
    if not devs:
        raise SystemExit(f"no development run for {name}: test stores are checked against it")
    if SAMPLES[name] is None:
        return  # a time split (Sandwich): the test uses the same stores on later dates, by design
    if any("stores" not in d for d in devs):
        raise SystemExit(f"a development run of {name} has no store list: cannot check the test stores against it")
    used = set().union(*(d["stores"] for d in devs))
    if overlap := sorted(used & set(stores)):
        raise SystemExit(f"test stores overlap development stores ({len(overlap)}, e.g. {overlap[:3]})")


def _claim(name: str, key: str) -> Path:
    return RESULTS / f".claim-{name}-{key}"


def _used_test_keys(name: str) -> set[str]:
    """Keys with a finished test result or a claim (a run started) for this dataset, any target."""
    prefix = _claim(name, "").name
    claimed = {p.name.removeprefix(prefix) for p in RESULTS.glob(prefix + "*")} if RESULTS.exists() else set()
    return {_key_of(p) for p in result_dirs(f"{name}_test_*")} | claimed


def _refuse_if_used(name: str, key: str, others: set[str]) -> None:
    if key in others:
        raise SystemExit(f"the {name} test window has already been run or is running for {key}: never again")
    if len(others) >= MAX_TEST_RUNS:
        raise SystemExit(f"the {name} test window has been run for {sorted(others)}: at most twice")


def guard_test_window(name: str, key: str) -> None:
    """The test window runs only after the step 12 freeze sets `after` in the committed freeze file, and only for its
    two keys: `before` (v0.7.1) first, then `after` (the final engine, with a development run on every dataset).
    Once per key and at most twice per dataset, whatever the file says later."""
    freeze = json.loads(FREEZE.read_text())
    before, after = freeze["before"], freeze.get("after")
    if after is None:
        raise SystemExit("no test run before the step 12 freeze sets `after` in " + FREEZE.name)
    if key not in {before, after}:
        raise SystemExit(f"engine {key} is not in the test freeze ({FREEZE.name}: before={before}, after={after})")
    _refuse_if_used(name, key, _used_test_keys(name))
    if key == after:
        if not result_dirs(f"{name}_test_*_{before}"):  # a finished result, not just a claim
            raise SystemExit(f"run the before engine ({before}) on the {name} test window to the end first")
        if missing := [d for d in LOADERS if not dev_runs(d, key)]:
            raise SystemExit(f"{key} needs a development run on every dataset; missing: {missing}")


def claim_test_slot(name: str, key: str) -> None:
    """Exclusive create, then a recount (two runs started together can't exceed the limit). The code removes a
    claim only when that recount fails, or when the run fails before any result is written (test_slot), so no
    number existed to be seen. A hard kill keeps the claim: delete it only with Mohamed's approval."""
    RESULTS.mkdir(parents=True, exist_ok=True)
    try:
        with open(_claim(name, key), "x") as f:
            f.write(datetime.now(UTC).isoformat(timespec="seconds"))
    except FileExistsError:
        _refuse_if_used(name, key, {key})
    try:
        _refuse_if_used(name, key, _used_test_keys(name) - {key})
    except SystemExit:
        _claim(name, key).unlink()
        raise


@contextmanager
def test_slot(name: str, key: str) -> Iterator[None]:
    """Hold the claim for the run (release rule: claim_test_slot)."""
    claim_test_slot(name, key)
    try:
        yield
    except BaseException:
        _claim(name, key).unlink(missing_ok=True)
        raise


def write_results(out: Path, rows: pd.DataFrame, branches: pd.DataFrame, quality: dict, config: dict) -> None:
    """Write into a temporary folder and rename it at the end: a run that dies midway leaves no results folder."""
    tmp = out.with_name(out.name + ".partial")
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    try:
        rows.to_parquet(tmp / "rows.parquet")
        branches.to_parquet(tmp / "branches.parquet")
        (tmp / "quality.json").write_text(json.dumps(quality, indent=2))
        (tmp / "config.json").write_text(json.dumps(config, indent=2))
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    shutil.rmtree(out, ignore_errors=True)
    tmp.rename(out)


def run(name: str, part: Part, processes: int, final: bool) -> Path:
    from engines.forecast.engine import ForecastEngine
    from engines.forecast.versioning import config_hash, library_versions

    if final != (part == "test"):
        raise SystemExit("--final is required for --part test and applies only to it")
    if part == "test" and (dirty := dirty_engine_files()):
        raise SystemExit(f"uncommitted engine files: {dirty[:5]}; the test window runs on committed code only")
    source_sha = engine_source_sha256()  # once, at the start: the key is built from it
    target, key = PRIMARY_TARGET[name], engine_key(source_sha)
    stores = stores_for(name, part)
    if part == "test":
        guard_test_window(name, key)
        check_test_stores(name, stores)
        check_libraries(name, key, library_versions())
    t0 = time.perf_counter()
    out = result_dir(name, part, target, key)
    with test_slot(name, key) if part == "test" else nullcontext():
        rows, branches = execute(name, part, target, stores, processes)
        check_source_unchanged(source_sha, engine_source_sha256())
        b = benchmark(name)
        config = {
            "dataset": name,
            "part": part,
            "target": target,
            "target_note": b.target_note,
            "stores": stores,
            "sample": SAMPLES[name],
            "seed": SAMPLE_SEED,
            "split": {k: str(v) for k, v in dataclasses.asdict(b.split).items()},
            "engine_version": ForecastEngine.version,
            "engine_config_hash": config_hash(),
            "engine_source_sha256": source_sha,
            "engine_key": key,
            "libraries": library_versions(),
            "wall_s": round(time.perf_counter() - t0, 1),
            "created": datetime.now(UTC).isoformat(timespec="seconds"),
        }
        write_results(out, rows, branches, b.quality, config)
    return out


# ---------------------------------------------------------------- metrics and report
def _scored(rows: pd.DataFrame) -> pd.DataFrame:
    """Rows with an actual and a MASE scale, with the scaled absolute errors of served (e), seasonal naive (r) and
    the best baseline (b)."""
    s = rows[rows["actual"].notna() & rows["scale"].notna()]
    return s.assign(
        abs_error=(s["point"] - s["actual"]).abs(),
        e=(s["point"] - s["actual"]).abs() / s["scale"],
        r=(s["seasonal_naive"] - s["actual"]).abs() / s["scale"],
        b=(s["best_baseline_point"] - s["actual"]).abs() / s["scale"],
    )


def metrics(rows: pd.DataFrame) -> dict[str, float | int | None]:
    """On rows with an actual and a MASE scale: served vs seasonal naive vs best baseline, on the SAME rows."""
    from engines.forecast.metrics import wape

    s = _scored(rows)
    if s.empty:
        return {"n": 0}
    mase, mase_sn, mase_bb = float(s["e"].mean()), float(s["r"].mean()), float(s["b"].mean())
    total = float(s["actual"].abs().sum())
    iv = s[s["lower"].notna() & s["upper"].notna()]
    inside = (iv["actual"] >= iv["lower"]) & (iv["actual"] <= iv["upper"])
    return {
        "n": int(len(s)),
        "wape": wape(s),
        "mase": mase,
        "mase_seasonal_naive": mase_sn,
        "mase_best_baseline": mase_bb,
        "relative_mase": mase / mase_sn if mase_sn else None,
        "bias_pct": round(float((s["point"] - s["actual"]).sum()) / total * 100, 2) if total else None,
        "coverage": float(inside.mean()) if len(iv) else None,
        "interval_rows": int(len(iv)),
    }


def bootstrap_relative_mase(rows: pd.DataFrame, seed: int = SAMPLE_SEED) -> tuple[float, float] | None:
    """95% interval of the relative MASE, stores resampled with replacement."""
    s = _scored(rows)
    if s.empty:
        return None
    per = s.groupby("branch_id")[["e", "r"]].agg(["sum", "count"])
    e, r, n = per[("e", "sum")].to_numpy(), per[("r", "sum")].to_numpy(), per[("e", "count")].to_numpy()
    rng = np.random.default_rng(seed)
    picks = rng.integers(0, len(per), size=(BOOTSTRAP, len(per)))
    ratios = e[picks].sum(1) / n[picks].sum(1) / (r[picks].sum(1) / n[picks].sum(1))
    lo, hi = np.percentile(ratios, [2.5, 97.5])
    return float(lo), float(hi)


def render_table(df: pd.DataFrame, floatfmt: str = "{:.3f}") -> str:
    def cell(v: object) -> str:
        if v is None or (isinstance(v, float) and np.isnan(v)):
            return "–"
        return floatfmt.format(v) if isinstance(v, float) else str(v)

    cols = list(df.columns)
    lines = ["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
    lines += ["| " + " | ".join(cell(v) for v in row) + " |" for row in df.itertuples(index=False)]
    return "\n".join(lines) + f"\n\n*{LABEL}.*\n"


SUMMARY_COLUMNS = (
    "n",
    "wape",
    "mase",
    "mase_seasonal_naive",
    "mase_best_baseline",
    "relative_mase",
    "bias_pct",
    "coverage",
)


def _summary_rows(rows: pd.DataFrame, by: str | None) -> pd.DataFrame:
    groups = [("all", rows)] if by is None else list(rows.groupby(by))
    out = []
    for key, g in groups:
        m = metrics(g)
        out.append({(by or "scope"): key, **{k: m.get(k) for k in SUMMARY_COLUMNS}})
    return pd.DataFrame(out)


def dataset_section(out: Path, cfg: dict[str, Any]) -> str:
    rows = pd.read_parquet(out / "rows.parquet")
    branches = pd.read_parquet(out / "branches.parquet")
    for col in ("served", "decision", "intervals_accepted"):  # absent when every store-origin failed
        if col not in branches:
            branches[col] = None
    failed = int(branches["status"].astype(str).str.startswith("error").sum())
    per_branch = _summary_rows(rows, "branch_id")
    rel = pd.to_numeric(per_branch.get("relative_mase", pd.Series(dtype=float)), errors="coerce")
    beats = int(rel.lt(1).sum())  # stores with no scored row count as not beating it
    ci = bootstrap_relative_mase(rows)
    served = branches.dropna(subset=["served"])
    models = served["served"].value_counts().rename_axis("served model").reset_index(name="store-origins")
    decisions = served["decision"].value_counts().rename_axis("selection decision").reset_index(name="store-origins")
    kept_sn = float((served["served"] == "seasonal_naive").mean()) if len(served) else float("nan")
    intervals = float(served["intervals_accepted"].mean()) if len(served) else float("nan")
    engine_line = (
        f"- Engine `{cfg['engine_key']}` (version - config hash - source fingerprint); "
        if "engine_key" in cfg
        else f"- Engine {cfg['engine_version']}, config hash `{cfg['engine_config_hash'][:12]}`; "
    )
    parts = [
        f"## {cfg['dataset'].title()}: {cfg['part']} ({cfg['target']}: {cfg['target_note']})",
        "",
        engine_line + f"{len(cfg['stores'])} stores"
        f"{' (seeded sample)' if cfg['sample'] else ''}; {rows['origin'].nunique()} weekly origins; "
        f"{len(branches)} store-origin runs; {cfg['wall_s']:.0f} s wall time. "
        f"**{failed} of {len(branches)} store-origins failed** (error recorded per store-origin, not scored).",
        f"- **Served forecast beats seasonal naive (relative MASE < 1) on {beats} of {len(cfg['stores'])} stores.** "
        + (f"Relative MASE 95% interval (stores resampled): {ci[0]:.3f} to {ci[1]:.3f}." if ci else ""),
        f"- Seasonal naive served (the gate kept it, or nothing better): {kept_sn:.0%} of store-origins. "
        f"Intervals published: {intervals:.0%} of store-origins.",
        "",
        "### Overall",
        render_table(_summary_rows(rows, None)),
        "### By segment (holiday weeks from the dataset's public holidays; Ramadan and Eid: none in this dataset)",
        render_table(_summary_rows(rows, "segment")),
        "### By horizon week",
        render_table(_summary_rows(rows.assign(week=np.where(rows["horizon"] <= 7, "days 1-7", "days 8-14")), "week")),
        "### Served model and selection decision",
        render_table(models),
        render_table(decisions),
        "### Per store",
        render_table(per_branch),
    ]
    return "\n".join(parts)


def quality_section(name: str, quality: dict[str, Any]) -> str:
    """From the quality.json saved with the results: the raw data is not needed to rebuild the report."""
    q = {k: v for k, v in quality.items() if k != "branches"}
    per = pd.DataFrame.from_dict(quality["branches"], orient="index").reset_index(names="branch_id")
    gaps = per[(per["missing_days"] > 0) | (per["zero_days"] > 0) | (per["negative_days"] > 0)]
    lines = [
        f"### Data quality: {name}",
        "",
        f"- {per.shape[0]} stores, {int(per['days_with_data'].sum()):,} store-days with data; "
        f"{int(per['missing_days'].sum()):,} missing store-days inside the stores' windows (unknown, not scored); "
        f"{int(per['zero_days'].sum())} zero days; {int(per['negative_days'].sum())} negative days.",
        "- " + "; ".join(f"{k.replace('_', ' ')}: {v:,}" for k, v in q.items()),
        f"- Stores with a gap, zero or negative day: {len(gaps)} of {per.shape[0]}.",
        "",
    ]
    return "\n".join(lines)


def report() -> str:
    dirs = finished_runs("*_*_*")
    cfgs = {p: _config(p) for p in dirs}
    quality = {c["dataset"]: p / "quality.json" for p, c in cfgs.items()}
    head = [
        "# Public data backtest: the forecast engine on public data (engine version per section)",
        "",
        f"**Every number here is a {LABEL}.** The datasets are public (Sandwich Analytics Part II, CC BY 4.0; Recruit "
        "Restaurant Visitor Forecasting, Kaggle competition data, internal evaluation only). None of this is evidence "
        "about a BranchEye client. Plan: `docs/plans/FORECAST_COMPLETE.md`, step 1.",
        "",
        "Built by `python -m eval.forecast_benchmark report` from saved results (no recompute). "
        + (
            "Includes **test-window** sections (step 12): read their headings."
            if any(c["part"] == "test" for c in cfgs.values())
            else "Development windows only: the test windows run at step 12."
        ),
        "",
        "How it is measured: at each weekly origin the unchanged engine sees only data up to that origin and "
        "publishes 14 days; those are scored where an actual exists, next to seasonal naive and the best eligible "
        "baseline fitted on the same history. MASE uses the engine's own scale (seasonal-naive error on the "
        "training data); relative MASE = served MASE / seasonal-naive MASE on the same rows (below 1 = better). "
        "Coverage is the share of actuals inside published 80% intervals.",
        "",
        "## Data quality",
        "",
        *[
            quality_section(n, json.loads(f.read_text())) if f.exists() else f"### Data quality: {n}\n\n- not saved\n"
            for n, f in sorted(quality.items())
        ],
    ]
    body = [dataset_section(p, c) for p, c in cfgs.items()]
    text = "\n".join(head + body)
    REPORT.write_text(text)
    return text


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--dataset", choices=sorted(LOADERS), required=True)
    r.add_argument("--part", choices=["dev", "test"], default="dev")
    r.add_argument("--processes", type=int, default=PROCESSES)
    r.add_argument("--final", action="store_true", help="required for the test window (step 12, frozen keys only)")
    sub.add_parser("report")
    args = parser.parse_args()
    if args.cmd == "run":
        print(run(args.dataset, args.part, args.processes, args.final))
    else:
        report()
        print(REPORT)


if __name__ == "__main__":
    main()
