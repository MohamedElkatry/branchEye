"""Recommendations (C-071): ranked action cards built from this run's engine results, published to
POST /ai/results/recommendations. Deterministic rules, no LLM; every number on a card is copied from the result it
came from (`source`, `source_ref`), never computed again or made up. Drafts only (`label: suggested`).

    BE_RECOMMENDATIONS   "1": on. Default "0": skipped (the contract is proposed; .NET has no endpoint yet).

Sources (each optional; an absent one is listed in `sources_missing`, never treated as "nothing to do"):
  alerts            every open alert (not resolved, monitored this run): impact = its own impact_estimate (money)
  menu_engineering  per branch, `dog` items (review or drop) and `puzzle` items (promote): no money impact
  peak_hours        a staffing suggestion with staff to add (needs labour hours): impact = staff to add
  inventory         stockout_risk / reorder_now items: impact = the suggested quantity (off until .NET sends stock)
  labour            per branch, the forecast days' understaffed hours (off until .NET sends labour hours)
Ranking: cards with a money impact first, by its size (a loss is negative) x confidence; then the others by confidence,
and at the same confidence what runs out or is short today before a menu idea (KIND_ORDER). Units are never mixed in one
score. Duplicates (same kind, branch and source_ref) keep the first. At most MAX_ITEMS cards.
"""

from __future__ import annotations

import os
from typing import Any

from contracts.common import Period
from contracts.planned_results import Recommendation, RecommendationsResult
from contracts.results import EngineRun
from contracts.signals import _digest
from engines.base import Engine, EngineOutput, RunContext
from engines.rounding import r as _round

MAX_ITEMS = 50
SOURCES = ("alerts", "menu_engineering", "peak_hours", "inventory", "labour")
SEVERITY_CONFIDENCE = {"high": 0.9, "medium": 0.7, "low": 0.5}
RULE_CONFIDENCE = 0.6  # menu, staffing, stock and labour rules: a rule, not a measured effect
KIND_ORDER = ("alert", "stock", "staffing", "labour", "menu")
CLOSED_STATES = ("resolved",)


def enabled() -> bool:
    return os.environ.get("BE_RECOMMENDATIONS", "0").strip() == "1"


def _card(kind: str, branch: str | None, source: str, ref: str | None, impact: float | None, unit: str | None,
          confidence: float, key: str, params: dict[str, Any], assumptions: list[str] | None = None) -> Recommendation:  # fmt: skip
    rid = "rec_" + _digest({"kind": kind, "branch": branch, "source": source, "ref": ref})
    score = abs(impact or 0.0) * confidence if unit == "money" else 0.0
    return Recommendation(
        recommendation_id=rid, rank=1, kind=kind, branch_id=branch, source=source, source_ref=ref,
        impact=_round(impact), impact_unit=unit if impact is not None else None, confidence=confidence,
        score=_round(score) or 0.0, title_key=f"rec.{key}.title", text_key=f"rec.{key}", params=params,
        assumptions=assumptions or [],
    )  # fmt: skip


