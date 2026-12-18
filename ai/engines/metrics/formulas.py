"""Metrics registry: ONE definition per metric, used by dashboards, engines and the agent alike.

Never re-implement a formula somewhere else (not in .NET, not in a prompt). Bump METRIC_VERSION when
any definition changes, so old and new reports can be told apart.
"""

from __future__ import annotations

from dataclasses import dataclass

METRIC_VERSION = "1.0.0"


@dataclass(frozen=True)
class MetricDef:
    name: str
    unit: str  # money | count | pct | ratio
    grains: tuple[str, ...]
    formula: str
    needs: tuple[str, ...] = ()  # capabilities


REGISTRY: dict[str, MetricDef] = {
    m.name: m
    for m in [
        MetricDef("net_sales", "money", ("day", "month"), "sum(sales_line.net_amount)", ("sales",)),
        MetricDef("orders", "count", ("day", "month"), "count(distinct sales_line.order_id)", ("sales",)),
        MetricDef("items_sold", "count", ("day", "month"), "sum(sales_line.qty)", ("sales",)),
        MetricDef("aov", "money", ("day", "month"), "net_sales / orders", ("sales",)),
        MetricDef(
            "cogs",
            "money",
            ("day", "month"),
            "BOM module: sum(qty * bom.qty_per_unit * item price effective that day); "
            "otherwise: sum(qty * product.unit_cost)",
            ("sales",),
        ),
        MetricDef("waste_cost", "money", ("day", "month"), "sum(waste.cost)", ("waste",)),
        MetricDef("cost_of_sales_pct", "pct", ("day", "month"), "(cogs + waste_cost) / net_sales * 100", ("sales",)),
        MetricDef("waste_pct", "pct", ("day", "month"), "waste_cost / net_sales * 100", ("waste",)),
        MetricDef("opex", "money", ("month",), "sum(expenses.amount)", ("expenses",)),
        MetricDef(
            "labour_cost", "money", ("month",), "sum(expenses where account in labour_account_codes)", ("expenses",)
        ),
        MetricDef("labour_pct", "pct", ("month",), "labour_cost / net_sales * 100", ("expenses",)),
        MetricDef("operating_profit", "money", ("month",), "net_sales - cogs - waste_cost - opex", ("expenses",)),
        MetricDef("operating_margin_pct", "pct", ("month",), "operating_profit / net_sales * 100", ("expenses",)),
    ]
}


def safe_div(a, b):
    """Division that returns NaN instead of crashing or inventing a number when b is 0."""
    return a / b.where(b != 0) if hasattr(b, "where") else (a / b if b else float("nan"))
