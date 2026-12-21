"""Production readiness (step 3): wall time and memory of one full forecast run for N synthetic branches.

    python -m eval.runtime_scale --branches 192 [--days 730]          # inside the image: docker run ... (below)
    docker run --rm --network none brancheye-ai python -m eval.runtime_scale --branches 192

SYNTHETIC data only (seeded): one sales line per branch and day with a weekly pattern, a slow trend, noise, a few
missing days and one branch in four closed on Fridays; every branch has the same history length. The run is the real
`ForecastEngine().run` on a real Snapshot with the engine's defaults (pooled model, foundation models, bias
correction), so it times the marts, every backtest, the per-origin pool fits and the intervals. Prints wall time,
peak resident memory, served models and the number of points. Not an accuracy measurement.
"""

from __future__ import annotations

import argparse
import platform
import resource
import time
from collections import Counter

import numpy as np
import pandas as pd

from contracts.data import Capabilities, Product
from data.quality import QualityReport
from data.snapshot import Snapshot

SEED = 7


def sales_lines(branches: int, days: int, end: str = "2026-11-30") -> pd.DataFrame:
    rng = np.random.default_rng(SEED)
    dates = pd.date_range(end=end, periods=days)
    weekly = np.array([0.9, 0.95, 1.0, 1.05, 1.2, 1.35, 1.1])
    rows = []
    for b in range(branches):
        level = rng.uniform(2_000, 20_000)
        trend = rng.uniform(-0.0003, 0.0006)
        shape = weekly * rng.uniform(0.9, 1.1, 7)
        t = np.arange(days)
        values = level * shape[dates.day_of_week] * np.exp(trend * t) * rng.lognormal(0, 0.12, days)
        keep = rng.random(days) > 0.01  # about 1% missing days
        if b % 4 == 0:
            keep &= dates.day_of_week != 4  # closed on Fridays
        for d, v in zip(dates[keep], values[keep], strict=True):
            rows.append((f"l{b}-{d:%Y%m%d}", f"o{b}-{d:%Y%m%d}", f"br{b:03d}", d, "12:00:00", "p1", 1.0, v, v))
    cols = ["line_id", "order_id", "branch_id", "business_date", "time", "product_id", "qty", "unit_price"]
    return pd.DataFrame(rows, columns=[*cols, "net_amount"]).assign(discount=0.0)


def synthetic_snapshot(branches: int, days: int) -> Snapshot:
    caps = Capabilities(tenant_id="synthetic-scale", available=["sales"], data_origin="synthetic")
    products = pd.DataFrame([Product(product_id="p1", name="all sales", category="all", list_price=1.0).model_dump()])
    lines = sales_lines(branches, days)
    return Snapshot("snap_scale", caps, {"sales-lines": lines, "products": products}, QualityReport())


def peak_memory() -> str:
    """This process's peak, the largest worker's, and the container's (cgroup v2 memory.peak) when readable."""
    to_mb = (lambda b: b / 2**20) if platform.system() == "Darwin" else (lambda kib: kib / 1024)
    own = to_mb(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
    child = to_mb(resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss)
    text = f"peak memory {own:.0f} MB (largest worker {child:.0f} MB)"
    try:
        text += f"; container peak {int(open('/sys/fs/cgroup/memory.peak').read()) / 2**20:.0f} MB"  # noqa: SIM115
    except (OSError, ValueError):
        pass
    return text


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--branches", type=int, default=192)
    p.add_argument("--days", type=int, default=730)
    p.add_argument("--workers", default=None, help="BE_FORECAST_WORKERS for this run: 'auto' or N (default: as set)")
    a = p.parse_args()

    from engines.base import RunContext
    from engines.forecast import bias, foundation, parallel, pooled
    from engines.forecast.engine import ForecastEngine

    if a.workers is not None:
        parallel.WORKERS = parallel.parse_workers({"BE_FORECAST_WORKERS": a.workers})
    t0 = time.perf_counter()
    snap = synthetic_snapshot(a.branches, a.days)
    built = time.perf_counter() - t0
    print(
        f"{a.branches} synthetic branches x {a.days} days (built in {built:.0f} s); pooled {pooled.ENABLED}, "
        f"foundation {foundation.ENABLED} (available {foundation.available()}, point {foundation.POINT}), bias "
        f"{bias.ENABLED}; workers {parallel.workers_for(a.branches)}"
    )
    t1 = time.perf_counter()
    out = ForecastEngine().run(RunContext(run_id="run_scale", snapshot=snap, outputs={}))
    wall = time.perf_counter() - t1
    res = out.result or {}
    served = Counter(b.get("model") for b in res.get("branches", []) if b.get("status") != "excluded")
    with_intervals = sum(bool((b.get("intervals") or {}).get("accepted")) for b in res.get("branches", []))
    print(f"status {out.status}; wall time {wall:.0f} s ({wall / a.branches:.2f} s per branch); {peak_memory()}")
    print(f"output_hash {res.get('output_hash')}; parallel {parallel.last_run or 'not used'}")
    print(f"points {len(res.get('points', []))}; branches with intervals {with_intervals}; served {dict(served)}")
    for w in out.warnings[:5]:
        print("warning:", w[:160])


if __name__ == "__main__":
    main()
