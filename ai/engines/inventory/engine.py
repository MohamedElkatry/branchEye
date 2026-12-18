"""Inventory engine. Stock position, days of cover, reorder point and suggested quantity per item. Feeds: Inventory, Purchase Requests.

Status: planned (skipped by the orchestrator until implemented).

Plan:
  1. Item demand: from recipe_bom output if the BOM module is on, else product forecast for items sold as-is.
  2. reorder_point = demand during lead time + safety stock (safety stock from forecast error).
  3. suggested_qty = max(0, target - (on_hand + on_order)); respect shelf life.
  4. Emit type='stockout_risk' and type='over_ordering'. Test: most of the 199 'Urgent' POs are predicted.
"""

from __future__ import annotations

from engines.base import PlannedEngine


class InventoryEngine(PlannedEngine):
    name = "inventory"
    version = "0.0.1"
    depends_on = ("forecast",)
    optional_deps = ("recipe_bom",)
    requires = ("inventory",)
    result_kind = "inventory"
