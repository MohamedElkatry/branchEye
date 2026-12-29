"""Alerts engine (C-040): the tenant's current alerts, published to POST /ai/results/alerts as one AlertsResult.

    BE_ALERTS   "1" (default): on. "0": skipped.

Fills the Overview counts, the Alerts list, Alert details and the notification bell. Deterministic, no LLM.

Sources (each alert keeps the ids of the signals behind it):
  sales_drop / sales_spike   unusual_day signals of the anomaly engine (robust z on actual vs expected), kept when
                             the % vs expected passes the tenant threshold and the event ends in the branch's last
                             RECENT_DAYS final days (older events stay history, never a new bell). Impact: observed - expected (estimate).
  product_decline            product_decline signals of product performance, kept when the % change passes the
                             threshold. Impact: missing units x the product's net price per unit in the signal's
                             windows (estimate). A signal flagged ramadan_shift (into or out of Ramadan between
                             the two windows) stays medium, off the bell, with a reason text that says which.
  food_cost_pct_high         per branch, the last KPI_DAYS final days: COGS / net sales x 100 above the threshold
                             (the screen's "food cost ratio"; the metrics engine's cost_of_sales_pct adds waste).
  waste_pct_high             the same with waste cost; only for branches whose POS tracks waste. Impact of both:
                             (value - threshold) % of the window's net sales (estimate). An unknown cost on any day
                             of the window gives no alert: unknown is never zero.
  forecast_drift             forecast_drift signals (live accuracy, BE_FORECAST_ACCURACY); the engine's own rule is
                             the threshold (threshold_source engine); no impact can be counted.

Thresholds: the tenant's, from GET /ai/data/alert-thresholds (C-040, proposed; read only when capabilities list
`alert_thresholds`), a branch row over the tenant row over the defaults in TYPES. `enabled: false` switches a type
off. The engines that emit the signals keep their own statistical bar: a tenant threshold looser than it has no
effect. Severity: high when the value is past the threshold by (HIGH_FACTOR - 1) x |threshold| or the signal itself
is high; high alerts notify. Numbers are AI working numbers (provenance.metric_source), never the official KPIs.
Calendar (data/calendar.py through the anomaly engine's calendar_info, Hijri
countries only, point in time): calendar_context says the period holds an Eid or public holiday (`holiday`) or
Ramadan days (`ramadan`).
Ids: sliding-window types keep one id while the condition lasts (no new bell each day); sales events key on their
first day. A source engine that failed, was skipped or (drift) did not score leaves its types out of
`types_evaluated`, so .NET keeps their old alerts. A branch its source engine could not judge (under MIN_KPI_DAYS scored
days in the last KPI_DAYS, no product to compare, too few scored forecast days) is `insufficient_data` / `not_scored` in
`branch_coverage`, never "no alerts"; a found alert always stands.
"""

from __future__ import annotations

import math
import os
from collections.abc import Collection
from dataclasses import dataclass
from typing import Any, Literal

import pandas as pd

from contracts.common import Period
from connect.text import clean_text
from contracts.data import money_currency
from contracts.results import (
    Alert,
    AlertProvenance,
    AlertsResult,
    AlertsSummary,
    BranchAlertCoverage,
    EngineRun,
    TypeNotEvaluated,
)
from contracts.signals import Signal, _digest
from data.quality import normalize_setting, setting_flag
from engines.anomaly.engine import MIN_HISTORY_DAYS, country_calendar, low_volume
from engines.alerts import lifecycle
from engines.base import Engine, EngineOutput, RunContext
from engines.product_performance.engine import WINDOW_DAYS

