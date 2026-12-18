"""Phase 1 end-to-end check.

Pulls every dataset from the mock .NET backend (in-process, no servers needed), runs the Metrics engine
through the orchestrator, and compares the monthly numbers with datasets/coffee_chain/consistency_check.csv.

    python -m scripts.run_metrics
"""

from __future__ import annotations

from pathlib import Path
from typing import cast

import httpx

import pandas as pd
from fastapi.testclient import TestClient

from clients.dotnet_client import DotNetClient
from connect.orchestrator import Orchestrator
from connect.signal_store import SignalStore
from data.snapshot import build_snapshot
from engines.registry import all_engines
from mock_dotnet.main import app as mock_app

CHECK = Path(__file__).resolve().parent.parent / "datasets" / "coffee_chain" / "consistency_check.csv"
PAIRS = {
    "revenue": "net_sales",
    "cogs_recipe": "cogs",
    "waste": "waste_cost",
    "opex": "opex",
    "labour": "labour_cost",
    "profit": "operating_profit",
    "margin_pct": "operating_margin_pct",
}


def compare(monthly: pd.DataFrame) -> pd.DataFrame:
    ref = pd.read_csv(CHECK, dtype={"store_id": str}).set_index(["store_id", "month"])
    ours = monthly.copy()
    ours.index = ours.index.set_names(["store_id", "month"])
    rows = []
    for ref_col, our_col in PAIRS.items():
        diff = (ours[our_col].reindex(ref.index) - ref[ref_col]).abs()
        rows.append({"metric": our_col, "max_abs_diff": round(float(diff.max()), 4)})
    return pd.DataFrame(rows)


def main() -> None:
    client = DotNetClient(
        "http://mock", "dev-service-token", http=cast(httpx.Client, TestClient(mock_app))
    )  # same interface
    snap = build_snapshot(client)
    print(f"snapshot {snap.snapshot_id}: " + ", ".join(f"{k}={len(v):,}" for k, v in snap.tables.items()))
    print("quality:", "PASSED" if snap.quality.passed else snap.quality.errors, snap.quality.warnings or "")
    report = Orchestrator(all_engines(), SignalStore()).run(snap)
    for name in report.order:
        print(f"  {name:<20} {report.status[name]:<10} {'; '.join(report.warnings[name])[:80]}")
    monthly = report.outputs["metrics"].data["month"]
    print("\nMonthly metrics (first rows):")
    print(
        monthly[["net_sales", "cogs", "waste_cost", "opex", "operating_profit", "operating_margin_pct"]]
        .round(2)
        .head(6)
        .to_string()
    )
    print("\nDifference vs consistency_check.csv (should be ~0):")
    print(compare(monthly).to_string(index=False))


if __name__ == "__main__":
    main()
