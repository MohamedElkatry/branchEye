"""AI strategic assessment (C-051): per branch and for the tenant, where to look, what could be gained and what is
coming, built ONLY from the result documents this run published. Published to POST /ai/results/strategic-assessments.

    BE_STRATEGIC_ASSESSMENT   "1" (default): on. "0": skipped.

Three sections of lines (same SummaryLine as C-045: i18n key + params copied from the source, `source_kind`):
  attention      critical alerts and the top one, open POS vs ERP differences
  opportunities  supplier price saving and cheaper options (tenant), price suggestions with their expected impact, menu
                 puzzles and dogs
  outlook        the next 7 days' forecast and its error, the next calendar occasion and the busiest hour with the
                 staffing suggestion
A result that was not delivered (`ctx.unpublished`) or did not run is left out, never filled in, and listed in
`sources_missing`. The headline is `attention_needed` when a critical alert or an open POS vs ERP difference exists,
`limited_information` when only the alerts result was available, `partial` when a KEY input is missing for the scope
(the alerts were not fully checked, or the forecast screen, menu engineering or POS vs ERP has nothing for it: C-052),
and `steady` only when every key input is present and no alert type went unchecked. There is no score: absence of a
result is never evidence of no problem. The engine computes no number of its own (a sum of published figures at most).
"""

from __future__ import annotations

import os
from typing import Any

from connect.coverage import (
    FULL,
    branch_alert_status,
    missing_sources,
    not_checked_count,
    source_ref,
    tenant_alert_status,
)
from contracts.common import Period
from contracts.results import (
    AssessmentScope,
    AssessmentSection,
    EngineRun,
    StrategicAssessmentResult,
    SummaryLine,
)
from engines.base import Engine, EngineOutput, RunContext
from engines.weekly_summary.engine import WeeklySummaryEngine

ENABLED = os.environ.get("BE_STRATEGIC_ASSESSMENT", "1").strip() != "0"
SOURCES = {"alerts": "alerts", "forecast_screen": "forecast-screen", "menu_engineering": "menu-engineering",
           "peak_hours": "peak-hours", "supplier_prices": "supplier-prices", "reconciliation": "reconciliation",
           "price_elasticity": "price-elasticity", "occasion_plans": "occasion-plans"}  # fmt: skip


KEY_INPUTS = {"forecast_screen": "forecast-screen", "menu_engineering": "menu-engineering",
              "reconciliation": "reconciliation"}  # fmt: skip  # beside the alerts: without them there is no `steady`


def _scope_of(doc: dict[str, Any] | None, branch: str | None) -> dict[str, Any] | None:
    for s in (doc or {}).get("scopes", []):
        if (s.get("branch_id") == branch) if branch else (s.get("scope") == "network"):
            return s
    return None


