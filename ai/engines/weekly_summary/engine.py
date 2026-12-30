"""Weekly summary (C-045): a few lines per branch and for the tenant, published to POST /ai/results/weekly-summaries.

    BE_WEEKLY_SUMMARY   "1" (default): on. "0": skipped.

Built ONLY from result documents this run published: alerts (C-040), root causes (C-042), action plans (C-043),
forecast screen (C-041) and menu engineering (C-044), read as the dicts that went to .NET. A result whose delivery
failed (`ctx.unpublished`) is treated as absent, so the summary never says more than .NET has.
Absence is not good news (C-052): "no alerts" is printed only when the alerts document says every applicable alert
type was evaluated for the branch; otherwise the line says the alerts were checked in part or not at all, and
`sources_missing` lists the documents that were not available (`completeness` is then `partial`). The engine computes no
number of its own: every param is copied from those documents. A line whose source is absent is left out (never a
zero or a guess); `sources` lists what was used. Texts are i18n keys (`summary.*`), English and Arabic.
"""

from __future__ import annotations

import os
from datetime import timedelta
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
    EngineRun,
    SummaryLine,
    SummaryScope,
    WeeklySummaryResult,
)
from engines.base import Engine, EngineOutput, RunContext

ENABLED = os.environ.get("BE_WEEKLY_SUMMARY", "1").strip() != "0"
WEEK_DAYS = 7
SEVERITY_ORDER = {"high": 0, "medium": 1}
MAX_ATTENTION = 5  # branches named in the tenant's attention line
# engine name -> the result kind it publishes; the documents this summary reads
SOURCES = {"alerts": "alerts", "root_cause": "root-causes", "action_plans": "action-plans",
           "forecast_screen": "forecast-screen", "menu_engineering": "menu-engineering"}  # fmt: skip


