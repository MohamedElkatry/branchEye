"""Phase 8: interval diagnostics on a benchmark DEVELOPMENT run (engines/forecast/interval_diagnostics.py).

    python -m eval.interval_diagnostics <results folder>          # e.g. data/external/results/sandwich_dev_...

Refuses a test-window run: the public test windows were opened on 19 Dec 2026 and are spent (CLAUDE.md rule 7;
docs/plans/PRE_LAUNCH_HARDENING.md). Cohorts use only what is known at each origin: size = the branch's MASE scale
against the median of the branches at the same origin (large / small); history = the branch's status at that origin
(`forecast` = mature, `short_history` = young). Evidence category: PUBLIC_BENCHMARK, development window. Numbers from
the Recruit data are not committed to the public repo (licence: research only); print them locally only.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

from engines.forecast import interval_diagnostics as idg


def load(folder: Path) -> tuple[pd.DataFrame, dict]:
    config = json.loads((folder / "config.json").read_text())
    if config.get("part") != "dev" or "_test_" in folder.name:
        raise SystemExit(f"{folder.name}: not a development run; the test windows are spent and never diagnosed")
    rows = pd.read_parquet(folder / "rows.parquet")
    branches = pd.read_parquet(folder / "branches.parquet")
    return with_cohorts(rows, branches), config


def with_cohorts(rows: pd.DataFrame, branches: pd.DataFrame) -> pd.DataFrame:
    """size x history cohort per (branch, origin), from facts known at that origin only."""
    median = rows.groupby("origin")["scale"].transform("median")
    size = np.where(rows["scale"] >= median, "large", "small")
    status = branches.set_index(["branch_id", "origin"])["status"]
    hist = status.reindex(pd.MultiIndex.from_frame(rows[["branch_id", "origin"]])).to_numpy()
    history = np.where(hist == "short_history", "young", "mature")
    return rows.assign(cohort=[f"{s}/{h}" for s, h in zip(size, history, strict=True)])


def markdown(table: pd.DataFrame) -> str:
    """A GitHub table without extra dependencies; empty cells for missing values."""

    def cell(v: object) -> str:
        return "" if v is None or (isinstance(v, float) and np.isnan(v)) else str(v).replace("|", "\\|")

    head = "| " + " | ".join(table.columns) + " |"
    rule = "|" + "|".join("---" for _ in table.columns) + "|"
    body = ["| " + " | ".join(cell(v) for v in row) + " |" for row in table.itertuples(index=False)]
    return "\n".join([head, rule, *body])


def report(tables: dict[str, pd.DataFrame], config: dict) -> str:
    cols = ["group", "rows_scored", "branches", "blocks", "coverage", "coverage_ci_low", "coverage_ci_high",
            "above_upper", "below_lower", "median_rel_width", "bias_pct", "inside_wape_pct", "verdict"]  # fmt: skip
    parts = [
        f"## {config['dataset']} development run `{config['engine_key']}` (PUBLIC_BENCHMARK, dev window ending "
        f"{config['split']['dev_end']})",
        "",
        *[f"- {line}" for line in idg.explain(tables)],
    ]
    for name, table in tables.items():
        shown = table[[c for c in cols if c in table.columns]]
        parts += ["", f"### by {name}", "", markdown(shown)]
    return "\n".join(parts)


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("folder", type=Path)
    args = p.parse_args()
    rows, config = load(args.folder)
    print(report(idg.diagnose(rows), config))


if __name__ == "__main__":
    main()
