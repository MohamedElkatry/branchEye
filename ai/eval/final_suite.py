"""Step 12: the final test suite for accuracy, evidence and trust, on the saved benchmark results.

    python -m eval.final_suite

Reads, per dataset, the frozen test runs of the two keys in eval/benchmarks/test_freeze.json (`before` = v0.7.1,
`after` = the final engine) and the development runs of the final engine and of 0.11.0. Each check passes or fails;
nothing is tuned here and the test windows are only read, never run.

Accuracy (after run, test window), at two levels (branch, chain = the sum of the stores per day) x two grains (day,
week = the 1-7 / 8-14 day totals of each forecast):
    WAPE, bias, and the error ratio vs seasonal naive on the same rows (relative MASE at branch-day level)
    A1  relative MASE < 1 overall          A2  relative MASE < 1 on most stores
    A3  chain-day and branch-week error below seasonal naive's
    A4  |bias| <= BIAS_LIMIT_PCT at branch-day level
    A5  80% interval coverage within 70% .. 90% where intervals were published (and the publication rate)
    A6  relative MASE no worse than v0.7.1 on the same window (bootstrap over stores, reported)
    A7  dev: the final engine's default forecasts equal 0.11.0's (max |point difference| <= 1e-6), or the delta
Evidence
    E1  each result's engine key is the frozen key it claims; the test windows were run once per key
    E2  every store-origin finished (no error rows) or the share that failed is reported
Trust (leakage)
    L1  every scored day is after its origin and within 14 days; test rows sit inside the test window, dev rows
        end by dev_end
    L2  a live re-run: for a few store-origins, every value after the origin is multiplied by 10 and the engine is
        run again; its forecast must not change

Results: data/external/results/final/suite.json and suite.md (git-ignored: they hold the second benchmark's
numbers and store ids). Every number: public benchmark, not client accuracy.
"""

from __future__ import annotations

import json
import warnings
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from eval import forecast_benchmark as fb
from eval.benchmarks.common import LABEL

BIAS_LIMIT_PCT = 5.0
LEAKAGE_SAMPLES = 3
REFERENCE_0110 = {"sandwich": "0.11.0-77daf9bc-9601c5b4", "recruit": "0.9.0-6331ac25-671bea65"}  # same config


def _with_naive(rows: pd.DataFrame) -> pd.DataFrame:
    """Rows with an actual and a seasonal-naive point (no MASE scale needed: sums, not scaled errors)."""
    return rows[rows["actual"].notna() & rows["seasonal_naive"].notna()]


