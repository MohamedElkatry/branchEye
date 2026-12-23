"""Shadow runtime benchmark, NOT an SLA: wall time and coverage of the Chronos-3 candidate per tenant size, with the
real pinned model and the shadow's budget and hard timeout as set (BE_FORECAST_SHADOW_BUDGET_S / _TIMEOUT_S).

    HF_HUB_OFFLINE=1 python -m eval.shadow_runtime --branches 5 25 100 200 --days 400

Synthetic tenants (eval.runtime_scale.synthetic_snapshot). Each branch's training cutoff is the snapshot's last day;
contexts and batches exactly as the shadow engine builds them (engines/forecast_shadow.shadow_batches); one spawned
candidate process per tenant, as at night (model load included). The 10/15-minute limits become production SLAs only
after this runs in the production image with the real tenant sizes (docs/plans/CHRONOS3_SHADOW_PLAN.md §10).
"""

from __future__ import annotations

import argparse
import platform
from typing import Any

import pandas as pd


def measure(branches: int, days: int) -> dict[str, Any]:
    from data.marts import Marts
    from engines.forecast.closures import BranchMeta, branch_meta
    from engines.forecast.data_checks import branch_frame
    from engines.forecast.foundation import HORIZON
    from engines.forecast_shadow.engine import BUDGET_S, TIMEOUT_S, run_candidate, shadow_batches
    from eval.runtime_scale import synthetic_snapshot

    snap = synthetic_snapshot(branches=branches, days=days)
    marts, metas = Marts(snap), branch_meta(snap)
    ids = sorted(marts.branch_daily["branch_id"].astype(str).unique())
    frames = {b: branch_frame(marts.branch_daily, marts.sales, b, "net_sales", metas.get(b, BranchMeta())) for b in ids}
    batches, short = shadow_batches(frames, metas, {b: pd.Timestamp(snap.window[1]) for b in ids})
    run = run_candidate(batches, HORIZON, budget_s=BUDGET_S, timeout_s=TIMEOUT_S)
    eligible = sum(len(batch_ids) for batch_ids, _ in batches)
    return {
        "branches": branches,
        "days": days,
        "eligible": eligible,
        "scored": len(run.forecasts),
        "batches": len(batches),
        "outcome": run.outcome,
        "wall_s": round(run.wall_s, 1),
        "budget_s": BUDGET_S,
        "hard_timeout_s": TIMEOUT_S,
    }


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--branches", type=int, nargs="+", default=[5, 25, 100])
    p.add_argument("--days", type=int, default=400)
    a = p.parse_args()
    rows = [measure(n, a.days) for n in a.branches]
    cols = list(rows[0])
    print(f"machine: {platform.platform()} ({platform.processor() or platform.machine()})")
    print("| " + " | ".join(cols) + " |\n|" + "---|" * len(cols))
    for r in rows:
        print("| " + " | ".join(str(r[c]) for c in cols) + " |")


if __name__ == "__main__":
    main()
