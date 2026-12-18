"""Recommendations engine. Turns insights into ranked action cards with impact, evidence and assumptions. Feeds: Insights, Ask AI.

Status: planned (skipped by the orchestrator until implemented).

Plan:
  1. Rule templates per insight kind (e.g. over_ordering -> 'reduce daily order of X by N').
  2. N and the impact always come from engine numbers, never from the LLM.
  3. Rank by expected impact x confidence; drop duplicates and conflicting actions.
"""

from __future__ import annotations

from engines.base import PlannedEngine


class RecommendationsEngine(PlannedEngine):
    name = "recommendations"
    version = "0.0.1"
    depends_on = ("insight_builder",)
    optional_deps = ()
    requires = ("sales",)
    result_kind = "insights"
