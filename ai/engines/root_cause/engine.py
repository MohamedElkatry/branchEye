"""RootCause engine. Splits a change in a metric into price, volume, mix, cost, waste and labour effects. Feeds: Insights, alert details.

Status: planned (skipped by the orchestrator until implemented).

Plan:
  1. Sales change = price effect + volume effect + mix effect (contributions must sum to the total change).
  2. Cost % change: attribute to item price changes (from supplier_prices signals) vs mix vs waste.
  3. Never claim causation: label each driver observed / inferred.
  4. Test: March cost-of-sales rise is attributed mostly to milk.
"""

from __future__ import annotations

from engines.base import PlannedEngine


class RootCauseEngine(PlannedEngine):
    name = "root_cause"
    version = "0.0.1"
    depends_on = ("metrics",)
    optional_deps = ("anomaly", "supplier_prices")
    requires = ("sales",)
    result_kind = "root-causes"