class RecommendationsEngine(Engine):
    name = "recommendations"
    version = "0.1.1"  # 0.1.1: the biggest loss first; stock and staffing before menu ideas
    depends_on = ()
    # run after them when they run; none is required. insight_builder only for the order (the plan keeps action cards
    # after insights), it is not a source
    optional_deps = (*SOURCES, "insight_builder")
    requires = ("sales",)
    result_kind = "recommendations"

    def run(self, ctx: RunContext) -> EngineOutput:
        if not enabled():
            return EngineOutput(status="skipped", warnings=["recommendations: off (BE_RECOMMENDATIONS is not 1)"])
        snap = ctx.snapshot
        docs: dict[str, dict[str, Any]] = {}
        for name in SOURCES:
            out = ctx.upstream(name)
            if out is not None and isinstance(out.result, dict):
                docs[name] = out.result
        cards: list[Recommendation] = []
        cards += self._alerts(docs.get("alerts"))
        cards += self._menu(docs.get("menu_engineering"))
        cards += self._staffing(docs.get("peak_hours"))
        cards += self._stock(docs.get("inventory"))
        cards += self._labour(docs.get("labour"))
        seen: set[tuple[str, str | None, str | None]] = set()
        unique = []
        for c in cards:
            k = (c.kind, c.branch_id, c.source_ref)
            if k not in seen:
                seen.add(k)
                unique.append(c)
        unique.sort(key=lambda c: (c.impact_unit != "money" or c.impact is None, -c.score, -c.confidence,
                                   KIND_ORDER.index(c.kind), c.recommendation_id))  # fmt: skip
        ranked = [c.model_copy(update={"rank": i}) for i, c in enumerate(unique[:MAX_ITEMS], start=1)]
        result = RecommendationsResult(
            run=EngineRun(run_id=ctx.run_id, tenant_id=snap.tenant_id, engine_name=self.name,
                          engine_version=self.version, input_snapshot_id=snap.snapshot_id,
                          period=Period(start=snap.window[0], end=snap.window[1])),
            items=ranked, sources_used=sorted(docs), sources_missing=[s for s in SOURCES if s not in docs],
            data_origin=snap.capabilities.data_origin or "unknown",
        )  # fmt: skip
        return EngineOutput(data={"recommendations": ranked}, result=result.model_dump(mode="json"))

    @staticmethod
    def _alerts(doc: dict[str, Any] | None) -> list[Recommendation]:
        out = []
        for a in (doc or {}).get("items", []):
            if a.get("state") in CLOSED_STATES or a.get("monitoring_status", "ok") != "ok":
                continue
            impact = a.get("impact_estimate")
            out.append(_card(
                "alert", str(a["branch_id"]), "alerts", str(a["alert_id"]), impact, "money" if impact is not None else None,
                SEVERITY_CONFIDENCE.get(str(a.get("severity")), 0.5), "alert",
                {**a.get("params", {}), "alert_id": a["alert_id"], "alert_type": a.get("type"),
                 "alert_title_key": a.get("title_key"), "severity": a.get("severity")},
                ["impact is the alert's own estimate"] if impact is not None else [],
            ))  # fmt: skip
        return out

    @staticmethod
    def _menu(doc: dict[str, Any] | None) -> list[Recommendation]:
        out = []
        for scope in (doc or {}).get("scopes", []):
            if scope.get("scope") != "branch":
                continue
            for item in scope.get("items", []):
                cls = item.get("menu_class")
                if cls not in ("dog", "puzzle"):
                    continue
                key = "menu.review" if cls == "dog" else "menu.promote"
                out.append(_card(
                    "menu", str(scope["branch_id"]), "menu_engineering", str(item["product_id"]), None, None,
                    RULE_CONFIDENCE, key,
                    {"product_id": item["product_id"], "name": item.get("name"), "menu_class": cls,
                     "margin_pct": item.get("margin_pct"), "popularity_share": item.get("popularity_share")},
                ))  # fmt: skip
        return out

    @staticmethod
    def _staffing(doc: dict[str, Any] | None) -> list[Recommendation]:
        out = []
        for scope in (doc or {}).get("scopes", []):
            st = scope.get("staffing") or {}
            if scope.get("scope") == "branch" and st.get("status") == "suggested" and (st.get("add_staff") or 0) > 0:
                out.append(_card(
                    "staffing", str(scope["branch_id"]), "peak_hours", f"peak:{st.get('peak_hour')}",
                    float(st["add_staff"]), "count", RULE_CONFIDENCE, "staffing.add",
                    {"hour": st.get("peak_hour"), "add": st["add_staff"], "needed": st.get("staff_needed")},
                ))  # fmt: skip
        return out

    @staticmethod
    def _stock(doc: dict[str, Any] | None) -> list[Recommendation]:
        out = []
        for it in (doc or {}).get("items", []):
            if it.get("status") in ("stockout_risk", "reorder_now") and (it.get("suggested_qty") or 0) > 0:
                conf = 0.8 if it["status"] == "stockout_risk" else RULE_CONFIDENCE
                out.append(_card(
                    "stock", str(it["branch_id"]), "inventory", str(it["item_id"]), float(it["suggested_qty"]), "count",
                    conf, f"stock.{it['status']}",
                    {"item": it["item_id"], "qty": it["suggested_qty"], "unit": it.get("unit"),
                     "days": it.get("days_of_cover")},
                    [text for flag, text in (("lead_time_assumed", "lead time assumed"),
                                             ("safety_stock_unknown", "no safety stock: no usage history yet"))
                     if (it.get("params") or {}).get(flag)],
                ))  # fmt: skip
        return out

    @staticmethod
    def _labour(doc: dict[str, Any] | None) -> list[Recommendation]:
        out = []
        for br in (doc or {}).get("branches", []):
            if br.get("status") != "available":
                continue
            short = sum(int(d.get("understaffed_hours") or 0) for d in br.get("days", []))  # None: unknown, no card
            if short > 0:
                out.append(_card(
                    "labour", str(br["branch_id"]), "labour", f"labour:{br['branch_id']}", float(short), "count",
                    RULE_CONFIDENCE, "labour.understaffed", {"hours": short, "days": len(br.get("days", []))},
                ))  # fmt: skip
        return out