ENABLED = os.environ.get("BE_ALERTS", "1").strip() != "0"
KPI_DAYS = 7
RECENT_DAYS = 7  # a sales drop / spike is a current alert only when it ends in the branch's last RECENT_DAYS final days
MIN_KPI_DAYS = 5  # trading days the KPI window must hold
HIGH_FACTOR = 1.5
MAX_LAG_DAYS = 3  # a branch whose last complete day is older than this behind the snapshot is "stale_data"
SALES_TYPES = ("sales_drop", "sales_spike")
DATA_REASONS = ("insufficient_data", "stale_data")
NOT_APPLICABLE = "n/a"  # a type that does not apply to the branch (switched off, or waste the POS does not track)


@dataclass(frozen=True)
class TypeSpec:
    category: str  # the screen's type filter
    capability: str  # whose sources the alert reads (provenance.data_sources)
    default: float | None  # threshold in the alert's unit; None: the source engine's own rule (forecast drift)
    comparison: str  # "below" | "above"
    source: str  # the engine whose output it needs; a failed one leaves the type unevaluated
    sliding: bool  # read over a window that slides each run: the id leaves the period out


TYPES: dict[str, TypeSpec] = {
    "sales_drop": TypeSpec("sales", "sales", -15.0, "below", "anomaly", False),  # % vs expected
    "sales_spike": TypeSpec("sales", "sales", 25.0, "above", "anomaly", False),
    "product_decline": TypeSpec("products", "sales", -30.0, "below", "product_performance", True),  # % vs before
    "food_cost_pct_high": TypeSpec("food_cost", "sales", 35.0, "above", "marts", True),  # % of net sales
    "waste_pct_high": TypeSpec("waste", "waste", 5.0, "above", "marts", True),
    "forecast_drift": TypeSpec("forecast", "sales", None, "above", "forecast", True),
}
COST_SHARES = {"food_cost_pct_high": ("food_cost_pct", "cogs"), "waste_pct_high": ("waste_pct", "waste_cost")}


def alert_id(tenant: str, kind: str, branch: str, product: str | None, metric: str, start: Any) -> str:
    first_day = None if TYPES[kind].sliding else str(start)
    key = {"tenant": tenant, "type": kind, "branch": branch, "product": product, "metric": metric, "day": first_day}
    return "alr_" + _digest(key)


def _valid(kind: str, value: float) -> bool:
    """A tenant threshold in the alert's unit and sign: drops are negative %, spikes positive, cost shares 0-100."""
    if kind in COST_SHARES:
        return 0 < value <= 100
    return value < 0 if TYPES[kind].comparison == "below" else value > 0


class Thresholds:
    """The tenant's thresholds over the defaults. `table`: the alert-thresholds dataset, or None. A row with an
    unknown type, a missing or non-numeric threshold, or the wrong sign is left out with a warning (the default
    applies). Warnings never quote the row: the run envelope can reach users of other branches."""

    def __init__(self, table: pd.DataFrame | None):
        self.rows: dict[tuple[str, str | None], float | None] = {}  # None: switched off
        self.warnings: list[str] = []
        if table is None or table.empty:
            return
        left_out = 0
        for r in normalize_setting("alert-thresholds", table).to_dict("records"):  # the snapshot's types (idempotent)
            kind, branch, value = r["alert_type"], r["branch_id"], r["threshold"]
            if kind not in TYPES or TYPES[kind].default is None:
                left_out += 1
            elif setting_flag(r["enabled"]) is False:  # switching off needs no threshold; empty is on
                self.rows[(kind, branch)] = None
            elif not math.isfinite(value) or not _valid(kind, value):
                left_out += 1
            else:
                self.rows[(kind, branch)] = float(value)
        if left_out:
            self.warnings.append(f"alerts: {left_out} threshold rows left out (unknown type, empty or wrong sign)")

    def get(self, kind: str, branch: str) -> tuple[float, str, str] | None:
        """(threshold, comparison, source), or None when the type is switched off for the branch."""
        spec = TYPES[kind]
        for key in ((kind, branch), (kind, None)):
            if key in self.rows:
                value = self.rows[key]
                return None if value is None else (value, spec.comparison, "tenant")
        return float(spec.default or 0.0), spec.comparison, "default"


