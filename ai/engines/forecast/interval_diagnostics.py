"""Phase 8: diagnostics for the 80% prediction intervals. They measure; they change nothing.

The interval algorithm (intervals.py) is not modified here: any change needs evidence from these diagnostics and its
own documented experiment. Input: scored rows from any source with the same columns (backtest rows, the benchmark
harness's development rows, or live accuracy rows from accuracy.score_published):

    branch_id, origin (or training_cutoff), date, horizon, point, lower, upper, actual
    optional: segment (calendar segment as known at the origin: normal, holiday_week, ramadan, eid), cohort

Each row gets a status, and only `scored` rows enter the coverage figures:
    no_actual     the actual is missing (not yet known, missing, partial, or a day left out by the quality policy)
    no_interval   the branch published no interval (lower / upper empty)
    closed        a declared closure: point and bounds 0
    scored        everything else, with an outcome: inside, above_upper, below_lower

Per group (overall, horizon, weekday, branch, cohort, segment, origin month) the summary reports: coverage against the
nominal level, the two kinds of miss apart, width (absolute and relative to the point), the point error of the rows
INSIDE their interval, the signed bias, and sample sizes (rows, branches, origins, blocks of 14 target days).

Uncertainty: a cluster bootstrap of coverage. Rows of one branch are correlated (overlapping 14-day windows from weekly
origins, shared level shifts), so whole branches are resampled when there are at least MIN_CLUSTERS of them; with fewer
branches, blocks of one branch's rows by TARGET day, HORIZON days each, are resampled instead: every target day is
in exactly one block (blocks of origins overlapped by 7 days with weekly origins: PR #2 review, 23 Dec 2026). The
interval is a percentile interval at 95%. Row-level intervals would assume independent rows, which these are not.

Verdicts per group (`verdict`): too_few_rows, calibrated, under_forecast (misses mostly above the upper bound: the
point is biased low), over_forecast (mostly below the lower bound), too_narrow (misses on both sides), too_wide
(coverage above the band). Thresholds are the engine's own: the acceptance band LEVEL +/- TOLERANCE (intervals.py),
MIN_HOLDOUT_POINTS rows, and a 2:1 ratio between the two kinds of miss for "mostly".
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

import numpy as np
import pandas as pd

from engines.forecast import intervals

LEVEL = intervals.LEVEL
TOLERANCE = intervals.TOLERANCE
MIN_ROWS = intervals.MIN_HOLDOUT_POINTS
MIN_CLUSTERS = 10  # below this many branches, resample origin blocks instead of branches
HORIZON = 14
ASYMMETRY = 2.0  # one kind of miss at least twice the other: "mostly"
BOOTSTRAP = 1000
SEED = 20261222
GROUPS = ("horizon", "weekday", "branch_id", "cohort", "segment", "period")
STATUSES = ("scored", "no_actual", "no_interval", "closed")
OUTCOMES = ("inside", "above_upper", "below_lower")


def prepare(rows: pd.DataFrame) -> pd.DataFrame:
    """Status, outcome, width and error per row; adds weekday and period (the origin's month)."""
    r = rows.copy()
    if "origin" not in r.columns and "training_cutoff" in r.columns:
        r["origin"] = r["training_cutoff"]
    for c in ("lower", "upper", "actual"):
        if c not in r.columns:
            r[c] = np.nan
        r[c] = pd.to_numeric(r[c], errors="coerce")
    r["date"], r["origin"] = pd.to_datetime(r["date"]), pd.to_datetime(r["origin"])
    if "day_status" in r.columns:  # a declared closure only: a 0 forecast on a day that sold is a miss (code review)
        closed = r["day_status"] == "declared_closed"
    elif "method" in r.columns:
        closed = r["method"].isin(["declared_closure", "declared_closed_weekday"])
    else:  # no metadata: a closure is never inferred from a 0 forecast (a 0 on a day that sold is a miss; PR #2)
        closed = pd.Series(False, index=r.index)
    r["status"] = np.select(
        [r["actual"].isna(), closed, r["lower"].isna() | r["upper"].isna()],
        ["no_actual", "closed", "no_interval"],
        default="scored",
    )
    scored = r["status"] == "scored"
    below = np.where(r["actual"] < r["lower"], "below_lower", "inside")
    side = np.where(r["actual"] > r["upper"], "above_upper", below)
    r["outcome"] = np.where(scored, side, None)
    r["width"] = (r["upper"] - r["lower"]).where(scored)
    r["rel_width"] = (r["width"] / r["point"]).where(scored & (r["point"] > 0))
    r["error"] = (r["point"] - r["actual"]).where(scored)
    r["weekday"] = r["date"].dt.day_name()
    r["period"] = r["origin"].dt.strftime("%Y-%m")
    r["block"] = ((r["date"] - r["date"].min()).dt.days // HORIZON).astype("Int64")  # by target day
    return r


def _cluster_key(scored: pd.DataFrame) -> pd.Series:
    if scored["branch_id"].nunique() >= MIN_CLUSTERS:
        return scored["branch_id"].astype(str)
    return scored["branch_id"].astype(str) + "|" + scored["block"].astype(str)


def coverage_interval(scored: pd.DataFrame, seed: int = SEED, n: int = BOOTSTRAP) -> tuple[float, float] | None:
    """95% cluster-bootstrap interval of coverage (module doc); None with fewer than 2 clusters."""
    if scored.empty:
        return None
    key = _cluster_key(scored)
    inside = (scored["outcome"] == "inside").groupby(key).agg(["sum", "count"])
    if len(inside) < 2:
        return None
    rng = np.random.default_rng(seed)
    hits, counts = inside["sum"].to_numpy(float), inside["count"].to_numpy(float)
    picks = rng.integers(0, len(inside), size=(n, len(inside)))
    stats = hits[picks].sum(axis=1) / counts[picks].sum(axis=1)
    lo, hi = np.percentile(stats, [2.5, 97.5])
    return round(float(lo), 4), round(float(hi), 4)


def _pct(numerator: float, denominator: float) -> float | None:
    """100 * numerator / denominator, None when the denominator is 0 (no actual sales to compare with)."""
    return round(float(numerator) / float(denominator) * 100, 2) if denominator else None


def _summary(g: pd.DataFrame) -> dict[str, object]:
    s = g[g["status"] == "scored"]
    n = len(s)
    out: dict[str, object] = {
        "rows": len(g),
        **{f"rows_{k}": int((g["status"] == k).sum()) for k in STATUSES},
        "branches": int(s["branch_id"].nunique()),
        "origins": int(s["origin"].nunique()),
        "blocks": int(s["block"].nunique()),
    }
    if n == 0:
        return out
    inside = s["outcome"] == "inside"
    ci = coverage_interval(s)
    inside_rows = s[inside]
    out |= {
        "coverage": round(float(inside.mean()), 4),
        "coverage_ci_low": None if ci is None else ci[0],
        "coverage_ci_high": None if ci is None else ci[1],
        "above_upper": round(float((s["outcome"] == "above_upper").mean()), 4),
        "below_lower": round(float((s["outcome"] == "below_lower").mean()), 4),
        "median_rel_width": round(float(s["rel_width"].median()), 4) if s["rel_width"].notna().any() else None,
        "mean_width": round(float(s["width"].mean()), 2),
        "bias_pct": _pct(s["error"].sum(), s["actual"].abs().sum()),
        "wape_pct": _pct(s["error"].abs().sum(), s["actual"].abs().sum()),
        "inside_wape_pct": _pct(inside_rows["error"].abs().sum(), inside_rows["actual"].abs().sum()),
    }
    out["verdict"] = verdict(out)
    return out


def verdict(summary: Mapping[str, Any], level: float = LEVEL, tolerance: float = TOLERANCE) -> str:
    """One word for a group's intervals (module doc)."""
    n = int(summary.get("rows_scored", 0) or 0)
    if n < MIN_ROWS or summary.get("coverage") is None:
        return "too_few_rows"
    cov = float(summary["coverage"])
    above, below = float(summary["above_upper"]), float(summary["below_lower"])
    if cov > level + tolerance:
        return "too_wide"
    if cov >= level - tolerance:
        return "calibrated"
    if above >= ASYMMETRY * below:
        return "under_forecast"
    if below >= ASYMMETRY * above:
        return "over_forecast"
    return "too_narrow"


def summarize(rows: pd.DataFrame, by: str | None = None) -> pd.DataFrame:
    """One row per group of `by` (None: overall). `rows` from prepare()."""
    if by is None:
        return pd.DataFrame([{"group": "all", **_summary(rows)}])
    if by not in rows.columns:
        return pd.DataFrame()
    out = [{"group": str(k), **_summary(g)} for k, g in rows.groupby(by, dropna=False, sort=True)]
    return pd.DataFrame(out)


def diagnose(rows: pd.DataFrame, groups: Sequence[str] = GROUPS) -> dict[str, pd.DataFrame]:
    """Overall and per group; a group whose column is absent (no cohort, no segment) is left out."""
    r = prepare(rows)
    out = {"all": summarize(r)}
    for g in groups:
        table = summarize(r, g)
        if not table.empty:
            out[g] = table
    return out


def explain(tables: dict[str, pd.DataFrame]) -> list[str]:
    """Plain sentences: the overall verdict, then the groups whose verdict differs from it (most rows first)."""
    overall = tables["all"].iloc[0]
    lines = [
        f"overall: {overall.get('verdict', 'too_few_rows')} (coverage {overall.get('coverage')} against {LEVEL}, "
        f"95% CI {overall.get('coverage_ci_low')}..{overall.get('coverage_ci_high')}, "
        f"{overall.get('rows_scored')} rows, {overall.get('branches')} branches, {overall.get('blocks')} "
        f"blocks of 14 target days; above upper {overall.get('above_upper')}, below lower "
        f"{overall.get('below_lower')})"
    ]
    for name, table in tables.items():
        if name == "all" or "verdict" not in table.columns:
            continue
        odd = table[(table["verdict"] != overall.get("verdict")) & (table["verdict"] != "too_few_rows")]
        for _, row in odd.sort_values("rows_scored", ascending=False).head(5).iterrows():
            coverage, n = row["coverage"], row["rows_scored"]
            lines.append(f"{name} {row['group']}: {row['verdict']} (coverage {coverage}, {n} rows)")
    return lines
