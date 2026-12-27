"""Insight Builder: the part of the connecting layer that merges related signals into one insight.

Example rule (the bakery story in the dataset):
  waste_spike (branch 8, bakery, June)  +  over_ordering (same branch, overlapping period)
  -> ONE risk insight: "waste doubled because orders exceeded forecast demand; cut the order by N".
N comes from the inventory engine's signal, never from an LLM.

Add rules as small functions. Each rule reads the Signal Store and returns Insights.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from datetime import timedelta

import pandas as pd

from contracts.common import Period, Scope
from contracts.results import EngineRun
from contracts.signals import Insight, InsightsResult, Signal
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
                        tenant_id=w.tenant_id,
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
                tenant_id=r.tenant_id,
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


# ---------------------------------------------------------------- M3: unusual days, products, menu, budget
# Every key these rules emit, with the params it carries (tests check both languages exist in connect/i18n.py).
EMITTED_KEYS: dict[str, tuple[str, ...]] = {}
_DAY_PARAMS = ("branch_id", "start", "end", "days", "observed", "expected", "pct_vs_expected", "basis")
_PRODUCT_PARAMS = ("branch_id", "product_id", "units_now", "units_before", "pct_change", "window_days", "menu_class")
_CLASS_PARAMS = ("branch_id", "product_id", "from_class", "to_class", "window_days")
_BUDGET_PARAMS = ("branch_id", "month", "actual", "budget", "pct_vs_budget")
MENU_CLASSES = ("star", "plowhorse", "puzzle", "dog")
for _d in ("drop", "spike"):
    EMITTED_KEYS[f"insight.unusual_day.{_d}"] = EMITTED_KEYS[f"recommendation.unusual_day.{_d}"] = _DAY_PARAMS
EMITTED_KEYS["insight.product_declining"] = _PRODUCT_PARAMS
for _c in (*MENU_CLASSES, "unknown"):
    EMITTED_KEYS[f"recommendation.product_declining.{_c}"] = _PRODUCT_PARAMS
EMITTED_KEYS["insight.menu_class_change"] = _CLASS_PARAMS
for _c in MENU_CLASSES:
    EMITTED_KEYS[f"recommendation.menu_class.{_c}"] = _CLASS_PARAMS
EMITTED_KEYS["insight.branch_under_budget"] = EMITTED_KEYS["recommendation.branch_under_budget"] = _BUDGET_PARAMS


def _from_signal(s: Signal, kind: str, title_key: str, rec_key: str, params: dict, scope: Scope,
                 expected_impact: float | None = None) -> Insight:  # fmt: skip
    """One insight from one signal: its period, id and confidence; the recommendation key travels in params."""
    return Insight(
        tenant_id=s.tenant_id,
        kind=kind,  # type: ignore[arg-type]
        title_key=title_key,
        params={**params, "recommendation_key": rec_key},
        scope=scope,
        period=s.period,
        expected_impact=expected_impact,
        signal_ids=[s.signal_id],
        confidence=s.confidence,
    )


def rule_unusual_day(signals: list[Signal]) -> list[Insight]:
    """unusual_day (anomaly engine) -> a risk for a drop, an observation for a spike. Numbers from the signal."""
    out: list[Insight] = []
    for s in (s for s in signals if s.type == "unusual_day"):
        direction = s.details.get("direction", "drop")
        params = {
            "branch_id": s.scope.branch_id,
            "start": s.period.start.isoformat(),
            "end": s.period.end.isoformat(),
            "days": s.details.get("days"),
            "observed": s.observed,
            "expected": s.expected,
            "pct_vs_expected": s.details.get("pct_vs_expected"),
            "basis": s.details.get("basis"),
        }
        impact = round(s.observed - s.expected, 2) if s.observed is not None and s.expected is not None else None
        out.append(_from_signal(s, "risk" if direction == "drop" else "observation",
                                f"insight.unusual_day.{direction}", f"recommendation.unusual_day.{direction}",
                                params, Scope(branch_id=s.scope.branch_id), impact))  # fmt: skip
    return out


def rule_product_declining(signals: list[Signal]) -> list[Insight]:
    """product_decline (product performance) -> a risk, with the recommendation of the product's menu class."""
    out: list[Insight] = []
    for s in (s for s in signals if s.type == "product_decline"):
        cls = s.details.get("menu_class")
        params = {
            "branch_id": s.scope.branch_id,
            "product_id": s.scope.product_id,
            "units_now": s.observed,
            "units_before": s.expected,
            "pct_change": s.details.get("pct_change"),
            "window_days": s.details.get("window_days"),
            "menu_class": cls,
        }
        out.append(_from_signal(s, "risk", "insight.product_declining",
                                f"recommendation.product_declining.{cls or 'unknown'}", params,
                                Scope(branch_id=s.scope.branch_id, product_id=s.scope.product_id)))  # fmt: skip
    return out


