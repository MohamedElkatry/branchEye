"""The assistant's tools. Each tool is a .NET endpoint, called with the USER's token.

Keep tools few and coarse (12-15). Later, generate input_schema from .NET's OpenAPI spec so the tool
definitions can never drift from the endpoints.
"""

from __future__ import annotations

from contracts.results import TARGETS
from contracts.tools import ToolSpec

# The forecast engine's horizon (engines/forecast/backtest.py HORIZON_DAYS). Not imported, so the agent does not load
# the forecast stack; tests/test_forecast_tool_contract.py fails if the two ever differ.
FORECAST_HORIZON_DAYS = 14

# Formats are enforced by the Tool Gateway (agent/tool_gateway.py), whatever the LLM provider supports.
PERIOD = {
    "type": "string",
    "maxLength": 32,
    "pattern": r"^(today|this_week|last_week|this_month|last_month|\d{4}-\d{2}-\d{2}\.\.\d{4}-\d{2}-\d{2})$",
    "description": "today | this_week | last_week | this_month | last_month | YYYY-MM-DD..YYYY-MM-DD",
}
BRANCH = {
    "type": "string",
    "maxLength": 64,
    "pattern": r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,63}$",
    "description": "Branch id. Omit for all branches the user can see.",
}
DATE = {"type": "string", "pattern": r"^\d{4}-\d{2}-\d{2}$", "description": "YYYY-MM-DD"}

