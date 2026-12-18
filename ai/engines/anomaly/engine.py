"""Anomaly engine. Unusual sales, profit, cost %, waste, labour. Feeds: Alerts.

Status: planned (skipped by the orchestrator until implemented).

Plan:
  1. Residual = actual - forecast (or vs same-weekday median if forecast is missing).
  2. Robust z-score with median/MAD; plus business thresholds from tenant config (e.g. waste_pct > target).
  3. Minimum sample size, no alerts on missing days, de-duplicate repeated alerts for the same event.
  4. Test: flags Hell's Kitchen (branch 8) bakery waste in June 2023; low false alarms elsewhere.
"""

from __future__ import annotations

from engines.base import PlannedEngine


class AnomalyEngine(PlannedEngine):
    name = "anomaly"
    version = "0.0.1"
    depends_on = ("metrics",)
    optional_deps = ("forecast",)
    requires = ("sales",)
    result_kind = "alerts"