class StrategicAssessmentEngine(Engine):
    name = "strategic_assessment"
    version = "0.1.0"
    depends_on = ("alerts",)
    optional_deps = tuple(k for k in SOURCES if k != "alerts")
    requires = ("sales",)
    result_kind = "strategic-assessments"

    def run(self, ctx: RunContext) -> EngineOutput:
        if not ENABLED:
            return EngineOutput(status="skipped", warnings=["strategic_assessment: off (BE_STRATEGIC_ASSESSMENT=0)"])
        docs: dict[str, dict[str, Any]] = {}
        for engine, kind in SOURCES.items():
            out = ctx.upstream(engine)
            if out is not None and out.result is not None and engine not in ctx.unpublished:
                docs[kind] = out.result
        if "alerts" not in docs:
            return EngineOutput(
                status="skipped", warnings=["strategic_assessment: the alerts result was not published"]
            )
        snap = ctx.snapshot
        alerts = docs["alerts"]["items"]
        covered = {str(c["branch_id"]) for c in docs["alerts"].get("branch_coverage") or []}
        branches = sorted({str(a["branch_id"]) for a in alerts} | covered | self._branches(docs))
        scopes = [self._scope(b, alerts, docs, branches) for b in branches] + [
            self._scope(None, alerts, docs, branches)
        ]
        missing = missing_sources(ctx, SOURCES)
        complete = not missing and all(s.headline != "partial" and s.alerts_status in FULL for s in scopes)
        result = StrategicAssessmentResult(
            run=EngineRun(run_id=ctx.run_id, tenant_id=snap.tenant_id, engine_name=self.name,
                          engine_version=self.version, input_snapshot_id=snap.snapshot_id,
                          period=Period(start=snap.window[0], end=snap.window[1])),
            period=Period(start=snap.window[0], end=snap.window[1]),
            sources=[source_ref(k, d) for k, d in docs.items()],
            sources_missing=missing, completeness="complete" if complete else "partial",
            scopes=scopes, data_origin=snap.capabilities.data_origin or "unknown",
        )  # fmt: skip
        return EngineOutput(data={"assessment": scopes}, result=result.model_dump(mode="json"))

    @staticmethod
    def _branches(docs: dict[str, dict[str, Any]]) -> set[str]:
        found: set[str] = set()
        for kind in ("forecast-screen", "menu-engineering", "peak-hours", "reconciliation", "price-elasticity"):
            found |= {str(s["branch_id"]) for s in docs.get(kind, {}).get("scopes", []) if s.get("branch_id")}
        found |= {str(i["branch_id"]) for i in docs.get("price-elasticity", {}).get("items", [])}
        found |= {str(i["branch_id"]) for i in docs.get("occasion-plans", {}).get("items", [])}
        return found

    def _scope(
        self, branch: str | None, alerts: list[dict[str, Any]], docs: dict[str, dict[str, Any]],
        branches: list[str] | None = None,
    ) -> AssessmentScope:  # fmt: skip
        mine = alerts if branch is None else [a for a in alerts if str(a["branch_id"]) == branch]
        weekly = WeeklySummaryEngine
        currency = str(docs["alerts"].get("currency", ""))
        status = (tenant_alert_status(docs["alerts"], branches or []) if branch is None
                  else branch_alert_status(docs["alerts"], branch))  # fmt: skip
        attention = weekly()._alert_lines(
            mine, {}, currency, status, not_checked_count(docs["alerts"], branch)
        )  # alerts and the top one; root causes belong to the Details
        attention = [x for x in attention if x.kind != "no_alerts"] or attention
        rec = _scope_of(docs.get("reconciliation"), branch)
        recon_open = bool(rec and rec["open_discrepancies"])
        if rec and rec["open_discrepancies"]:
            attention.append(SummaryLine(kind="reconciliation", text_key="assessment.reconciliation",
                                         params={"open": rec["open_discrepancies"], "variance": rec["variance"],
                                                 "currency": currency, "oldest_days": rec["oldest_open_days"]},
                                         source_kind="reconciliation"))  # fmt: skip
        opportunities = self._opportunities(branch, docs, currency)
        outlook = weekly._forecast_lines(_scope_of(docs.get("forecast-screen"), branch))
        outlook += self._occasion(branch, docs)
        outlook += self._peak(_scope_of(docs.get("peak-hours"), branch))
        critical = any(a["severity"] == "high" for a in mine)
        gaps = [] if status in FULL else ["alerts"]
        gaps += [kind for kind in KEY_INPUTS.values() if self._no_input(docs.get(kind), branch)]
        if critical or recon_open:
            headline = "attention_needed"
        elif len(docs) == 1:
            headline = "limited_information"
        else:
            headline = "partial" if gaps else "steady"
        if headline == "partial":
            attention.append(SummaryLine(kind="inputs_missing", text_key="assessment.inputs_missing",
                                         params={"count": len(gaps)}, source_kind="alerts"))  # fmt: skip
        return AssessmentScope(
            scope="branch" if branch else "network", branch_id=branch, headline=headline,
            alerts_status=status, inputs_missing=gaps,
            sections=[AssessmentSection(kind="attention", lines=attention),
                      AssessmentSection(kind="opportunities", lines=opportunities),
                      AssessmentSection(kind="outlook", lines=outlook)])  # fmt: skip

    @staticmethod
    def _no_input(doc: dict[str, Any] | None, branch: str | None) -> bool:
        """The key input has nothing for the scope: no document, no scope row, or a row of a branch the forecast did
        not serve (C-056: excluded / not_forecast)."""
        scope = _scope_of(doc, branch)
        return scope is None or scope.get("status", "available") in ("excluded", "not_forecast")

    def _opportunities(self, branch: str | None, docs: dict[str, dict[str, Any]], currency: str) -> list[SummaryLine]:
        lines: list[SummaryLine] = []
        sup = docs.get("supplier-prices")
        if branch is None and sup and sup["summary"]["items_with_cheaper_option"]:
            s = sup["summary"]
            known = s["estimated_saving"] is not None
            params = {"items": s["items_with_cheaper_option"]}
            if known:
                params |= {"saving": s["estimated_saving"], "currency": currency, "days": sup["window_days"]}
            lines.append(SummaryLine(kind="supplier_saving",
                                     text_key="assessment.supplier_saving" + ("_amount" if known else ""),
                                     params=params, source_kind="supplier-prices"))  # fmt: skip
        el = docs.get("price-elasticity")
        if el and (el.get("expected_impact") or {}).get("status") == "on":  # off or unlabelled: never shown (C-053)
            mine = [
                i["suggestion"] for i in el["items"] if i["suggestion"] and (branch is None or i["branch_id"] == branch)
            ]
            if mine:
                # money is added only when every suggestion has the same basis (margin); else the count alone
                priced = all(s["impact_basis"] == "margin" for s in mine)
                counted: dict[str, Any] = {"count": len(mine)}
                if priced:
                    counted |= {
                        "impact": round(sum(s["expected_impact"] for s in mine), 2),
                        "currency": currency,
                        "days": mine[0]["impact_days"],
                    }
                lines.append(SummaryLine(kind="price_suggestions",
                                         text_key="assessment.price_suggestions" + ("" if priced else "_count"),
                                         params=counted, source_kind="price-elasticity"))  # fmt: skip
        menu = _scope_of(docs.get("menu-engineering"), branch)
        if menu and menu["active_items"]:
            by = menu.get("by_class", {})
            if by.get("puzzle") or by.get("dog"):
                lines.append(SummaryLine(kind="menu", text_key="assessment.menu",
                                         params={"puzzles": by.get("puzzle", 0), "dogs": by.get("dog", 0)},
                                         source_kind="menu-engineering"))  # fmt: skip
        return lines

    @staticmethod
    def _occasion(branch: str | None, docs: dict[str, dict[str, Any]]) -> list[SummaryLine]:
        items = [
            i for i in docs.get("occasion-plans", {}).get("items", []) if branch is None or i["branch_id"] == branch
        ]
        if not items:
            return []
        nxt = min(items, key=lambda i: (i["start"], i["branch_id"], i["occasion"]))
        change = (nxt["forecast"] or {}).get("sales_change_pct")
        change = change if change is not None else (nxt["last_time"] or {}).get("sales_change_pct")
        params: dict[str, Any] = {"occasion": nxt["occasion"], "occasion_status": nxt["status"], "start": nxt["start"]}
        if change is not None:
            params |= {"pct": abs(change), "direction": "above" if change >= 0 else "below"}
        return [SummaryLine(kind="occasion", text_key="assessment.occasion" if change is not None else "assessment.occasion_alone",
                            params=params, source_kind="occasion-plans")]  # fmt: skip

    @staticmethod
    def _peak(scope: dict[str, Any] | None) -> list[SummaryLine]:
        if not scope or scope.get("status") != "available":
            return []
        lines = [
            SummaryLine(
                kind="peak_hour",
                text_key="assessment.peak_hour",
                params={"hour": scope["busiest_hour"], "share": scope["busiest_hour_share_pct"]},
                source_kind="peak-hours",
            )
        ]
        s = scope.get("staffing") or {}
        if s.get("status") == "suggested" and s.get("add_staff"):
            lines.append(
                SummaryLine(kind="staffing", text_key="peak.staffing.add", params=s["params"], source_kind="peak-hours")
            )
        return lines
