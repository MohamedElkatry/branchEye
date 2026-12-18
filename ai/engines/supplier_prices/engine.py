"""SupplierPrices engine. Detects purchase-price changes per item and their effect on product costs. Feeds: Suppliers & Prices, root cause, product performance.

Status: planned (skipped by the orchestrator until implemented).

Plan:
  1. Diff item-prices by effective_from; emit type='item_price_change' (observed=new, expected=old).
  2. If BOM module: roll the change up to each product's unit cost.
  3. Test: finds milk +8% (2023-03-01), Jamaica beans +10% (2023-02-15), cups +4% (2023-04-01), bakery +6% (2023-05-01), Ethiopia -5% (2023-06-01).
"""

from __future__ import annotations

from engines.base import PlannedEngine


class SupplierPricesEngine(PlannedEngine):
    name = "supplier_prices"
    version = "0.0.1"
    depends_on = ()
    optional_deps = ()
    requires = ("suppliers",)
    result_kind = "supplier-prices"
