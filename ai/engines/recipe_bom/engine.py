"""RecipeBom engine. F&B / makers module: turns product demand into item (ingredient) demand; recipe + prep waste risk.

Status: planned (skipped by the orchestrator until implemented).

Dependencies: forecast (hard: item demand comes from forecast product demand) and supplier_prices
(optional: when it ran, its price signals are used for cost; otherwise the item-prices table directly).
Product cost on any day = recipe qty x item price in force that day: already built in data/marts.py
(Marts.product_cost_wide), so this engine reads it instead of recomputing.

Plan:
  1. Explode forecast product demand through BOM lines -> item demand per branch and day.
  2. Waste risk: compare planned supply (purchases) with forecast demand for short shelf-life items.
  3. Output data['item_demand'] for the inventory engine.
"""

from __future__ import annotations

from engines.base import PlannedEngine


class RecipeBomEngine(PlannedEngine):
    name = "recipe_bom"
    version = "0.0.1"
    depends_on = ("forecast",)
    optional_deps = ("supplier_prices",)
    requires = ("bom",)
    result_kind = None
