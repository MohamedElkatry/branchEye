"""Rossmann Stage 2: a frozen, prequential, out-of-sample evaluation of the Forecast engine (no engine change).

    python -m eval.forecast_rossmann freeze   # once, BEFORE any test-period number exists: writes the config
    python -m eval.forecast_rossmann smoke    # one PRE-test origin (2015-05-29): checks the pipeline only
    python -m eval.forecast_rossmann run      # verifies the freeze, runs the 6 test origins once, saves results
    python -m eval.forecast_rossmann report   # rebuilds the report from the saved results (no recompute)

Design (all fixed in the frozen config, eval/rossmann_stage2_config.json):
- sample      15 stores chosen by mock_dotnet.rossmann.select_stores with data up to 2015-06-19 only
- origins     2015-06-19, 06-26, 07-03, 07-10, 07-17, 07-24. At each origin the mock .NET serves ONLY rows dated
              up to it, and the adapter's closures and weekly schedule are computed from those rows only
- engine      ForecastEngine.forecast_branch, unchanged, with every registered model: its own backtest,
              selection, holdout gate and intervals, on data up to the origin
- candidates  every registered model is also fitted the way the engine fits its served model (same inputs, same
              cutoff, same closures), so each can be compared with the best eligible baseline; the replica of the
              served model must equal the engine's published points
- baseline    per origin and store, the eligible baseline with the lowest selection-fold MASE (validation data)
- scoring     actual days up to 2015-07-31 with Open = 1 and Sales > 0. Closed and missing days are not scored;
              open days with 0 sales are counted separately (none fall in the test period)
- metrics     WAPE, MASE (scale: in-sample seasonal-naive MAE up to the origin, as the engine), bias, interval
              coverage, runtime, selection frequency, fallback rate, eligible folds; by horizon and branch
- promo / holiday breakdowns are retrospective only: they never feed back into the engine or this config

Once results exist, the test period is spent: no model or configuration may be tuned on them and this period
reported again as independent. The freeze refuses to run if the data, engine, registry, libraries or this code
changed.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import time
from concurrent.futures import ProcessPoolExecutor
from datetime import UTC, date, datetime
from functools import lru_cache
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
CONFIG_PATH = ROOT / "eval" / "rossmann_stage2_config.json"
REPORT_PATH = ROOT / "eval" / "rossmann_stage2_report.md"
OUT = ROOT / "notebooks" / "outputs" / "rossmann_stage2"  # git-ignored: rows hold actual sales

EXPERIMENT: dict[str, Any] = {
    "id": "rossmann_stage2.v1",
    "purpose": "independent out-of-sample evaluation of the unchanged Forecast engine on public retail data",
    "sample_as_of": "2015-06-19",
    "origins": ["2015-06-19", "2015-06-26", "2015-07-03", "2015-07-10", "2015-07-17", "2015-07-24"],
    "score_until": "2015-07-31",
    "smoke_origin": "2015-05-29",
    "scored_actuals": "Open = 1 and Sales > 0; closed and missing days are not scored; open days with Sales = 0 "
    "are counted separately",
    "closures": "weekly schedule = weekdays closed at every occurrence up to the origin (>= 8 occurrences); "
    "other Open = 0 days up to the origin as past closures; no future closure is read",
    "baseline_rule": "per origin and store: eligible baseline with the lowest selection-fold MASE",
    "metrics": {
        "wape": "100 * sum|f - a| / sum a",
        "mase": "mean(|f - a| / scale), scale = mean |y_t - y_t-7| over usable days up to the origin",
        "bias": "100 * sum(f - a) / sum a",
        "coverage": "share of scored actuals inside [lower, upper], points with accepted intervals only",
    },
    "retrospective": ["Promo", "SchoolHoliday", "StateHoliday"],
    "rule": "results are reported once; no tuning on this period followed by reporting it again as independent",
}
PROCESSES = 16  # parallelism only: does not change any result


# ---------------------------------------------------------------- fingerprints and freeze
def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _sha256_files(paths: list[Path]) -> str:
    h = hashlib.sha256()
    for p in sorted(paths):
        h.update(p.relative_to(ROOT).as_posix().encode())
        h.update(p.read_bytes())
    return h.hexdigest()


def fingerprint() -> dict[str, Any]:
    """Everything that could change a result, recomputed from the code and data on disk."""
    from engines.forecast.engine import ForecastEngine
    from engines.forecast.versioning import config, config_hash, library_versions
    from mock_dotnet import rossmann as R

    sample = R.select_stores(R.load_raw(), date.fromisoformat(EXPERIMENT["sample_as_of"]))
    return {
        "experiment": EXPERIMENT,
        "data": {f: _sha256_file(R.data_dir() / f) for f in ("train.csv", "store.csv")},
        "sample": [{"store": int(s), "reason": r} for s, r in sample["reason"].items()],
        "engine": {
            "name": ForecastEngine.name,
            "version": ForecastEngine.version,
            "config_hash": config_hash(),
            "models": config()["models"],
            "evaluated": [m.name for m in ForecastEngine.evaluated_models],
        },
        "libraries": library_versions(),
        "code": {
            "engine_sources": _sha256_files(list((ROOT / "engines" / "forecast").glob("*.py"))),
            "adapter_and_runner": _sha256_files([ROOT / "mock_dotnet" / "rossmann.py", Path(__file__)]),
        },
    }


def freeze(force: bool = False) -> dict[str, Any]:
    if CONFIG_PATH.exists() and not force:
        raise SystemExit(f"{CONFIG_PATH.name} already exists: the experiment is frozen")
    if force and (OUT / "rows.parquet").exists():
        raise SystemExit("results exist: refreezing would turn the test period into a tuning set")
    cfg = {"frozen_at": datetime.now(UTC).isoformat(timespec="seconds"), **fingerprint()}
    CONFIG_PATH.write_text(json.dumps(cfg, indent=2, default=str) + "\n")
    return cfg


def verify() -> dict[str, Any]:
    """The frozen config, after checking that nothing it fingerprints has changed."""
    if not CONFIG_PATH.exists():
        raise SystemExit("not frozen: run `python -m eval.forecast_rossmann freeze` first")
    frozen = json.loads(CONFIG_PATH.read_text())
    now = json.loads(json.dumps(fingerprint(), default=str))
    diff = [k for k in now if frozen.get(k) != now[k]]
    if diff:
        raise SystemExit(f"the frozen experiment changed: {diff}. Revert, or start a new experiment id")
    return frozen


# ---------------------------------------------------------------- one origin x store (worker process)
@lru_cache(maxsize=2)
def _snapshot(origin: str, stores: tuple[int, ...]):
    from fastapi.testclient import TestClient

    from clients.dotnet_client import DotNetClient
    from data.snapshot import build_snapshot
    from mock_dotnet import rossmann as R
    from mock_dotnet.main import app

    os.environ[R.AS_OF_ENV] = origin
    os.environ[R.SAMPLE_ENV] = ",".join(str(s) for s in stores)
    client = DotNetClient("http://mock", "rossmann-token", page_size=20000, http=TestClient(app), tenant_id=R.TENANT_ID)  # type: ignore[arg-type]  # httpx client
    snap = build_snapshot(client)
    if not snap.quality.passed or snap.window[1] > date.fromisoformat(origin):
        raise RuntimeError(f"snapshot at {origin}: quality {snap.quality.errors}, window {snap.window}")
    return snap


def evaluate_one(origin: str, store: int, stores: tuple[int, ...]) -> dict[str, Any]:
    """Run the unchanged engine for one store at one origin, plus every model's live forecast."""
    import warnings

    warnings.filterwarnings("ignore")
    from engines.base import RunContext
    from engines.forecast.backtest import HORIZON_DAYS
    from engines.forecast.baselines import ModelError
    from engines.forecast.closures import apply_declared_closures
    from engines.forecast.closures import branch_meta as engine_meta
    from engines.forecast.data_checks import branch_frame, check_branch, trained_cutoff
    from engines.forecast.engine import TARGET, ForecastEngine
    from engines.forecast.metrics import mase_scale
    from engines.forecast.models import CANDIDATES
    from mock_dotnet import rossmann as R

    snap = _snapshot(origin, stores)
    as_of = date.fromisoformat(origin)
    meta = R.branch_meta(engine_meta(snap), list(stores), as_of)
    bid = R.branch_id(store)
    ctx = RunContext(f"rossmann-{origin}-{store}", snap, {})
    t0 = time.perf_counter()
    branch, points, notes = ForecastEngine().forecast_branch(ctx, bid, meta[bid])
    runtime = time.perf_counter() - t0

    frame = branch_frame(ctx.marts.branch_daily, ctx.marts.sales, bid, TARGET, meta[bid])
    check = check_branch(frame, snap.window[1], meta[bid])
    cutoff = pd.Timestamp(trained_cutoff(check.day_class, snap.window[1]))
    usable = check.usable(frame)
    closed = sorted(meta[bid].closed_weekdays)
    rows, failed = [], []
    for model in CANDIDATES.values():
        if len(usable) < model.min_history_days:
            failed.append((model.name, "history too short"))
            continue
        try:
            raw = model.forecast(usable, closed, cutoff, HORIZON_DAYS)
        except ModelError as exc:
            failed.append((model.name, str(exc)))
            continue
        fc = apply_declared_closures(raw, meta[bid], as_of=None)
        for day, point in fc["point"].items():
            rows.append(
                {
                    "origin": origin,
                    "store": store,
                    "model": model.name,
                    "kind": model.kind,
                    "date": day.date(),
                    "horizon": (day - cutoff).days,
                    "forecast": float(point),
                }
            )
    served = {p.date: p for p in points}
    replica = {r["date"]: r["forecast"] for r in rows if r["model"] == branch.model}
    mismatch = [d for d, p in served.items() if abs(round(replica.get(d, np.nan), 2) - p.point) > 0.006]
    if mismatch:
        raise AssertionError(f"{origin} store {store}: replica of {branch.model} differs from the engine on {mismatch}")
    for p in points:
        rows.append(
            {
                "origin": origin,
                "store": store,
                "model": "engine_served",
                "kind": "served",
                "date": p.date,
                "horizon": p.horizon_days,
                "forecast": p.point,
                "lower": p.lower,
                "upper": p.upper,
            }
        )

    sel = branch.selection
    cands = [c.model_dump() for c in sel.candidates] if sel else []
    baselines = [
        c for c in cands if c["model_kind"] == "baseline" and c["eligible"] and c["selection_mase"] is not None
    ]
    best = min(baselines, key=lambda c: (c["selection_mase"], c["method"]))["method"] if baselines else None
    served_bt = next((b for b in branch.backtests if b.method == branch.model), None)
    return {
        "rows": rows,
        "branch": {
            "origin": origin,
            "store": store,
            "status": branch.status,
            "training_cutoff": str(branch.training_cutoff),
            "served": branch.model,
            "chosen": sel.chosen if sel else None,
            "decision": sel.decision if sel else None,
            "reason": sel.reason if sel else None,
            "shared_selection_folds": sel.shared_selection_folds if sel else 0,
            "shared_holdout_folds": sel.shared_holdout_folds if sel else 0,
            "best_baseline": best,
            "candidates": cands,
            "failed_live": failed,
            "scale": mase_scale(usable),
            "served_selection_folds_by_horizon": {
                h.horizon_days: h.n for h in (served_bt.horizons if served_bt else []) if h.split == "selection"
            },
            "intervals_accepted": bool(branch.intervals and branch.intervals.accepted),
            "intervals_holdout_coverage": branch.intervals.holdout_coverage if branch.intervals else None,
            "intervals_reason": branch.intervals.reason if branch.intervals else None,
            "runtime_s": round(runtime, 2),
            "warnings": notes,
        },
    }