class WeeklySummaryEngine(Engine):
    name = "weekly_summary"
    version = "0.1.1"  # 0.1.1: a loss counts by its size; every branch with a critical alert is counted
    depends_on = ("alerts",)
    optional_deps = ("root_cause", "action_plans", "forecast_screen", "menu_engineering")
    requires = ("sales",)
    result_kind = "weekly-summaries"

    def run(self, ctx: RunContext) -> EngineOutput:
        if not ENABLED:
            return EngineOutput(status="skipped", warnings=["weekly_summary: off (BE_WEEKLY_SUMMARY=0)"])
        docs: dict[str, dict[str, Any]] = {}
        for engine, kind in SOURCES.items():
            out = ctx.upstream(engine)
            if out is not None and out.result is not None and engine not in ctx.unpublished:
                docs[kind] = out.result
        if "alerts" not in docs:
            return EngineOutput(status="skipped", warnings=["weekly_summary: the alerts result was not published"])
        snap = ctx.snapshot
        alerts = docs["alerts"]["items"]
        covered = {str(c["branch_id"]) for c in docs["alerts"].get("branch_coverage") or []}
        branches = sorted({str(a["branch_id"]) for a in alerts} | covered | self._branches(docs))
        scopes = [self._scope(b, alerts, docs) for b in branches]
        scopes.append(self._tenant(branches, alerts, docs))
        end = snap.window[1]
        missing = missing_sources(ctx, SOURCES)
        complete = not missing and all(s.alerts_status in FULL for s in scopes)
        result = WeeklySummaryResult(
            run=EngineRun(run_id=ctx.run_id, tenant_id=snap.tenant_id, engine_name=self.name,
                          engine_version=self.version, input_snapshot_id=snap.snapshot_id,
                          period=Period(start=snap.window[0], end=end)),
            period=Period(start=end - timedelta(days=WEEK_DAYS - 1), end=end),
            sources=[source_ref(k, d) for k, d in docs.items()],
            sources_missing=missing, completeness="complete" if complete else "partial",
            scopes=scopes,
            data_origin=snap.capabilities.data_origin or "unknown",
        )  # fmt: skip
        return EngineOutput(data={"weekly": scopes}, result=result.model_dump(mode="json"))

    @staticmethod
    def _branches(docs: dict[str, dict[str, Any]]) -> set[str]:
        screen = docs.get("forecast-screen", {}).get("scopes", [])
        menu = docs.get("menu-engineering", {}).get("scopes", [])
        return {str(s["branch_id"]) for s in [*screen, *menu] if s.get("branch_id")}

    @staticmethod
    def _top(alerts: list[dict[str, Any]]) -> dict[str, Any] | None:
        """The most severe alert, then the most money, lost or gained (unknown last), then the id."""
        return min(alerts, default=None, key=lambda a: (SEVERITY_ORDER.get(a["severity"], 9),
                                                        -abs(a["impact_estimate"] or 0.0), a["alert_id"]))  # fmt: skip

    def _alert_lines(
        self, alerts: list[dict[str, Any]], docs: dict[str, dict[str, Any]], currency: str,
        status: str = "not_evaluated", missing: int = 0,
    ) -> list[SummaryLine]:  # fmt: skip
        """`status` is the alerts document's coverage of the scope: the all-clear line needs `no_alerts` (or
        `alerts_found`); with no status given nothing says the alerts were checked, so the lines say so."""
        if not alerts:
            if status in FULL:
                return [SummaryLine(kind="no_alerts", text_key="summary.no_alerts", source_kind="alerts")]
            if status == "partial":
                return [SummaryLine(kind="alerts_partial", text_key="summary.alerts_partial",
                                    params={"missing": missing}, source_kind="alerts")]  # fmt: skip
            return [SummaryLine(kind="alerts_unknown", text_key="summary.alerts_unknown", source_kind="alerts")]
        high = [a for a in alerts if a["severity"] == "high"]
        lines = [SummaryLine(kind="alerts", text_key="summary.alerts", params={"total": len(alerts), "high": len(high)},
                             refs=[a["alert_id"] for a in alerts], source_kind="alerts")]  # fmt: skip
        top = self._top(alerts)
        assert top is not None
        impact = top["impact_estimate"]
        lines.append(SummaryLine(
            kind="top_alert", text_key="summary.top_alert" if impact is None else "summary.top_alert_impact",
            params={"alert_title": top["type"], "severity": top["severity"],
                    **({} if impact is None else {"impact": impact, "currency": currency})},
            refs=[top["alert_id"]], source_kind="alerts"))  # fmt: skip
        cause = next(
            (i for i in docs.get("root-causes", {}).get("items", []) if i["alert_id"] == top["alert_id"]), None
        )
        if cause and cause["drivers"]:
            d = cause["drivers"][0]
            lines.append(SummaryLine(kind="top_cause", text_key=d["text_key"], params=d["params"], refs=[top["alert_id"]],
                                     source_kind="root-causes"))  # fmt: skip
        ids = {a["alert_id"] for a in alerts}
        plans = [p for p in docs.get("action-plans", {}).get("items", []) if p["alert_id"] in ids]
        if plans:
            lines.append(SummaryLine(kind="actions", text_key="summary.actions",
                                     params={"count": sum(len(p["actions"]) for p in plans)},
                                     refs=[p["alert_id"] for p in plans], source_kind="action-plans"))  # fmt: skip
        if status == "partial":  # alerts exist, but some types were not checked: say so next to them
            lines.append(SummaryLine(kind="alerts_partial", text_key="summary.alerts_partial",
                                     params={"missing": missing}, source_kind="alerts"))  # fmt: skip
        return lines

    def _scope(self, branch: str, alerts: list[dict[str, Any]], docs: dict[str, dict[str, Any]]) -> SummaryScope:
        mine = [a for a in alerts if str(a["branch_id"]) == branch]
        status = branch_alert_status(docs["alerts"], branch)
        lines = self._alert_lines(mine, docs, str(docs["alerts"].get("currency", "")), status,
                                  not_checked_count(docs["alerts"], branch))  # fmt: skip
        lines += self._forecast_lines(next((s for s in docs.get("forecast-screen", {}).get("scopes", [])
                                            if s.get("branch_id") == branch), None))  # fmt: skip
        lines += self._menu_lines(next((s for s in docs.get("menu-engineering", {}).get("scopes", [])
                                        if s.get("branch_id") == branch), None))  # fmt: skip
        return SummaryScope(scope="branch", branch_id=branch, lines=lines, alerts_status=status)

    def _tenant(
        self, branches: list[str], alerts: list[dict[str, Any]], docs: dict[str, dict[str, Any]]
    ) -> SummaryScope:
        status = tenant_alert_status(docs["alerts"], branches)
        lines = self._alert_lines(alerts, docs, str(docs["alerts"].get("currency", "")), status,
                                  not_checked_count(docs["alerts"], None))  # fmt: skip
        worst = sorted({str(a["branch_id"]) for a in alerts if a["severity"] == "high"})
        if worst:
            lines.append(SummaryLine(kind="attention_branches", text_key="summary.attention_branches",
                                     params={"count": len(worst)}, refs=worst[:MAX_ATTENTION],
                                     source_kind="alerts"))  # fmt: skip
        lines += self._forecast_lines(next((s for s in docs.get("forecast-screen", {}).get("scopes", [])
                                            if s["scope"] == "network"), None))  # fmt: skip
        lines += self._menu_lines(next((s for s in docs.get("menu-engineering", {}).get("scopes", [])
                                        if s["scope"] == "network"), None))  # fmt: skip
        return SummaryScope(scope="network", lines=lines, alerts_status=status)

    @staticmethod
    def _forecast_lines(scope: dict[str, Any] | None) -> list[SummaryLine]:
        if scope is None:
            return []
        lines = []
        if scope.get("next_7_net_sales") is not None:
            pct = scope.get("vs_prior_7_pct")
            lines.append(SummaryLine(
                kind="forecast_week", text_key="summary.forecast_week" if pct is None else "summary.forecast_week_vs",
                params={"net_sales": scope["next_7_net_sales"], **({} if pct is None else {
                    "pct": abs(pct), "direction": "above" if pct >= 0 else "below"})}, source_kind="forecast-screen"))  # fmt: skip
        card = scope.get("accuracy") or {}
        if card.get("status") == "available" and card.get("value") is not None:
            lines.append(SummaryLine(kind="accuracy", text_key="summary.accuracy", params={"wape": card["value"]},
                                     source_kind="forecast-screen"))  # fmt: skip
        return lines

    @staticmethod
    def _menu_lines(scope: dict[str, Any] | None) -> list[SummaryLine]:
        if scope is None or not scope.get("active_items"):
            return []
        by = scope.get("by_class", {})
        return [SummaryLine(kind="menu", text_key="summary.menu",
                            params={"stars": by.get("star", 0), "dogs": by.get("dog", 0), "items": scope["active_items"]},
                            source_kind="menu-engineering")]  # fmt: skip