def rule_menu_class_change(signals: list[Signal]) -> list[Insight]:
    """product_class_change -> an observation, with the recommendation of the new class."""
    out: list[Insight] = []
    for s in (s for s in signals if s.type == "product_class_change"):
        to = s.details.get("to")
        params = {
            "branch_id": s.scope.branch_id,
            "product_id": s.scope.product_id,
            "from_class": s.details.get("from"),
            "to_class": to,
            "window_days": s.details.get("window_days"),
        }
        out.append(_from_signal(s, "observation", "insight.menu_class_change", f"recommendation.menu_class.{to}",
                                params, Scope(branch_id=s.scope.branch_id, product_id=s.scope.product_id)))  # fmt: skip
    return out


RULES: list[Rule] = [
    rule_waste_from_over_ordering,
    rule_cost_rise_from_price_change,
    rule_unusual_day,
    rule_product_declining,
    rule_menu_class_change,
]

# Under budget (M3 step 5): budgets are not in the data contract yet (M5, 12 Jan 2027; proposed contract item C-013
# in CONTRACTS_CHANGELOG.md). Off until .NET serves the dataset: BE_INSIGHTS_BUDGET=1.
BUDGET_ENABLED = os.environ.get("BE_INSIGHTS_BUDGET", "0").strip() == "1"
UNDER_BUDGET_PCT = 5.0  # a final month at least this far under its net sales budget


def budget_insights(ctx: RunContext) -> list[Insight]:
    """Each branch's latest whole, final month, when its net sales are UNDER_BUDGET_PCT% or more under budget (the
    `budgets` table: month, branch_id, net_sales_budget). Nothing without the switch or the table."""
    budgets = ctx.snapshot.tables.get("budgets")
    if not BUDGET_ENABLED or budgets is None or budgets.empty:
        return []
    month = ctx.marts.branch_month
    b = budgets.assign(branch_id=budgets["branch_id"].astype(str), month=budgets["month"].astype(str))
    # the latest whole, final month per branch: a current finding, not every closed month of the history, and never
    # a branch's partial first month against a full month's budget
    whole = month[month["is_complete_month"]].assign(branch_id=lambda d: d["branch_id"].astype(str))
    joined = whole[whole["month"] == whole.groupby("branch_id")["month"].transform("max")]
    joined = joined.merge(b[["branch_id", "month", "net_sales_budget"]], on=["branch_id", "month"])
    out: list[Insight] = []
    for r in joined.itertuples(index=False):
        budget, actual = float(r.net_sales_budget), float(r.net_sales)
        if budget <= 0:
            continue
        pct = (actual - budget) / budget * 100
        if pct > -UNDER_BUDGET_PCT:
            continue
        start = pd.Period(str(r.month), freq="M")
        out.append(
            Insight(
                tenant_id=ctx.snapshot.tenant_id,
                kind="risk",
                title_key="insight.branch_under_budget",
                params={
                    "branch_id": str(r.branch_id),
                    "month": str(r.month),
                    "actual": round(actual, 2),
                    "budget": round(budget, 2),
                    "pct_vs_budget": round(pct, 1),
                    "recommendation_key": "recommendation.branch_under_budget",
                },
                scope=Scope(branch_id=str(r.branch_id)),
                period=Period(start=start.start_time.date(), end=start.end_time.date()),
                expected_impact=round(actual - budget, 2),
                signal_ids=[],
            )
        )
    return out


def build_insights(signals: list[Signal], rules: list[Rule] = RULES) -> list[Insight]:
    insights: list[Insight] = []
    for rule in rules:
        insights.extend(rule(signals))
    return insights


class InsightBuilder(Engine):
    name = "insight_builder"
    version = "0.2.0"  # 0.2.0: the run envelope and tenant-scoped insight ids (C-023)
    optional_deps = ("anomaly", "root_cause", "inventory", "supplier_prices", "labour", "product_performance")
    requires = ("sales",)
    result_kind = "insights"

    def run(self, ctx: RunContext) -> EngineOutput:
        if ctx.signal_store is None:
            return EngineOutput(status="skipped", warnings=["no signal store"])
        # only findings about the period this run analysed; older signals are history, not current insights
        signals = [
            s
            for s in ctx.signal_store.query(ctx.snapshot.tenant_id, overlaps=ctx.snapshot.window)
            # only what THIS run's engines found on THIS snapshot (C-055): a signal left in the store by an earlier run
            # (its engine failed or did not run now, or it read other data) is history, never a current insight
            if s.input_snapshot_id == ctx.snapshot.snapshot_id and ctx.upstream(s.engine) is not None
        ]
        insights = build_insights(signals) + budget_insights(ctx)
        run = EngineRun(
            run_id=ctx.run_id,
            tenant_id=ctx.snapshot.tenant_id,
            engine_name=self.name,
            engine_version=self.version,
            input_snapshot_id=ctx.snapshot.snapshot_id,
            period=Period(start=ctx.snapshot.window[0], end=ctx.snapshot.window[1]),
            contract_version="insights.v1",  # C-055: the envelope names the contract it follows
        )
        result = InsightsResult(run=run, items=insights)  # refuses another tenant's insight (C-023)
        return EngineOutput(data={"insights": insights}, result=result.model_dump(mode="json"))