def _worker(args: tuple[str, int, tuple[int, ...]]) -> dict[str, Any]:
    return evaluate_one(*args)


def execute(origins: list[str], stores: list[int], processes: int = PROCESSES) -> tuple[pd.DataFrame, pd.DataFrame]:
    tasks = [(o, s, tuple(stores)) for o in origins for s in stores]
    t0 = time.perf_counter()
    with ProcessPoolExecutor(max_workers=min(processes, len(tasks))) as pool:
        results = list(pool.map(_worker, tasks))
    rows = pd.DataFrame([r for x in results for r in x["rows"]])
    branches = pd.DataFrame([x["branch"] for x in results])
    branches.attrs["wall_s"] = round(time.perf_counter() - t0, 1)
    return rows, branches


# ---------------------------------------------------------------- scoring
def attach_actuals(rows: pd.DataFrame, score_until: str) -> pd.DataFrame:
    """Actual class and value per forecast row: scored (open, sales > 0), open_zero, closed, missing, after_end."""
    from mock_dotnet import rossmann as R

    t = R.load_raw().train
    t = t[t["Store"].isin(rows["store"].unique())][
        ["Store", "Date", "Sales", "Open", "Promo", "SchoolHoliday", "StateHoliday"]
    ]
    t = t.assign(date=t["Date"].dt.date).rename(columns={"Store": "store", "Sales": "actual"}).drop(columns="Date")
    out = rows.merge(t, on=["store", "date"], how="left")
    end = date.fromisoformat(score_until)
    out["actual_class"] = np.select(
        [out["date"] > end, out["Open"].isna(), out["Open"] == 0, out["actual"] == 0],
        ["after_end", "missing", "closed", "open_zero"],
        "scored",
    )
    return out


