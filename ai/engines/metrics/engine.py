"""Metrics Engine (Phase 1). The foundation: every other engine and every chat answer uses these numbers.

Money is computed in float64 and rounded to cents at the output boundary (2 dp). If a client needs exact
accounting precision, switch the aggregation to Decimal here; nothing else in the system changes.
"""

from __future__ import annotations

from typing import Literal, cast

import pandas as pd

from contracts.results import EngineRun, MetricRow, MetricsResult
from data.marts import safe_div
from engines.base import Engine, EngineOutput, RunContext
from engines.metrics.formulas import METRIC_VERSION, REGISTRY


class MetricsEngine(Engine):
    name = "metrics"
    version = "0.1.1"  # no infinite percentages; labour cost unknown until its accounts are declared
    requires = ("sales",)
    result_kind = "metrics"

    def compute(self, ctx: RunContext) -> dict[str, pd.DataFrame]:
        """Day and month KPIs per branch, read from the marts (data/marts.py) so every engine, screen and
        chat answer uses one definition. COGS = recipe x price in force that day (BOM module) or
        qty x product.unit_cost. A value a branch's POS does not track stays NaN and is not published."""
        m = ctx.marts
        day = m.branch_daily[~m.branch_daily["is_missing_day"]].copy()
        day["day"] = day["business_date"].dt.strftime("%Y-%m-%d")
        frames = {"day": day.set_index(["branch_id", "day"]), "month": m.branch_month.set_index(["branch_id", "month"])}

        out: dict[str, pd.DataFrame] = {}
        for grain, src in frames.items():
            df = src[[c for c in ("net_sales", "orders", "items_sold", "cogs", "waste_cost") if c in src]].copy()
            waste = df["waste_cost"].fillna(0.0) if "waste_cost" in df else 0.0
            df["aov"] = safe_div(df["net_sales"], df["orders"])
            df["cost_of_sales_pct"] = safe_div(df["cogs"] + waste, df["net_sales"]) * 100
            if "waste_cost" in df:
                df["waste_pct"] = safe_div(df["waste_cost"], df["net_sales"]) * 100
            if grain == "month":
                for c in ("opex", "labour_cost", "labour_pct", "operating_profit", "operating_margin_pct"):
                    if c in src:
                        df[c] = src[c]
            out[grain] = df.round(4)
        return out

    def run(self, ctx: RunContext) -> EngineOutput:
        frames = self.compute(ctx)
        rows: list[MetricRow] = []
        for grain, df in frames.items():
            long = df.reset_index().melt(id_vars=["branch_id", grain], var_name="metric", value_name="value")
            long = long.dropna(subset=["value"])
            for r in long.itertuples(index=False):
                unit = REGISTRY[r.metric].unit
                rows.append(
                    MetricRow(
                        branch_id=str(r.branch_id),
                        grain=cast(Literal["day", "month"], grain),
                        period_key=getattr(r, grain),
                        metric=r.metric,
                        value=round(float(r.value), 2),
                        unit=cast(Literal["money", "count", "pct", "ratio"], unit),
                    )
                )
        result = MetricsResult(
            run=EngineRun(
                run_id=ctx.run_id,
                tenant_id=ctx.snapshot.tenant_id,
                engine_name=self.name,
                engine_version=self.version,
                input_snapshot_id=ctx.snapshot.snapshot_id,
            ),
            metric_version=METRIC_VERSION,
            rows=rows,
        )
        return EngineOutput(data=frames, result=result.model_dump(mode="json"))
