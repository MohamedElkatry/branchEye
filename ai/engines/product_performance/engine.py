"""ProductPerformance engine. Stars / Puzzles / Plowhorses / Dogs from margin x popularity (menu engineering for F&B). Feeds: Menu / Products.

Status: planned (skipped by the orchestrator until implemented).

Plan:
  1. Per product and month: qty, sales mix %, unit contribution margin = price - unit cost.
  2. Popularity threshold: 70% of the average mix share (Kasavana-Smith). Margin threshold: weighted average margin.
  3. Emit type='product_class_change' when a product moves class (e.g. after an ingredient price rise).
"""

from __future__ import annotations

from engines.base import PlannedEngine


class ProductPerformanceEngine(PlannedEngine):
    name = "product_performance"
    version = "0.0.1"
    depends_on = ("metrics",)
    optional_deps = ("supplier_prices",)
    requires = ("sales",)
    result_kind = "products"
