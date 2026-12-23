"""Which tools the LLM is offered (plan ASSISTANT_AGENTS.md G9).

A tool whose backend exists on neither side would always come back empty, which invites "0" answers. Those tools
stay in the catalog (their .NET contracts are documented) but are hidden until their engine or endpoint exists.
"""

from __future__ import annotations

from agent.tools.catalog import TOOLS

# root_cause, inventory and labour are PlannedEngine; no engine publishes `waste`; `investigate` has no endpoint. The
# anomaly and product_performance engines are real but publish SIGNALS only, never an `alerts` or `products` result
# (their findings reach users through `insights`), so those two tools would answer "none" when findings exist. The
# calendar tool is wired to a stub (no holidays, Hijri dates or events) until the forecast branch merges.
# tests/test_tool_availability.py fails if an offered tool reads a kind a run does not publish.
NO_BACKEND = frozenset(
    {
        "get_root_causes",
        "get_inventory_status",
        "get_staffing_plan",
        "get_waste_summary",
        "investigate",
        "get_alerts",
        "get_product_matrix",
        "get_calendar_context",
    }
)
ALL_TOOLS = frozenset(t.name for t in TOOLS)


def enabled_tools(setting: str = "") -> frozenset[str]:
    """BE_ASSISTANT_TOOLS: "" = every tool with a backend, "all" = every catalog tool, else a comma-separated list."""
    value = setting.strip()
    if not value:
        return ALL_TOOLS - NO_BACKEND
    if value.lower() == "all":
        return ALL_TOOLS
    names = frozenset(n.strip() for n in value.split(",") if n.strip())
    unknown = names - ALL_TOOLS
    if unknown:
        raise ValueError(f"BE_ASSISTANT_TOOLS: unknown tools {sorted(unknown)}")
    return names