TOOLS: list[ToolSpec] = [
    ToolSpec(
        name="get_kpis",
        endpoint="/ai/tools/kpis",
        permission="analytics.read",
        description="Headline KPIs (net sales, orders, AOV, cost of sales %, waste %, labour %, "
        "operating profit and margin) for a period, per branch or for all branches.",
        input_schema={"type": "object", "properties": {"period": PERIOD, "branch_id": BRANCH}, "required": ["period"]},
    ),
    ToolSpec(
        name="compare_periods",
        endpoint="/ai/tools/kpis/compare",
        permission="analytics.read",
        description="Compare KPIs between two periods (e.g. this month vs last month).",
        input_schema={
            "type": "object",
            "properties": {"period": PERIOD, "compare_to": PERIOD, "branch_id": BRANCH},
            "required": ["period", "compare_to"],
        },
    ),
    ToolSpec(
        name="get_branch_ranking",
        endpoint="/ai/tools/branches/ranking",
        permission="analytics.read",
        description="Rank branches by a metric for a period.",
        input_schema={
            "type": "object",
            "properties": {
                "metric": {
                    "enum": [
                        "net_sales",
                        "operating_profit",
                        "operating_margin_pct",
                        "cost_of_sales_pct",
                        "waste_pct",
                        "labour_pct",
                    ]
                },
                "period": PERIOD,
            },
            "required": ["metric", "period"],
        },
    ),
    ToolSpec(
        name="get_sales_breakdown",
        endpoint="/ai/tools/sales/breakdown",
        permission="analytics.read",
        description="Sales split by product, category, hour, weekday or channel.",
        input_schema={
            "type": "object",
            "properties": {
                "by": {"enum": ["product", "category", "hour", "weekday", "channel"]},
                "period": PERIOD,
                "branch_id": BRANCH,
                "top": {"type": "integer", "minimum": 1, "maximum": 50},
            },
            "required": ["by", "period"],
        },
    ),
    ToolSpec(
        name="get_forecast",
        endpoint="/ai/results/forecasts",
        permission="forecast.read",
        description=f"Daily forecast for up to {FORECAST_HORIZON_DAYS} days of net sales (default), orders or average "
        "order value (aov), from the latest published run, with intervals only where validated and the served "
        "model's backtest error. An internal estimate, not an official KPI: always show its validation_label. "
        "There is no weekly total: never add days together.",
        input_schema={
            "type": "object",
            "properties": {
                "branch_id": BRANCH,
                "horizon_days": {"type": "integer", "minimum": 1, "maximum": FORECAST_HORIZON_DAYS},
                # C-002: one forecast result per target; always sent (C-006 filter), so another target is never
                # read as net sales
                "target": {"enum": list(TARGETS), "default": "net_sales"},
            },
        },
    ),
    ToolSpec(
        name="get_alerts",
        endpoint="/ai/results/alerts",
        permission="alerts.read",
        description="Open alerts (anomalies) with severity and evidence.",
        input_schema={
            "type": "object",
            "properties": {"branch_id": BRANCH, "severity": {"enum": ["critical", "high", "medium", "low"]}},
        },
    ),
    ToolSpec(
        name="get_root_causes",
        endpoint="/ai/results/root-causes",
        permission="analytics.read",
        description="Explain what drove a change in a metric. Use for 'why' questions.",
        input_schema={
            "type": "object",
            "properties": {
                "metric": {"enum": ["net_sales", "operating_profit", "cost_of_sales_pct", "waste_cost", "labour_pct"]},
                "branch_id": BRANCH,
                "period": PERIOD,
                "compare_to": {"enum": ["previous_period", "same_period_last_year", "forecast"]},
            },
            "required": ["metric", "period"],
        },
    ),
    ToolSpec(
        name="get_product_matrix",
        endpoint="/ai/results/products",
        permission="products.read",
        description="Product performance classes (Stars, Puzzles, Plowhorses, Dogs) with margin and mix.",
        input_schema={"type": "object", "properties": {"branch_id": BRANCH, "period": PERIOD}},
    ),
    ToolSpec(
        name="get_inventory_status",
        endpoint="/ai/results/inventory",
        permission="inventory.read",
        description="Stock levels, days of cover, stock-out risk and suggested order quantities.",
        input_schema={"type": "object", "properties": {"branch_id": BRANCH, "only_at_risk": {"type": "boolean"}}},
    ),
    ToolSpec(
        name="get_supplier_prices",
        endpoint="/ai/results/supplier-prices",
        permission="inventory.read",
        description="Supplier unit prices per item now and before, the change in %, and other suppliers' prices "
        "for the same item (C-048).",
        input_schema={"type": "object", "properties": {"branch_id": BRANCH, "period": PERIOD}},
    ),
    ToolSpec(
        name="get_waste_summary",
        endpoint="/ai/results/waste",
        permission="inventory.read",
        description="Waste cost by reason, item and branch.",
        input_schema={"type": "object", "properties": {"branch_id": BRANCH, "period": PERIOD}},
    ),
    ToolSpec(
        name="get_staffing_plan",
        endpoint="/ai/results/labour",
        permission="labour.read",
        description="Staff needed vs scheduled per hour, over/under-staffing.",
        input_schema={"type": "object", "properties": {"branch_id": BRANCH, "date": DATE}},
    ),
    ToolSpec(
        name="get_insights",
        endpoint="/ai/results/insights",
        permission="insights.read",
        description="Current insights and recommendations with expected impact.",
        input_schema={
            "type": "object",
            "properties": {"branch_id": BRANCH, "kind": {"enum": ["opportunity", "risk", "observation"]}},
        },
    ),
    ToolSpec(
        name="investigate",
        endpoint="/ai/workflows/investigate",
        method="POST",
        permission="analytics.read",
        description="Run a full investigation (metrics -> anomalies -> root causes -> recommendations) "
        "for one branch and period. Use for open questions like 'what is wrong with branch X?'.",
        input_schema={
            "type": "object",
            "properties": {"branch_id": BRANCH, "period": PERIOD},
            "required": ["branch_id", "period"],
        },
    ),
    ToolSpec(
        name="get_calendar_context",
        endpoint="local:calendar_context",  # answered inside the AI service (agent/calendar_tool.py), not by .NET
        permission="analytics.read",
        # the forecast service's own description (data/calendar_context.py TOOL_SCHEMA). It takes branch_ids, which
        # the adapter fills from the trusted scope
        description=(
            "Official calendar context for the user's branches: business dates, Hijri dates, weekends, declared "
            "opening/closure, holidays, Ramadan and Eid (expected or confirmed), as known now. "
            "Use it for any question about dates or upcoming events. Never work out a date yourself."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "branch_id": BRANCH,
                "start_date": DATE,
                "end_date": {**DATE, "description": "YYYY-MM-DD, at most 92 days after start_date"},
                "include_days": {"type": "boolean", "default": True, "description": "false: events and coverage only"},
            },
            "required": ["start_date", "end_date"],
        },
    ),
    ToolSpec(
        name="create_purchase_request_draft",
        endpoint="/purchase-requests/drafts",
        method="POST",
        permission="purchasing.create",
        kind="draft",
        description="Create a DRAFT purchase request. It is never submitted; the user confirms it in the app.",
        input_schema={
            "type": "object",
            "properties": {
                "branch_id": BRANCH,
                "lines": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "item_id": {"type": "string", "maxLength": 64},
                            "qty": {"type": "number", "exclusiveMinimum": 0},
                        },
                        "required": ["item_id", "qty"],
                        "additionalProperties": False,
                    },
                    "minItems": 1,
                    "maxItems": 100,
                },
            },
            "required": ["branch_id", "lines"],
        },
    ),
]

# The LLM may only send declared arguments: no extra keys at the top level (the gateway drops them) or
# inside nested objects (the gateway rejects them).
for _t in TOOLS:
    _t.input_schema.setdefault("additionalProperties", False)

BY_NAME = {t.name: t for t in TOOLS}
