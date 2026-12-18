"""Labour engine. Orders per labour hour, staff needed per hour, over/under-staffing. Feeds: Peak Hours staffing column.

Status: planned (skipped by the orchestrator until implemented).

Plan:
  1. Productivity target = p75 of orders per labour hour per branch (configurable).
  2. Needed staff per hour = ceil(forecast orders / target); compare with scheduled staff.
  3. Later (needs employees, roles, wages): OR-Tools CP-SAT shift scheduling.
"""

from __future__ import annotations

from engines.base import PlannedEngine


class LabourEngine(PlannedEngine):
    name = "labour"
    version = "0.0.1"
    depends_on = ("forecast",)
    optional_deps = ()
    requires = ("labour_hours",)
    result_kind = "labour"