def metrics(d: pd.DataFrame) -> dict[str, float]:
    """WAPE %, MASE, bias % and n on scored rows (d needs forecast, actual, scale)."""
    d = d[d["actual_class"] == "scored"]
    if d.empty:
        return {"n": 0, "wape": np.nan, "mase": np.nan, "bias": np.nan}
    err = d["forecast"] - d["actual"]
    return {
        "n": int(len(d)),
        "wape": float(100 * err.abs().sum() / d["actual"].sum()),
        "mase": float((err.abs() / d["scale"]).mean()),
        "bias": float(100 * err.sum() / d["actual"].sum()),
    }


def with_comparators(rows: pd.DataFrame, branches: pd.DataFrame) -> pd.DataFrame:
    """Adds the per-(origin, store) best eligible baseline as its own model label, and the MASE scale."""
    b = branches[["origin", "store", "best_baseline", "scale"]]
    rows = rows.merge(b, on=["origin", "store"], how="left")
    best = rows[rows["model"] == rows["best_baseline"]].assign(model="best_baseline", kind="comparator")
    return pd.concat([rows, best], ignore_index=True)


def table(d: pd.DataFrame, by: list[str]) -> pd.DataFrame:
    return pd.DataFrame(
        [
            {**dict(zip(by, k if isinstance(k, tuple) else (k,), strict=True)), **metrics(g)}
            for k, g in d.groupby(by, sort=True)
        ]
    )


