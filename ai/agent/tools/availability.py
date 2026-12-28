"""Which tools the LLM is offered (plan ASSISTANT_AGENTS.md G9).

A tool whose backend exists on neither side would always come back empty, which invites "0" answers. Those tools
stay in the catalog (their .NET contracts are documented) but are hidden until their engine or endpoint exists.
"""

from __future__ import annotations

import re

from agent.tools.catalog import TOOLS
from agent.words import normalize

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
        "get_supplier_prices",  # the supplier-prices result exists (C-048); offered after a real-model gate run with it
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


# A question about a topic whose only tool is hidden gets a fixed "not available yet" line from code, whatever the model
# writes (agent/loop.py LIMITATIONS). Words are matched after normalize(); `also`, when set, must match too (the waste %
# and the labour % are KPIs, so only the detail they can't give is said to be missing).
_TOPICS: dict[str, tuple[str, re.Pattern[str], re.Pattern[str] | None]] = {
    "inventory": (
        "get_inventory_status",
        re.compile(r"\binventory\b|\bstock|\bdays of cover\b|مخزون|المخزن|نفاد|نفاذ"),
        None,
    ),
    "waste_detail": (
        "get_waste_summary",
        re.compile(r"\bwaste|هدر|الهالك"),
        re.compile(r"\breasons?\b|\bitems?\b|\bproducts?\b|\bwhy\b|\bcause|سبب|اسباب|صنف|اصناف|منتج|ليش|ليه|لماذا"),
    ),
    "staffing": (
        "get_staffing_plan",
        re.compile(r"\bstaff|\bemployees?\b|\bshifts?\b|\brosters?\b|موظف|ورديات|ورديه|مناوبات"),
        None,
    ),
    "product_classes": (
        "get_product_matrix",
        re.compile(r"\bplowhorses?\b|\bpuzzles?\b|menu engineering|product (?:matrix|class)|هندسه المنيو|تصنيف المنتج"),
        None,
    ),
    "calendar": (
        "get_calendar_context",
        re.compile(r"\bramadan\b|\beid\b|\bholidays?\b|\bhijri\b|رمضان|العيد|عيد الفطر|عيد الاضحي|اجاز|هجري"),
        None,
    ),
}


def not_available(message: str, enabled: frozenset[str]) -> list[str]:
    """The topics asked about whose tool is not enabled (hidden for lack of a backend, or by BE_ASSISTANT_TOOLS)."""
    text = normalize(message)
    return [
        topic
        for topic, (tool, words, also) in _TOPICS.items()
        if tool not in enabled and words.search(text) and (also is None or also.search(text))
    ]