def passes(value: float, threshold: float, comparison: str) -> bool:
    return value <= threshold if comparison == "below" else value >= threshold


def severity(value: float, threshold: float, signal_high: bool = False) -> str:
    """High when the value is past the threshold by (HIGH_FACTOR - 1) x |threshold| or more, either direction."""
    return "high" if signal_high or abs(value - threshold) >= (HIGH_FACTOR - 1) * abs(threshold) else "medium"


class Calendar:
    """One run's calendar, per country: Eid and holiday days, and Ramadan days."""

    def __init__(self, ctx: RunContext):
        self.ctx = ctx
        start, end = ctx.snapshot.window
        self.span = (start - pd.Timedelta(days=2 * WINDOW_DAYS), end)  # a product decline's earlier window
        self.by_country: dict = {}
        self.warnings: list[str] = []

    def context(self, branch: str, period: Period) -> str | None:
        # declared branch holidays have no .NET contract yet (BranchMeta.holidays is benchmarks only): the country's
        country = self.ctx.marts.branch_countries.get(branch)
        holidays, ramadan = country_calendar(self.by_country, self.warnings, "alerts", self.span, country)
        days = pd.date_range(period.start, period.end)
        return "holiday" if not holidays.isdisjoint(days) else "ramadan" if not ramadan.isdisjoint(days) else None