def level_grain(rows: pd.DataFrame, level: str, grain: str) -> dict[str, float | int | None]:
    """WAPE, bias and |error| ratio vs seasonal naive at branch/chain x day/week."""
    s = _with_naive(rows).assign(week=lambda d: (d["horizon"] - 1) // 7)
    keys = {"branch": ["branch_id"], "chain": []}[level]
    keys = keys + (["origin", "date"] if grain == "day" else ["origin", "week"])
    g = s.groupby(keys)[["point", "actual", "seasonal_naive"]].sum()
    total = g["actual"].abs().sum()
    if not total:
        return {"n": 0}
    e, r = (g["point"] - g["actual"]).abs().sum(), (g["seasonal_naive"] - g["actual"]).abs().sum()
    return {
        "n": len(g),
        "wape": float(e / total * 100),
        "bias_pct": float((g["point"] - g["actual"]).sum() / total * 100),
        "ratio_vs_seasonal_naive": float(e / r) if r else None,
    }


def store_share_beating(rows: pd.DataFrame) -> tuple[int, int]:
    s = fb._scored(rows)
    per = s.groupby("branch_id")[["e", "r"]].mean()
    return int((per["e"] < per["r"]).sum()), len(per)


def max_point_difference(a: pd.DataFrame, b: pd.DataFrame) -> float:
    key = ["branch_id", "origin", "date"]
    m = a[[*key, "point"]].merge(b[[*key, "point"]], on=key, how="outer", suffixes=("_a", "_b"))
    if m["point_a"].isna().any() or m["point_b"].isna().any():
        return float("inf")
    return float((m["point_a"] - m["point_b"]).abs().max())


def leakage_rows(rows: pd.DataFrame, split: dict[str, str], part: str) -> list[str]:
    problems = []
    d, o = pd.to_datetime(rows["date"]), pd.to_datetime(rows["origin"])
    if (d <= o).any():
        problems.append("a scored day on or before its origin")
    if ((d - o).dt.days > 14).any():
        problems.append("a day more than 14 days after its origin")
    if part == "dev" and (d > pd.Timestamp(split["dev_end"])).any():
        problems.append("a development row after dev_end")
    if part == "test" and (d < pd.Timestamp(split["test_start"])).any():
        problems.append("a test row before test_start")
    return problems


def live_leakage(name: str, rows: pd.DataFrame, n: int = LEAKAGE_SAMPLES, seed: int = fb.SAMPLE_SEED) -> list[str]:
    """Re-run the engine on a few store-origins twice: once as saved, once with every store's values after the
    origin x10 in everything the engine is handed, the pooled model's frames of all stores included (that model
    sees the whole run's data and is told where to stop: pool_until). The forecast must not move. Runs with the
    current environment's switches (the final engine's defaults)."""
    from engines.forecast import pooled

    b = fb.benchmark(name)
    series = fb.store_series(b, fb.PRIMARY_TARGET[name])
    stores = sorted(rows["branch_id"].unique())
    until = pd.Timestamp(rows["date"].max())
    picks = rows[["branch_id", "origin"]].drop_duplicates().sample(n=n, random_state=seed)
    problems = []

    def run(store: str, o: pd.Timestamp, data: dict[str, pd.Series]) -> pd.DataFrame:
        if pooled.ENABLED:
            frames, metas = fb.pool_inputs(name, data, stores, until)
            fb._set_pool(frames, metas)
        return fb.evaluate_branch(store, data[store], o.date(), fb.COUNTRY[name], tuple(b.holidays))["rows"]

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        for store, origin in picks.itertuples(index=False):
            o = pd.Timestamp(origin)
            changed = {s: y.where(y.index <= o, y * 10) for s, y in series.items()}
            a, c = run(store, o, series), run(store, o, changed)
            cols = ["point", "lower", "upper", "pooled_point"]  # the served point and the pooled model's own
            same = len(a) == len(c) and all(
                np.allclose(a[k].to_numpy(dtype=float), c[k].to_numpy(dtype=float), equal_nan=True) for k in cols
            )
            if not same:
                problems.append(f"{store} at {o.date()}: forecast changed when data after the origin changed")
    fb._POOLS.clear()
    return problems


def _load(folder: Path) -> tuple[pd.DataFrame, pd.DataFrame, dict[str, Any]]:
    return (
        pd.read_parquet(folder / "rows.parquet"),
        pd.read_parquet(folder / "branches.parquet"),
        json.loads((folder / "config.json").read_text()),
    )


def dataset_checks(name: str, before: str, after: str, live: bool = True) -> dict[str, Any]:
    target = fb.PRIMARY_TARGET[name]
    out: dict[str, Any] = {"dataset": name, "checks": {}, "levels": {}}
    test_after, test_before = fb.result_dir(name, "test", target, after), fb.result_dir(name, "test", target, before)
    dev_after = fb.result_dir(name, "dev", target, after)
    dev_ref = fb.result_dir(name, "dev", target, REFERENCE_0110[name])
    for p in (test_after, test_before, dev_after, dev_ref):
        if not (p / "config.json").exists():
            out["checks"]["E0"] = {"pass": False, "detail": f"missing result {p.name}"}
            return out
    rows, branches, cfg = _load(test_after)
    rows_b, _, cfg_b = _load(test_before)
    c = out["checks"]
    m: dict[str, Any] = dict(fb.metrics(rows))
    for level in ("branch", "chain"):
        for grain in ("day", "week"):
            out["levels"][f"{level}_{grain}"] = level_grain(rows, level, grain)
    beats, stores = store_share_beating(rows)
    c["A1"] = {"pass": bool(m["relative_mase"] < 1), "relative_mase": m["relative_mase"],
               "bootstrap_95": fb.bootstrap_relative_mase(rows)}  # fmt: skip
    c["A2"] = {"pass": beats > stores / 2, "stores_beating_seasonal_naive": beats, "stores": stores}
    chain_day, branch_week = out["levels"]["chain_day"], out["levels"]["branch_week"]
    c["A3"] = {"pass": bool((chain_day["ratio_vs_seasonal_naive"] or 9) < 1
                            and (branch_week["ratio_vs_seasonal_naive"] or 9) < 1),
               "chain_day": chain_day["ratio_vs_seasonal_naive"],
               "branch_week": branch_week["ratio_vs_seasonal_naive"]}  # fmt: skip
    c["A4"] = {"pass": abs(m["bias_pct"]) <= BIAS_LIMIT_PCT, "bias_pct": m["bias_pct"], "limit": BIAS_LIMIT_PCT}
    cov = m["coverage"]
    c["A5"] = {"pass": cov is not None and 0.70 <= cov <= 0.90, "coverage": cov,
               "published_share": m["interval_rows"] / m["n"] if m["n"] else None}  # fmt: skip
    mb: dict[str, Any] = dict(fb.metrics(rows_b))
    c["A6"] = {"pass": bool(m["relative_mase"] <= mb["relative_mase"]), "after": m["relative_mase"],
               "before_v071": mb["relative_mase"]}  # fmt: skip
    dev_rows, dev_ref_rows = _load(dev_after)[0], _load(dev_ref)[0]
    diff = max_point_difference(dev_rows, dev_ref_rows)
    da: dict[str, Any] = dict(fb.metrics(dev_rows))
    dr: dict[str, Any] = dict(fb.metrics(dev_ref_rows))
    c["A7"] = {
        "pass": diff <= 1e-6 or da["relative_mase"] < dr["relative_mase"],
        "max_point_difference": diff,
        "dev_relative_mase_after": da["relative_mase"],
        "dev_relative_mase_0110": dr["relative_mase"],
    }
    claims = sorted(p.name for p in fb.RESULTS.glob(f".claim-{name}-*"))
    c["E1"] = {"pass": cfg["engine_key"] == after and cfg_b["engine_key"] == before and len(claims) <= 2,
               "test_claims": len(claims)}  # fmt: skip
    failed = int(branches["status"].astype(str).str.startswith("error").sum())
    c["E2"] = {"pass": failed == 0, "failed_store_origins": failed, "store_origins": len(branches)}
    problems = leakage_rows(rows, cfg["split"], "test") + leakage_rows(dev_rows, cfg["split"], "dev")
    c["L1"] = {"pass": not problems, "problems": problems}
    if live:
        lp = live_leakage(name, rows)
        c["L2"] = {"pass": not lp, "problems": lp, "samples": LEAKAGE_SAMPLES}
    return out


def render(results: list[dict[str, Any]]) -> str:
    lines = [f"# Final test suite ({LABEL})", ""]
    for r in results:
        lines.append(f"## {r['dataset']}")
        for k, v in r["checks"].items():
            detail = {kk: vv for kk, vv in v.items() if kk != "pass"}
            lines.append(f"- {k} {'PASS' if v['pass'] else 'FAIL'} {json.dumps(detail, default=str)}")
        for k, v in r["levels"].items():
            lines.append(f"- {k}: {json.dumps(v)}")
        lines.append("")
    lines.append(f"*{LABEL}.*")
    return "\n".join(lines)


def main() -> None:
    freeze = json.loads(fb.FREEZE.read_text())
    if not freeze.get("after"):
        raise SystemExit("no `after` key in the freeze file: run the frozen test first")
    results = [dataset_checks(name, freeze["before"], freeze["after"]) for name in sorted(fb.LOADERS)]
    out = fb.RESULTS / "final"
    out.mkdir(parents=True, exist_ok=True)
    stamp = {"created": datetime.now(UTC).isoformat(timespec="seconds"), "label": LABEL}
    (out / "suite.json").write_text(json.dumps({**stamp, "results": results}, indent=1, default=str))
    (out / "suite.md").write_text(render(results))
    print(render(results))


if __name__ == "__main__":
    main()
