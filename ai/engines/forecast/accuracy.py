"""Step 10: live accuracy of published forecasts (BE_FORECAST_ACCURACY=1, off by default; CHANGELOG, engine 0.13.0).

Every PUBLISHED forecast is scored once its days are usable (missing and closed days never are):

    rows       per published point with a usable actual by `as_of`: point, interval, actual, the MASE scale and
               seasonal naive, both from the branch's usable history up to that forecast's training cutoff (what
               was known at the issue), the horizon bucket (1-7, 8-14) and the calendar segment of the day
    summary    WAPE, MASE, relative MASE (served vs seasonal naive on the same rows), bias, interval coverage:
               per branch, horizon bucket and segment, and overall
    drift      per branch: the relative MASE of the DRIFT_DAYS days ending at `as_of` and at `as_of` - 7 both above
               1.0, or the coverage of those DRIFT_DAYS days outside LEVEL +/- TOLERANCE (with enough rows): an
               alert with an i18n key (forecast.drift.relative_mase / forecast.drift.interval_coverage)

Where the published forecasts come from: GET /ai/results/forecasts?target=net_sales&issued_from=<as_of - READ_DAYS>
(C-006; the mock serves it, .NET implements it). The summary and the alerts are published as their own result,
ForecastAccuracyResult, to POST /ai/results/forecast-accuracy (C-005), and the alerts also go to the signal store.
Off by default until .NET serves both endpoints.
"""

from __future__ import annotations

import os
from collections.abc import Mapping, Sequence
from datetime import date, datetime, timezone
from typing import Any

import numpy as np
import pandas as pd

from engines.forecast.calendar_features import features_for, segment
from engines.forecast.closures import BranchMeta
from engines.forecast.intervals import LEVEL, TOLERANCE
from engines.forecast.metrics import mase_scale

DRIFT_DAYS = 28
READ_DAYS = 91  # published forecasts read back (C-006 issued_from): the last 13 weeks
RESULT_KIND = "forecast-accuracy"  # POST /ai/results/forecast-accuracy (C-005)
MIN_DRIFT_ROWS = 14
MIN_COVERAGE_ROWS = 20
ROW_COLUMNS = [
    "run_id", "branch_id", "model", "training_cutoff", "date", "horizon", "horizon_bucket", "point", "lower",
    "upper", "actual", "seasonal_naive", "scale", "segment",
]  # fmt: skip


def enabled(env: Mapping[str, str]) -> bool:
    return env.get("BE_FORECAST_ACCURACY", "0") == "1"


# OFF by default (CHANGELOG, engine 0.13.0)
ENABLED = enabled(os.environ)


def config() -> dict[str, object] | bool:
    return {"DRIFT_DAYS": DRIFT_DAYS, "MIN_DRIFT_ROWS": MIN_DRIFT_ROWS, "READ_DAYS": READ_DAYS} if ENABLED else False


def _bucket(h: int) -> str:
    return "1-7" if h <= 7 else "8-14"


def _issued_at(result: Mapping[str, Any]) -> tuple[int, float]:
    """Sort key: known issue times first, earliest first; a result without a readable `run.created_at` after them, in
    the store's order (sorted is stable), so it never displaces a forecast whose issue time is known."""
    raw = (result.get("run") or {}).get("created_at")
    try:
        issued = datetime.fromisoformat(str(raw))
    except (TypeError, ValueError):
        return (1, 0.0)
    return (0, (issued if issued.tzinfo else issued.replace(tzinfo=timezone.utc)).timestamp())


def score_published(
    published: Sequence[Mapping[str, Any]],
    frames: Mapping[str, pd.DataFrame],
    metas: Mapping[str, BranchMeta],
    as_of: date,
) -> pd.DataFrame:
    """One row per published point with a usable actual on or before `as_of` (see the module doc)."""
    from engines.forecast.models import SEASONAL_NAIVE
    from engines.forecast.pooled import usable_at

    end = pd.Timestamp(as_of)
    rows = []
    actuals: dict[str, pd.Series] = {}
    seen: set[tuple[str, str]] = set()  # (branch, cutoff) already scored: a re-published copy is skipped
    # Task 9: the forecast ORIGINALLY issued for a branch and cutoff is scored, never a later replacement (a retry, a
    # calendar re-run): ordered by run.created_at, not by the order the store returns them in
    # (docs/handoff/FORECAST_PERSISTENCE.md §5). Before, the last copy in the store's list won.
    for res in sorted(published, key=_issued_at):
        run_id = (res.get("run") or {}).get("run_id")
        cutoffs = {b["branch_id"]: b for b in res.get("branches", []) if b.get("training_cutoff")}
        by_branch: dict[str, list[Mapping[str, Any]]] = {}
        for p in res.get("points", []):
            by_branch.setdefault(p["branch_id"], []).append(p)
        for branch_id, pts in by_branch.items():
            if branch_id not in frames or branch_id not in cutoffs:
                continue
            issue = (branch_id, str(cutoffs[branch_id]["training_cutoff"]))
            if issue in seen:
                continue
            seen.add(issue)
            meta = metas.get(branch_id, BranchMeta())
            if branch_id not in actuals:
                actuals[branch_id] = usable_at(frames[branch_id], meta, end)
            cutoff = pd.Timestamp(cutoffs[branch_id]["training_cutoff"])
            history = usable_at(frames[branch_id], meta, cutoff)
            scale = mase_scale(history) if len(history) else None
            try:
                ref = SEASONAL_NAIVE.forecast(history, sorted(meta.closed_weekdays), cutoff, 14)["point"]
            except Exception:  # noqa: BLE001 - no reference: relative MASE is left out for these rows
                ref = pd.Series(dtype=float)
            cal = features_for(meta, cutoff - pd.Timedelta(days=60), end, as_of=None)
            seg = segment(cal) if cal is not None else pd.Series(dtype=object)
            for p in pts:
                d = pd.Timestamp(p["date"])
                if d > end or d not in actuals[branch_id].index:
                    continue
                h = int(p.get("horizon_days") or (d - cutoff).days)
                rows.append((
                    run_id, branch_id, cutoffs[branch_id].get("model"), cutoff, d, h, _bucket(h), float(p["point"]),
                    p.get("lower"), p.get("upper"), float(actuals[branch_id][d]), float(ref.get(d, np.nan)),
                    np.nan if scale is None else scale, seg.get(d, "normal"),
                ))  # fmt: skip
    out = pd.DataFrame(rows, columns=ROW_COLUMNS).sort_values(["training_cutoff", "branch_id", "date"])
    return out.reset_index(drop=True).astype({"lower": float, "upper": float})