class AlertsEngine(Engine):
    name = "alerts"
    version = "0.1.1"  # 0.1.1: a type is evaluated for a branch only when its source engine could judge it there
    depends_on = ()  # C-055: no engine reads the metrics output (every engine reads the shared marts), so a failed
    # metrics run must not skip it; `metrics` stays an ordering dependency
    optional_deps = ("metrics", "anomaly", "product_performance", "forecast")
    requires = ("sales",)
    result_kind = "alerts"

    def run(self, ctx: RunContext) -> EngineOutput:
        if not ENABLED:
            return EngineOutput(status="skipped", warnings=["alerts: off (BE_ALERTS=0)"])
        snap = ctx.snapshot
        th, cal = Thresholds(snap.tables.get("alert-thresholds")), Calendar(ctx)
        found = [a for a in (*self._sales(ctx, th, cal), *self._products(ctx, th, cal), *self._kpis(ctx, th, cal),
                             *self._drift(ctx, cal)) if a is not None]  # fmt: skip
        # (branch, type) -> None evaluated | NOT_APPLICABLE | the reason it was not
        checks = self._checks(ctx, th, {(a.branch_id, a.type) for a in found})
        alerts = sorted(
            # an alert is raised only where its type was evaluated for the branch (a stale or short window is not read)
            (a for a in found if checks.get((a.branch_id, a.type)) not in DATA_REASONS),
            key=lambda a: (a.severity != "high", a.branch_id, a.type, str(a.period.start), a.product_id or ""),
        )
        evaluated = [k for k, s in TYPES.items() if self._evaluated(ctx, k, s.source)]
        fresh = alerts  # found and evaluated this run: what the other engines analyse
        previous, basis, notes = self._previous(ctx)
        alerts, resolved = lifecycle.apply(alerts, previous, checks, ctx.run_id, snap.window[1], NOT_APPLICABLE)
        alerts.sort(key=lambda a: (a.severity != "high", a.branch_id, a.type, str(a.period.start), a.product_id or ""))
        not_evaluated, coverage = self._coverage(ctx, checks, alerts, evaluated)
        failed = sorted({s.source for k, s in TYPES.items() if k not in evaluated})
        warnings = [] if "alert-thresholds" in snap.tables else ["alerts: default thresholds (no alert-thresholds)"]
        warnings += th.warnings + cal.warnings + notes
        warnings += [f"alerts: no result from {e}; its alert types keep the previous run's list" for e in failed]
        result = AlertsResult(
            run=EngineRun(
                run_id=ctx.run_id,
                tenant_id=snap.tenant_id,
                engine_name=self.name,
                engine_version=self.version,
                input_snapshot_id=snap.snapshot_id,
                period=Period(start=snap.window[0], end=snap.window[1]),
                warnings=warnings,
            ),
            currency=money_currency(snap.capabilities),
            as_of=snap.window[1],
            items=alerts,
            types_evaluated=evaluated,
            types_not_evaluated=not_evaluated,
            branch_coverage=coverage,
            resolved_items=resolved,
            lifecycle_basis=basis,
            summary=AlertsSummary.of([a.model_dump() for a in alerts]),
            data_origin=snap.capabilities.data_origin or "unknown",
        )
        return EngineOutput(
            data={"alerts": fresh, "alerts_open": alerts}, result=result.model_dump(mode="json"), warnings=warnings
        )

    @staticmethod
    def _previous(ctx: RunContext) -> tuple[dict | None, Literal["previous_result", "none"], list[str]]:
        """The last published alerts result (the lifecycle's memory), how it was obtained and any warning."""
        reader = ctx.results_reader
        if reader is None:
            return None, "none", ["alerts: no results reader: every alert is new; .NET must not resolve by absence"]
        try:
            found = lifecycle.latest(reader.published_results("alerts"), ctx.snapshot.tenant_id)
        except Exception as exc:  # noqa: BLE001 (an unreadable history must not stop the alerts)
            return None, "none", [f"alerts: previous result not read ({type(exc).__name__}): every alert is new"]
        return found, "previous_result", []

    # ------------------------------------------------------------ coverage (C-052)
    @staticmethod
    def _branches(ctx: RunContext) -> list[str]:
        ids = set(ctx.marts.complete_until)
        table = ctx.snapshot.tables.get("branches")
        if table is not None and "branch_id" in table.columns:
            ids |= {str(b) for b in table["branch_id"]}
        return sorted(ids)

    @staticmethod
    def _window(
        ctx: RunContext, branch: str, by_branch: dict[str, pd.DataFrame]
    ) -> tuple[pd.DataFrame | None, str | None]:
        """The branch's KPI window (its last KPI_DAYS complete days, trading days only) or the reason there is none:
        insufficient_data (no sales, fewer than MIN_KPI_DAYS trading days, no net sales) or stale_data (its last
        complete day is more than MAX_LAG_DAYS behind the snapshot)."""
        until = ctx.marts.complete_until.get(branch)
        if until is None or branch not in by_branch:
            return None, "insufficient_data"
        end = pd.Timestamp(until)
        if (pd.Timestamp(ctx.snapshot.window[1]) - end).days > MAX_LAG_DAYS:
            return None, "stale_data"
        d = by_branch[branch]
        d = d[
            d["business_date"].between(end - pd.Timedelta(days=KPI_DAYS - 1), end) & ~d["is_missing_day"].astype(bool)
        ]
        if len(d) < MIN_KPI_DAYS or float(d["net_sales"].sum()) <= 0:
            return None, "insufficient_data"
        return d, None

    @staticmethod
    def _judged(ctx: RunContext, kind: str, branch: str) -> bool:
        """The type's source engine had enough to judge the branch by (an engine that does not say: taken as yes)."""
        up = ctx.upstream(TYPES[kind].source)
        data = up.data if up is not None else {}
        if kind in SALES_TYPES and "judged" in data:
            end = pd.Timestamp(ctx.marts.complete_until[branch])
            recent = [d for d in data["judged"].get(branch, ()) if end - pd.Timedelta(days=KPI_DAYS - 1) <= d <= end]
            return len(recent) >= MIN_KPI_DAYS
        key = {"product_decline": "compared", "forecast_drift": "drift_checked"}.get(kind, "")
        return key not in data or branch in data[key]

    def _checks(
        self, ctx: RunContext, th: Thresholds, found: Collection[tuple[str, str]] = ()
    ) -> dict[tuple[str, str], str | None]:
        """For every branch and type: None (evaluated), NOT_APPLICABLE, or why it was not evaluated. Unknown is never
        "nothing found": a type is evaluated only when its source ran and could judge the branch, and the branch has
        enough, recent data. `found`: the (branch, type) of this run's alerts, which stand."""
        daily = ctx.marts.branch_daily
        by_branch = dict(tuple(daily.groupby(daily["branch_id"].astype(str))))
        out: dict[tuple[str, str], str | None] = {}
        for branch in self._branches(ctx):
            window, why = self._window(ctx, branch, by_branch)
            history = by_branch.get(branch)
            enough_history = (
                history is not None and int((~history["is_missing_day"].astype(bool)).sum()) >= MIN_HISTORY_DAYS
            )
            for kind, spec in TYPES.items():
                if th.get(kind, branch) is None and spec.default is not None:
                    out[(branch, kind)] = NOT_APPLICABLE  # switched off by the tenant
                elif kind == "waste_pct_high" and window is not None and not bool(window["waste_tracked"].all()):
                    out[(branch, kind)] = NOT_APPLICABLE  # the POS does not track waste: unknown, nothing to check
                elif not self._evaluated(ctx, kind, spec.source):
                    up = ctx.upstream(spec.source)
                    out[(branch, kind)] = (
                        "not_scored" if up is not None and kind == "forecast_drift" else "source_not_run"
                    )
                elif window is None:
                    out[(branch, kind)] = why  # no recent actuals: nothing was scored for the branch, drift included
                elif kind in SALES_TYPES and (not enough_history or low_volume(history)):
                    out[(branch, kind)] = "insufficient_data"  # MIN_HISTORY_DAYS of history and MIN_DAILY_ORDERS (P2-1)
                elif (branch, kind) not in found and not self._judged(ctx, kind, branch):
                    out[(branch, kind)] = "not_scored" if kind == "forecast_drift" else "insufficient_data"
                elif kind in COST_SHARES and (
                    COST_SHARES[kind][1] not in window or window[COST_SHARES[kind][1]].isna().any()
                ):
                    out[(branch, kind)] = "cost_unknown"
                else:
                    out[(branch, kind)] = None
        return out

    def _coverage(
        self, ctx: RunContext, checks: dict[tuple[str, str], str | None], alerts: list[Alert], evaluated: list[str]
    ) -> tuple[list[TypeNotEvaluated], list[BranchAlertCoverage]]:
        sources = {k: "source_not_run" for k in TYPES if k not in evaluated}
        for k in sources:
            if k == "forecast_drift" and ctx.upstream(TYPES[k].source) is not None:
                sources[k] = "not_scored"
        tenant = [TypeNotEvaluated(type=k, reason=r) for k, r in sources.items()]
        have = {a.branch_id for a in alerts}
        coverage: list[BranchAlertCoverage] = []
        for branch in self._branches(ctx):
            mine = {k: checks[(branch, k)] for k in TYPES if checks[(branch, k)] != NOT_APPLICABLE}
            done = [k for k, r in mine.items() if r is None]
            missing = [TypeNotEvaluated(type=k, reason=r) for k, r in mine.items() if r is not None]
            if not missing:
                status = "alerts_found" if branch in have else "no_alerts"
            elif done:
                status = "partial"
            elif all(m.reason in ("insufficient_data", "stale_data") for m in missing):
                status = "insufficient_data"
            else:
                status = "not_evaluated"
            coverage.append(BranchAlertCoverage(branch_id=branch, status=status, types_evaluated=done,
                                                types_not_evaluated=missing))  # fmt: skip
        return tenant, coverage

    # ------------------------------------------------------------ builders
    def _alert(self, ctx: RunContext, cal: Calendar, kind: str, sig: Signal | None,
               limit: tuple[float, str, str] | None, *, branch: str, metric: str, value: float, period: Period,
               params: dict[str, Any], product: str | None = None, observed: float | None = None,
               expected: float | None = None, impact: float | None = None, impact_basis: str | None = None,
               unit: str = "pct", ramadan_shift: str | None = None) -> Alert | None:  # fmt: skip
        """The alert, or None when the type is off for the branch or the value does not pass the threshold."""
        if limit is None or not passes(value, limit[0], limit[1]):
            return None
        threshold, comparison, source = limit
        signal_high = sig is not None and sig.severity in ("high", "critical")
        sev = "medium" if ramadan_shift else severity(value, threshold, signal_high)  # Ramadan shift: not the bell
        snap, spec = ctx.snapshot, TYPES[kind]
        return Alert(
            alert_id=alert_id(snap.tenant_id, kind, branch, product, metric, period.start),
            type=kind,
            category=spec.category,
            severity=sev,
            notify=sev == "high",
            branch_id=branch,
            product_id=product,
            metric=metric,
            value=round(value, 2),
            threshold=threshold,
            comparison=comparison,  # type: ignore[arg-type]
            unit=unit,  # type: ignore[arg-type]
            observed=observed,
            expected=expected,
            period=period,
            title_key=f"alert.title.{kind}",
            reason_key=f"alert.reason.{kind}"
            + {"into": "_ramadan", "out_of": "_after_ramadan"}.get(ramadan_shift or "", ""),
            params={
                "branch_id": branch,
                **({"product_id": product} if product else {}),
                "value": round(value, 1),
                "threshold": threshold,
                "start": period.start.isoformat(),
                "end": period.end.isoformat(),
                **params,
            },  # fmt: skip
            impact_estimate=None if impact is None else round(impact, 2),
            impact_basis=impact_basis,
            calendar_context=cal.context(branch, period),
            provenance=AlertProvenance(
                engine=sig.engine if sig else self.name,
                engine_version=sig.engine_version if sig else self.version,
                input_snapshot_id=snap.snapshot_id,
                signal_ids=[sig.signal_id] if sig else [],
                threshold_source=source,
                basis=sig.details.get("basis") if sig else None,
                data_sources=[
                    clean_text(src.name or src.vendor or src.source_id) or src.source_id
                    for src in snap.capabilities.sources
                    if branch in src.branch_ids and spec.capability in src.capabilities
                ],
            ),
        )

    @staticmethod
    def _evaluated(ctx: RunContext, kind: str, source: str) -> bool:
        """The type was checked this run: its source completed (and, for drift, live accuracy scored). Else .NET
        keeps its previous alerts: a skipped or failed source must not empty them."""
        if source == "marts":  # read from the shared marts, not from another engine's output
            return True
        out = ctx.upstream(source)
        return out is not None and (kind != "forecast_drift" or "accuracy" in out.data)

    @staticmethod
    def _signals(ctx: RunContext, engine: str, kind: str) -> list[Signal]:
        out = ctx.upstream(engine)
        return [s for s in out.signals if s.type == kind] if out else []

    def _sales(self, ctx: RunContext, th: Thresholds, cal: Calendar) -> list[Alert | None]:
        alerts: list[Alert | None] = []
        final = ctx.marts.complete_until
        for s in self._signals(ctx, "anomaly", "unusual_day"):
            kind = "sales_drop" if s.details.get("direction") == "drop" else "sales_spike"
            branch, pct = str(s.scope.branch_id), s.details.get("pct_vs_expected")
            if pct is None or s.observed is None or s.expected is None:
                continue
            until = pd.Timestamp(final.get(branch, ctx.snapshot.window[1]))
            if pd.Timestamp(s.period.end) < until - pd.Timedelta(days=RECENT_DAYS - 1):
                continue  # an older event: history (the anomaly engine's signals), not a current alert
            impact = s.observed - s.expected
            basis = "lost_sales_vs_expected" if impact < 0 else "extra_sales_vs_expected"
            alerts.append(self._alert(ctx, cal, kind, s, th.get(kind, branch), branch=branch, metric="net_sales",
                                      value=float(pct), period=s.period, observed=s.observed, expected=s.expected,
                                      impact=impact, impact_basis=basis,
                                      params={"observed": s.observed, "expected": s.expected,
                                              "days": s.details.get("days")}))  # fmt: skip
        return alerts

    def _products(self, ctx: RunContext, th: Thresholds, cal: Calendar) -> list[Alert | None]:
        alerts: list[Alert | None] = []
        for s in self._signals(ctx, "product_performance", "product_decline"):
            branch, product, d = str(s.scope.branch_id), str(s.scope.product_id), s.details
            if d.get("pct_change") is None:
                continue
            impact = None
            if s.observed is not None and s.expected is not None:
                price = self.unit_price(d, s.observed)
                impact = None if price is None else (s.observed - s.expected) * price
            alerts.append(self._alert(ctx, cal, "product_decline", s, th.get("product_decline", branch),
                                      branch=branch, product=product, metric="qty", value=float(d["pct_change"]),
                                      period=s.period, observed=s.observed, expected=s.expected, impact=impact,
                                      impact_basis=None if impact is None else "lost_sales_units_x_price",
                                      ramadan_shift=d.get("ramadan_shift") or None,
                                      params={"units_now": s.observed, "units_expected": s.expected,
                                              "window_days": d.get("window_days")}))  # fmt: skip
        return alerts

    @staticmethod
    def unit_price(details: dict[str, Any], units_now: float) -> float | None:
        """Net sales per unit of the product in the signal's last window, else in the earlier one."""
        for sales, qty in (
            (details.get("net_sales_now"), units_now),
            (details.get("net_sales_before"), details.get("qty_before")),
        ):
            if sales is not None and qty:
                return float(sales) / float(qty)
        return None

    def _kpis(self, ctx: RunContext, th: Thresholds, cal: Calendar) -> list[Alert | None]:
        alerts: list[Alert | None] = []
        daily = ctx.marts.branch_daily
        by_branch = dict(tuple(daily.groupby(daily["branch_id"].astype(str))))  # split once, not per branch
        for branch, until in ctx.marts.complete_until.items():
            d, _ = self._window(ctx, branch, by_branch)
            if d is None:
                continue
            end = pd.Timestamp(until)
            start = end - pd.Timedelta(days=KPI_DAYS - 1)
            sales = float(d["net_sales"].sum())
            period = Period(start=start.date(), end=end.date())
            for kind, (metric, col) in COST_SHARES.items():
                if kind == "waste_pct_high" and not bool(d["waste_tracked"].all()):
                    continue  # the POS does not track waste: unknown, never an alert
                if col not in d or d[col].isna().any():  # unknown cost on a day: no alert (unknown is never zero)
                    continue
                cost = float(d[col].sum())
                value = cost / sales * 100
                limit = th.get(kind, branch)
                impact = None if limit is None else (value - limit[0]) / 100 * sales
                alerts.append(self._alert(ctx, cal, kind, None, limit, branch=branch, metric=metric, value=value,
                                          period=period, observed=round(cost, 2), impact=impact,
                                          impact_basis="cost_above_threshold",
                                          params={"cost": round(cost, 2), "net_sales": round(sales, 2),
                                                  "days": len(d)}))  # fmt: skip
        return alerts

    def _drift(self, ctx: RunContext, cal: Calendar) -> list[Alert | None]:
        alerts: list[Alert | None] = []
        for s in self._signals(ctx, "forecast", "forecast_drift"):
            if s.observed is None or s.expected is None:
                continue
            # relative MASE drifts upward; interval coverage can drift either way
            above = s.metric == "relative_mase" or s.observed > s.expected
            limit = (round(s.expected, 4), "above" if above else "below", "engine")
            alerts.append(self._alert(ctx, cal, "forecast_drift", s, limit, branch=str(s.scope.branch_id),
                                      metric=str(s.metric), value=s.observed, period=s.period, unit="ratio",
                                      params={"metric": s.metric}))  # fmt: skip
        return alerts
