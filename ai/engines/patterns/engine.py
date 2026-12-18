"""Patterns engine. Weekday x hour profiles, busiest hour/day, sales mix. Feeds: Peak Hours, Sales.

Status: planned (skipped by the orchestrator until implemented).

Plan:
  1. Build hourly orders/sales per branch from sales-lines (business_date + time).
  2. Profiles: rolling median per (weekday, hour) over the last 8 weeks.
  3. Emit signals: type='peak_profile' per branch (details: busiest hour, busiest weekday, share of daily orders).
  4. Test: busiest hours match a manual pivot of the CSV.
"""

from __future__ import annotations

from engines.base import PlannedEngine


class PatternsEngine(PlannedEngine):
    name = "patterns"
    version = "0.0.1"
    depends_on = ("metrics",)
    optional_deps = ()
    requires = ("sales",)
    result_kind = "patterns"