def summarize(rows: pd.DataFrame, branches: pd.DataFrame) -> dict[str, pd.DataFrame]:
    rows = with_comparators(rows, branches)
    scored = rows[rows["actual_class"] == "scored"]
    key = ["origin", "store", "date"]
    out: dict[str, pd.DataFrame] = {}

    # served vs best eligible baseline vs seasonal naive, on the days all three forecast
    three = scored[scored["model"].isin(["engine_served", "best_baseline", "seasonal_naive"])]
    common = three.groupby(key)["model"].nunique().loc[lambda s: s == 3].index
    three = three.set_index(key).loc[common].reset_index()
    out["headline"] = table(three, ["model"])
    out["by_horizon"] = table(three, ["horizon", "model"]).pivot(
        index="horizon", columns="model", values=["mase", "wape", "bias", "n"]
    )

    # every model vs the best eligible baseline, on shared days
    rel = []
    base = scored[scored["model"] == "best_baseline"].set_index(key)
    for name, g in scored[~scored["model"].isin(["best_baseline", "engine_served"])].groupby("model"):
        shared = g.set_index(key).index.intersection(base.index)
        if not len(shared):
            continue
        m, bm = metrics(g.set_index(key).loc[shared].reset_index()), metrics(base.loc[shared].reset_index())
        per = (
            g.set_index(key)
            .loc[shared]
            .assign(se=lambda x: (x["forecast"] - x["actual"]).abs() / x["scale"])
            .groupby(["origin", "store"])["se"]
            .mean()
        )
        bper = (
            base.loc[shared]
            .assign(se=lambda x: (x["forecast"] - x["actual"]).abs() / x["scale"])
            .groupby(["origin", "store"])["se"]
            .mean()
        )
        rel.append(
            {
                "model": name,
                "kind": g["kind"].iloc[0],
                "n": m["n"],
                "mase": m["mase"],
                "best_baseline_mase": bm["mase"],
                "relative_mase": m["mase"] / bm["mase"],
                "wape": m["wape"],
                "bias": m["bias"],
                "beats_baseline_share": float((per < bper).mean()),
                "origin_stores": int(len(per)),
            }
        )
    out["vs_best_baseline"] = pd.DataFrame(rel).sort_values("relative_mase")

    # per branch
    per_b = []
    for s, g in branches.groupby("store"):
        srv, bb = (
            metrics(scored[(scored["store"] == s) & (scored["model"] == m)]) for m in ("engine_served", "best_baseline")
        )
        cov = scored[(scored["store"] == s) & (scored["model"] == "engine_served") & scored["lower"].notna()]
        per_b.append(
            {
                "store": s,
                "served_models": ", ".join(f"{k}×{v}" for k, v in g["served"].value_counts().items()),
                "fallbacks": int((g["decision"] != "selected").sum()),
                "n": srv["n"],
                "served_wape": srv["wape"],
                "served_mase": srv["mase"],
                "served_bias": srv["bias"],
                "best_baseline_mase": bb["mase"],
                "eligible_folds_mean": g["shared_selection_folds"].mean(),
                "intervals_accepted": int(g["intervals_accepted"].sum()),
                "coverage": float(((cov["actual"] >= cov["lower"]) & (cov["actual"] <= cov["upper"])).mean())
                if len(cov)
                else np.nan,
                "runtime_s_mean": g["runtime_s"].mean(),
            }
        )
    out["by_branch"] = pd.DataFrame(per_b)

    out["selection"] = (
        pd.DataFrame({"served": branches["served"].value_counts(), "chosen": branches["chosen"].value_counts()})
        .fillna(0)
        .astype(int)
    )
    out["decisions"] = branches["decision"].value_counts().rename("count").to_frame()

    srv = scored[(scored["model"] == "engine_served") & scored["lower"].notna()]
    inside = (srv["actual"] >= srv["lower"]) & (srv["actual"] <= srv["upper"])
    out["intervals"] = pd.DataFrame(
        [
            {
                "accepted_runs": int(branches["intervals_accepted"].sum()),
                "runs": len(branches),
                "scored_points_with_interval": len(srv),
                "coverage": float(inside.mean()) if len(srv) else np.nan,
            }
        ]
    )
    out["coverage_by_horizon"] = (
        srv.assign(inside=inside)
        .groupby("horizon")["inside"]
        .agg(["mean", "size"])
        .rename(columns={"mean": "coverage", "size": "n"})
        if len(srv)
        else pd.DataFrame()
    )
    out["folds"] = (
        pd.DataFrame([{h: n for h, n in d.items()} for d in branches["served_selection_folds_by_horizon"]])
        .describe()
        .T[["min", "mean", "max"]]
        if len(branches)
        else pd.DataFrame()
    )
    out["runtime"] = (
        branches["runtime_s"]
        .describe()[["mean", "50%", "max"]]
        .to_frame("seconds")
        .T.assign(wall_s=branches.attrs.get("wall_s"), runs=len(branches))
    )
    classes = rows[rows["model"] == "engine_served"]["actual_class"].value_counts()
    out["actual_classes"] = classes.rename("forecast days").to_frame()

    retro = []
    for flag in EXPERIMENT["retrospective"]:
        for label in ("engine_served", "best_baseline"):
            for v, g in three[three["model"] == label].groupby(flag):
                retro.append({"flag": flag, "value": v, "model": label, **metrics(g)})
    out["retrospective"] = pd.DataFrame(retro)
    return out


