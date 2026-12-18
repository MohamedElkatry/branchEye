"""Insight Builder: the part of the connecting layer that merges related signals into one insight.

Example rule (the bakery story in the dataset):
  waste_spike (branch 8, bakery, June)  +  over_ordering (same branch, overlapping period)
  -> ONE risk insight: "waste doubled because orders exceeded forecast demand; cut the order by N".
N comes from the inventory engine's signal, never from an LLM.

Add rules as small functions. Each rule reads the Signal Store and returns Insights.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import timedelta

from contracts.common import Scope
from contracts.signals import Insight, Signal
from engines.base import Engine, EngineOutput, RunContext

Rule = Callable[[list[Signal]], list[Insight]]


def _overlap(a: Signal, b: Signal) -> bool:
    return a.period.start <= b.period.end and b.period.start <= a.period.end


def rule_waste_from_over_ordering(signals: list[Signal]) -> list[Insight]:
    spikes = [s for s in signals if s.type == "waste_spike"]
    over = [s for s in signals if s.type == "over_ordering"]
    out: list[Insight] = []
    for w in spikes:
        for o in over:
            if w.scope.branch_id == o.scope.branch_id and _overlap(w, o):
                out.append(
                    Insight(
                        kind="risk",
                        title_key="insight.waste_from_over_ordering",
                        params={
                            "branch_id": w.scope.branch_id,
                            "category": w.scope.category,
                            "waste_observed": w.observed,
                            "waste_expected": w.expected,
                            "suggested_cut": o.details.get("suggested_cut"),
                        },
                        scope=Scope(branch_id=w.scope.branch_id, category=w.scope.category, item_id=o.scope.item_id),
                        period=w.period,
                        expected_impact=(w.observed or 0) - (w.expected or 0),
                        signal_ids=[w.signal_id, o.signal_id],
                        confidence=min(w.confidence, o.confidence),
                    )
                )
    return out


PRICE_LOOKBACK_DAYS = 90  # a price change older than this is not a plausible cause of a new cost rise


def rule_cost_rise_from_price_change(signals: list[Signal]) -> list[Insight]:
    """cost_of_sales_spike + item_price_change -> "cost went up because these items got more expensive".

    A price change is only linked when ALL of these hold:
      - it is an increase,
      - it applies to the same branch (or to every branch: supplier-wide price lists have no branch),
      - it took effect before the end of the rise and at most PRICE_LOOKBACK_DAYS before its start,
      - the item is one of the rise's driver items (root_cause puts them in details["driver_items"]).
    Without driver items the link is a guess, so it is kept only at half confidence. An EMPTY driver list means
    root cause looked and found no price driver, so no price is linked at all.
    """
    rises = [s for s in signals if s.type == "cost_of_sales_spike"]
    prices = [s for s in signals if s.type == "item_price_change" and (s.observed or 0) > (s.expected or 0)]
    out: list[Insight] = []
    for r in rises:
        listed = r.details.get("driver_items")
        if listed == []:  # root cause checked and no item price drove the rise (e.g. waste did): blame no price
            continue
        drivers = set(listed or [])
        earliest = r.period.start - timedelta(days=PRICE_LOOKBACK_DAYS)
        related = [
            p
            for p in prices
            if p.scope.branch_id in (None, r.scope.branch_id)
            and earliest <= p.period.start <= r.period.end
            and (not drivers or p.scope.item_id in drivers)
        ]
        if not related:
            continue
        related.sort(key=lambda p: p.scope.item_id or "")
        out.append(
            Insight(
                kind="observation",
                title_key="insight.cost_rise_from_item_prices",
                params={
                    "branch_id": r.scope.branch_id,
                    "items": [p.scope.item_id for p in related],
                    "cost_observed": r.observed,
                    "cost_expected": r.expected,
                },
                scope=Scope(branch_id=r.scope.branch_id),
                period=r.period,
                expected_impact=(r.observed or 0) - (r.expected or 0) if r.observed is not None else None,
                signal_ids=[r.signal_id, *[p.signal_id for p in related]],
                confidence=r.confidence if drivers else r.confidence * 0.5,
            )
        )
    return out


RULES: list[Rule] = [rule_waste_from_over_ordering, rule_cost_rise_from_price_change]


def build_insights(signals: list[Signal], rules: list[Rule] = RULES) -> list[Insight]:
    insights: list[Insight] = []
    for rule in rules:
        insights.extend(rule(signals))
    return insights


class InsightBuilder(Engine):
    name = "insight_builder"
    version = "0.1.0"
    optional_deps = ("anomaly", "root_cause", "inventory", "supplier_prices", "labour", "product_performance")
    requires = ("sales",)
    result_kind = "insights"

    def run(self, ctx: RunContext) -> EngineOutput:
        if ctx.signal_store is None:
            return EngineOutput(status="skipped", warnings=["no signal store"])
        # only findings about the period this run analysed; older signals are history, not current insights
        signals = ctx.signal_store.query(ctx.snapshot.tenant_id, overlaps=ctx.snapshot.window)
        insights = build_insights(signals)
        return EngineOutput(
            data={"insights": insights},
            result={"run_id": ctx.run_id, "items": [i.model_dump(mode="json") for i in insights]},
        )