def _metrics(g: pd.DataFrame) -> dict[str, Any]:
    total = g["actual"].abs().sum()
    err = (g["point"] - g["actual"]).abs()
    scaled = g[g["scale"] > 0]
    e = ((scaled["point"] - scaled["actual"]).abs() / scaled["scale"]).mean() if len(scaled) else np.nan
    ref_ok = scaled[scaled["seasonal_naive"].notna()]
    r = ((ref_ok["seasonal_naive"] - ref_ok["actual"]).abs() / ref_ok["scale"]).mean() if len(ref_ok) else np.nan
    e_same = ((ref_ok["point"] - ref_ok["actual"]).abs() / ref_ok["scale"]).mean() if len(ref_ok) else np.nan
    iv = g[g["lower"].notna() & g["upper"].notna()]
    inside = (iv["actual"] >= iv["lower"]) & (iv["actual"] <= iv["upper"])
    return {
        "n": len(g),
        "wape": float(err.sum() / total * 100) if total else np.nan,
        "mase": float(e),
        "relative_mase": float(e_same / r) if r and np.isfinite(r) and r > 0 else np.nan,
        "bias_pct": float((g["point"] - g["actual"]).sum() / total * 100) if total else np.nan,
        "coverage": float(inside.mean()) if len(iv) else np.nan,
        "interval_rows": len(iv),
    }


def summarize(rows: pd.DataFrame) -> pd.DataFrame:
    """Per branch x horizon bucket x segment, each also as "all"."""
    out = []
    for branch in ["all", *sorted(rows["branch_id"].unique())]:
        b = rows if branch == "all" else rows[rows["branch_id"] == branch]
        for bucket in ["all", "1-7", "8-14"]:
            bb = b if bucket == "all" else b[b["horizon_bucket"] == bucket]
            for seg in ["all", *sorted(bb["segment"].unique())]:
                g = bb if seg == "all" else bb[bb["segment"] == seg]
                if len(g):
                    out.append({"branch_id": branch, "horizon_bucket": bucket, "segment": seg, **_metrics(g)})
    return pd.DataFrame(out)


def judged(rows: pd.DataFrame, as_of: date) -> set[str]:
    """The branches with enough scored days for a drift alert; whether another branch drifted is unknown."""
    end = pd.Timestamp(as_of)
    n = rows.loc[rows["date"].between(end - pd.Timedelta(days=DRIFT_DAYS - 1), end), "branch_id"].value_counts()
    return {str(b) for b in n.index[n >= MIN_DRIFT_ROWS]}


def drift(rows: pd.DataFrame, as_of: date) -> list[dict[str, Any]]:
    """Drift alerts per branch (see the module doc), each with its i18n key and params."""
    alerts = []
    end = pd.Timestamp(as_of)
    lo, hi = LEVEL - TOLERANCE, LEVEL + TOLERANCE
    for branch, g in rows.groupby("branch_id"):
        windows = []
        for back in (0, 7):
            stop = end - pd.Timedelta(days=back)
            w = g[(g["date"] <= stop) & (g["date"] > stop - pd.Timedelta(days=DRIFT_DAYS))]
            windows.append((w, _metrics(w) if len(w) >= MIN_DRIFT_ROWS else None))
        rel = [m["relative_mase"] if m else np.nan for _, m in windows]
        if all(np.isfinite(r) and r > 1.0 for r in rel):
            alerts.append({
                "branch_id": branch, "metric": "relative_mase", "i18n_key": "forecast.drift.relative_mase",
                "params": {"relative_mase": round(float(rel[0]), 3), "previous": round(float(rel[1]), 3),
                           "days": DRIFT_DAYS},
                "observed": float(rel[0]), "expected": 1.0,
            })  # fmt: skip
        current = windows[0][1]
        if current and current["interval_rows"] >= MIN_COVERAGE_ROWS and not lo <= current["coverage"] <= hi:
            alerts.append({
                "branch_id": branch, "metric": "interval_coverage", "i18n_key": "forecast.drift.interval_coverage",
                "params": {"coverage": round(float(current["coverage"]), 3), "low": lo, "high": hi,
                           "days": DRIFT_DAYS},
                "observed": float(current["coverage"]), "expected": LEVEL,
            })  # fmt: skip
    return alerts