# ---------------------------------------------------------------- report
def md(df: pd.DataFrame, floatfmt: str = "{:.3f}") -> str:
    df = df.reset_index() if not isinstance(df.index, pd.RangeIndex) else df
    if isinstance(df.columns, pd.MultiIndex):
        df.columns = [" ".join(str(x) for x in c if x != "") for c in df.columns]
    cells = [
        [
            floatfmt.format(v) if isinstance(v, float) and not np.isnan(v) else ("" if isinstance(v, float) else str(v))
            for v in r
        ]
        for r in df.itertuples(index=False)
    ]
    head = "| " + " | ".join(map(str, df.columns)) + " |\n|" + "---|" * len(df.columns) + "\n"
    return head + "".join("| " + " | ".join(r) + " |\n" for r in cells)


def write_report(cfg: dict[str, Any], tables: dict[str, pd.DataFrame]) -> str:
    e = cfg["engine"]
    parts = [
        "# Rossmann Stage 2: out-of-sample evaluation of the Forecast engine\n",
        f"Frozen config: `eval/rossmann_stage2_config.json` (frozen {cfg['frozen_at']}, experiment "
        f"`{cfg['experiment']['id']}`). Engine `{e['name']}@{e['version']}`, config hash `{e['config_hash'][:16]}`, "
        f"{len(e['models'])} registered models. Data: Kaggle Rossmann `train.csv` sha256 "
        f"`{cfg['data']['train.csv'][:16]}`.\n",
        "**DEMO DATA — NOT PRODUCTION VALIDATED.** Public benchmark accuracy is not production accuracy. "
        "This period is now spent: tuning on it and reporting it again as independent is not allowed.\n",
        f"Origins {', '.join(cfg['experiment']['origins'])}; 14-day forecasts; actuals scored through "
        f"{cfg['experiment']['score_until']}; 15 stores chosen with data up to {cfg['experiment']['sample_as_of']}.\n",
        "## Headline: engine vs best eligible baseline vs seasonal naive (days all three forecast)\n",
        md(tables["headline"]),
        "## By horizon\n",
        md(tables["by_horizon"]),
        "## Every model vs the best eligible baseline (shared days)\n",
        "`relative_mase` < 1 means better than the baseline the engine's own validation ranked best. "
        "`beats_baseline_share` = share of origin × store runs where the model's MASE is lower.\n",
        md(tables["vs_best_baseline"]),
        "## Per branch\n",
        md(tables["by_branch"]),
        "## Selection frequency and decisions\n",
        md(tables["selection"]),
        md(tables["decisions"]),
        "## Intervals (80%, published only when the engine's holdout coverage check accepts them)\n",
        md(tables["intervals"]),
        md(tables["coverage_by_horizon"]) if len(tables["coverage_by_horizon"]) else "",
        "## Eligible folds (served model, selection split, per horizon)\n",
        md(tables["folds"], "{:.1f}"),
        "## Runtime (seconds per store × origin engine run)\n",
        md(tables["runtime"], "{:.1f}"),
        "## Actual classes of the forecast days\n",
        md(tables["actual_classes"]),
        "## Retrospective only: promotion and holiday breakdown\n",
        "Not used for any decision; the engine has no promotion or holiday inputs.\n",
        md(tables["retrospective"]),
    ]
    return "\n".join(parts)


def run(processes: int = PROCESSES) -> None:
    cfg = verify()
    if (OUT / "rows.parquet").exists():
        raise SystemExit(f"results already exist in {OUT}: the test period has been used once")
    stores = [s["store"] for s in cfg["sample"]]
    rows, branches = execute(cfg["experiment"]["origins"], stores, processes)
    rows = attach_actuals(rows, cfg["experiment"]["score_until"])
    OUT.mkdir(parents=True, exist_ok=True)
    rows.to_parquet(OUT / "rows.parquet")
    branches.to_json(OUT / "branches.json", orient="records", indent=1, default_handler=str)
    (OUT / "run.json").write_text(
        json.dumps(
            {
                "finished_at": datetime.now(UTC).isoformat(timespec="seconds"),
                "wall_s": branches.attrs["wall_s"],
                "frozen_at": cfg["frozen_at"],
            }
        )
    )
    report()


def load_results() -> tuple[dict[str, Any], pd.DataFrame, pd.DataFrame]:
    cfg = json.loads(CONFIG_PATH.read_text())
    rows = pd.read_parquet(OUT / "rows.parquet")
    rows["date"] = pd.to_datetime(rows["date"]).dt.date
    branches = pd.read_json(OUT / "branches.json", orient="records", dtype={"origin": str})
    branches.attrs["wall_s"] = json.loads((OUT / "run.json").read_text())["wall_s"]
    return cfg, rows, branches


def report() -> dict[str, pd.DataFrame]:
    cfg, rows, branches = load_results()
    tables = summarize(rows, branches)
    REPORT_PATH.write_text(write_report(cfg, tables))
    return tables


def smoke(processes: int = PROCESSES) -> pd.DataFrame:
    """A PRE-test origin: forecasts end before the sample date, so no test-period day is touched."""
    cfg = verify()
    origin = cfg["experiment"]["smoke_origin"]
    stores = [s["store"] for s in cfg["sample"]]
    rows, branches = execute([origin], stores, processes)
    rows = attach_actuals(rows, cfg["experiment"]["sample_as_of"])
    assert rows["date"].max() <= date.fromisoformat(cfg["experiment"]["sample_as_of"])
    return branches[["store", "served", "decision", "shared_selection_folds", "runtime_s"]]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=["freeze", "smoke", "run", "report"])
    ap.add_argument("--processes", type=int, default=PROCESSES)
    a = ap.parse_args()
    if a.command == "freeze":
        cfg = freeze()
        print(json.dumps({k: cfg[k] for k in ("frozen_at", "engine", "data", "sample")}, indent=1, default=str))
    elif a.command == "smoke":
        print(smoke(a.processes).to_string())
    elif a.command == "run":
        run(a.processes)
        print(f"report written to {REPORT_PATH.relative_to(ROOT)}")
    else:
        report()
        print(f"report written to {REPORT_PATH.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
