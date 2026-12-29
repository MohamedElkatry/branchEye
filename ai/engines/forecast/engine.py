"""Forecast engine: branch x day net sales. A pipeline, not a model (docs/FORECAST_ENGINE.md):

    data checks -> features -> baselines + candidate models -> rolling backtest -> model selection
                -> prediction intervals (calibrated separately) -> versioned result

Built so far:
  F0  per-branch day classification and data checks, the seasonal-naive forecast with a trace of the history
      day behind every forecast value, and provenance (tenant, snapshot, sources, data window).
  F1  rolling-origin backtest (WAPE / MASE per horizon, holdout kept apart).
  F2  every registered model (models.py: 5 baselines, AutoETS / Theta / AutoARIMA, 2 experimental ML) is
      scored by the same backtest; the scores are reported per branch.
  F3  per-branch selection (selection.py) on shared selection folds; served only if it beats seasonal naive
      on the untouched holdout, else the best baseline, else seasonal naive. The report is in branch.selection.
  F4  80% split-conformal intervals per horizon (intervals.py), calibrated on dedicated folds, published only
      when holdout coverage is within tolerance. The report is in branch.intervals.
  F5  versioning (config hash, library versions, output hash) and the demo / validation label (versioning.py);
      published by the orchestrator to POST /ai/results/forecasts. No LLM anywhere in this pipeline.
Each branch serves the model F3 selected (seasonal naive unless another one passes the holdout gate).

The forecast is an internal working number, never an official financial KPI. v1 is not proven good enough
to drive inventory, labour or recipe/BOM; those engines must not treat it as item- or hour-level demand.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from importlib import import_module
from typing import Any, Final, Literal

import pandas as pd

from contracts import failures
from contracts.common import Period, Scope
from contracts.signals import Signal
from contracts.data import money_currency
from contracts.results import (
    EngineRun,
    ForecastAccuracyResult,
    ForecastAccuracyRow,
    ForecastBacktest,
    ForecastBranch,
    ForecastDriftAlert,
    ForecastPoint,
    ForecastProvenance,
    ForecastResult,
    ForecastSelection,
    ForecastSource,
)
from data.calendar import calendar_version
from data.snapshot import Snapshot
from engines.base import Engine, EngineOutput, RunContext, requires_package
from engines.forecast.backtest import HORIZON_DAYS, BacktestPlan, plan_origins, run_backtest, summarize
from engines.forecast.calendar_features import day_flags, features_for, segment
from engines.forecast.closures import (
    BranchMeta,
    apply_declared_closures,
    branch_meta,
    completeness_notes,
    sales_sources,
)
from engines.forecast.data_checks import branch_frame, history_hash, safe_check_branch, tenant_until, trained_cutoff
from engines.forecast.baselines import InsufficientHistory, ModelError
from engines.forecast.models import CANDIDATES, SERVED_MODEL, ForecastModel
from engines.forecast import (
    accuracy,
    bias,
    blend,
    cold_start,
    decompose,
    ensemble,
    explain,
    foundation,
    hourly,
    parallel,
    pooled,
    promotions,
    schedules,
    targets,
    thief,
)
from engines.forecast.cold_start import ColdStart
from engines.forecast.decompose import OrdersTimesAOV
from engines.forecast.blend import BlendForecasts
from engines.forecast.foundation import FoundationForecasts
from engines.forecast.pooled import PooledLightGBM
from engines.forecast import intervals as conformal  # the module; `intervals` is a local name below
from engines.forecast.intervals import LEVEL as INTERVAL_LEVEL
from engines.forecast.intervals import calibrate, no_intervals
from engines.forecast.selection import not_backtested, select_model
from engines.forecast.versioning import config_hash, library_versions, output_hash, validation_label

REFERENCE_MODEL = SERVED_MODEL  # seasonal naive: the reference every selected model must beat

TARGET: Final[Literal["net_sales"]] = "net_sales"
FAILED = "forecast failed"  # an unexpected error in one branch (safe_forecast_branch)


class AllBranchesFailed(RuntimeError):
    """Every branch failed: the engine fails visibly. Its message holds only branch ids and failure codes."""

    code: Final = "ALL_BRANCHES_FAILED"


EvaluationStatus = Literal["not_backtested", "partially_backtested", "backtested"]


def forecast_points(
    branch_id: str,
    forecast: pd.DataFrame,
    closed_weekdays: frozenset[int],
    quantiles: dict[int, float] | None = None,
    target: str = TARGET,
    *,
    closed_dates: frozenset[date] = frozenset(),
    suspected_weekdays: frozenset[int] = frozenset(),
    declared_hours: bool = False,
    calendar: dict[date, tuple[list[str], str]] | None = None,
) -> list[ForecastPoint]:
    """Contract points (horizon 1 = the first forecast day). Seasonal naive is traced to a history day; any other
    served model's points have method "model" (branch.model names it), or the declared-closure method.
    lower / upper only with accepted F4 quantiles (one per horizon). day_status (C-015): declared_closed, else
    suspected_closure on an undeclared weekday that is usually empty, else expected_open with declared hours, else
    schedule_unknown. calendar_events / calendar_status (C-027): the day's Hijri events (calendar_features.day_flags)."""
    out = []
    for h, (d, r) in enumerate(forecast.iterrows(), start=1):
        point = round(float(r.point), 2)
        bounds: dict[str, Any] = {}
        if quantiles:
            q = quantiles[h]
            bounds = dict(
                lower=round(max(0.0, point * (1 - q)), 2),
                upper=round(point * (1 + q), 2),
                interval_level=INTERVAL_LEVEL,
            )
        if "method" in forecast.columns:
            method, src, val = r.method, r.source_date, r.source_value
        else:
            method = "declared_closed_weekday" if d.day_of_week in closed_weekdays else "model"
            if d.date() in closed_dates:  # set to 0 by apply_declared_closures: say so, never "model"
                method = "declared_closure"
            src, val = None, None
        if method in ("declared_closed_weekday", "declared_closure"):
            status = "declared_closed"
        elif d.day_of_week in suspected_weekdays:
            status = "suspected_closure"
        else:
            status = "expected_open" if declared_hours else "schedule_unknown"
        out.append(
            ForecastPoint(
                branch_id=branch_id,
                date=d.date(),
                horizon_days=h,
                target=target,
                point=point,
                method=method,
                source_date=None if pd.isna(src) else src,
                source_value=None if pd.isna(val) else round(float(val), 2),
                day_status=status,
                **bounds,
                **_calendar_fields((calendar or {}).get(d.date())),
            )
        )
    return out


def _calendar_fields(flags: tuple[list[str], str] | None) -> dict[str, Any]:
    return {} if flags is None else {"calendar_events": list(flags[0]), "calendar_status": flags[1]}


@dataclass
class BranchBacktest:
    scores: list[ForecastBacktest]
    selection: ForecastSelection
    warning: str | None = None
    plan: BacktestPlan | None = None
    errors: pd.DataFrame | None = None


def _bias_adjust(errors: pd.DataFrame, method: str) -> conformal.Adjust:
    """Round 2 (B): backtest rows -> the same rows with the bias factor known at each row's own origin applied."""
    cache: dict[pd.Timestamp, float] = {}

    def adjust(rows: pd.DataFrame) -> pd.DataFrame:
        for o in rows["origin"].unique():
            if o not in cache:
                cache[o] = bias.factor(errors, method, pd.Timestamp(o)).factor
        return rows.assign(forecast=rows["forecast"] * rows["origin"].map(cache).astype(float))

    return adjust


def backtest_branch(
    frame: pd.DataFrame,
    meta: BranchMeta,
    first: pd.Timestamp,
    cutoff: pd.Timestamp,
    models: Sequence[ForecastModel],
    baselines_only: bool,
) -> BranchBacktest:
    """Backtest every registered model on the same folds, then select (F3). A problem in one branch never stops
    the others, and a model failing at an origin only costs that model that fold."""
    plan = plan_origins(first, cutoff)
    if plan is None:
        return BranchBacktest([], not_backtested("history too short for a selection and a holdout fold"))
    try:
        errors = run_backtest(frame, meta, models, plan)
    except ValueError as exc:
        text = failures.describe("BACKTEST_FAILED", exc)  # the message and traceback go to the log only
        return BranchBacktest([], not_backtested(f"backtest failed: {text}"), f"backtest skipped: {text}")
    if errors.empty:
        return BranchBacktest([], not_backtested("no fold could be scored"))
    if ensemble.ENABLED:  # step 7b: built from the members' rows already scored (ensemble.py)
        errors = ensemble.add_rows(errors)
    selection = select_model(errors, {**{m.name: m.kind for m in models}, **errors.attrs["kinds"]}, baselines_only)
    return BranchBacktest(summarize(errors, plan), selection, None, plan, errors)


def _has_orders(daily: pd.DataFrame) -> bool:
    return "orders" in daily.columns and bool((daily["orders"] > 0).any())


def evaluation_status(served: list[ForecastBranch]) -> EvaluationStatus:
    tested = sum(1 for b in served if b.backtests)
    return "backtested" if tested == len(served) else "partially_backtested" if tested else "not_backtested"


def provenance(snap: Snapshot, served: list[ForecastBranch]) -> ForecastProvenance:
    """Tenant, snapshot, data window and the POS sources (with data_until) the served branches came from. Each source
    with its OWN data_until: a branch's data_until is the earliest of its sales sources' (F10), so pairing it with
    the branch's first source would misstate that source."""
    by_branch = sales_sources(snap)
    sources = {(s.source_id, s.data_until) for b in served for s in by_branch.get(b.branch_id, [])} | {
        (b.source_id, b.data_until) for b in served if b.source_id and b.branch_id not in by_branch
    }
    vendors = {s.source_id: s.vendor for s in snap.capabilities.sources}
    start, end = snap.window
    return ForecastProvenance(
        tenant_id=snap.tenant_id,
        input_snapshot_id=snap.snapshot_id,
        data_window=Period(start=start, end=end),
        sources=[
            ForecastSource(source_id=s, vendor=vendors.get(s), data_until=du)
            for s, du in sorted(sources, key=lambda x: (x[0], x[1] or date.min))
        ],
    )


@dataclass
class ServedBranches:
    """Per served branch, what the post-forecast steps share (step 9 hourly, step 11 explanations): its points and
    its usable history up to its cutoff, computed once."""

    frames: dict[str, pd.DataFrame]
    metas: dict[str, BranchMeta]
    branches: list[ForecastBranch]
    points: dict[str, list[ForecastPoint]]
    _usable: dict[str, pd.Series] = field(default_factory=dict)

    def meta(self, branch_id: str) -> BranchMeta:
        return self.metas.get(branch_id, BranchMeta())

    def usable(self, b: ForecastBranch) -> pd.Series:
        if b.branch_id not in self._usable:
            cutoff = pd.Timestamp(b.training_cutoff)
            self._usable[b.branch_id] = pooled.usable_at(self.frames[b.branch_id], self.meta(b.branch_id), cutoff)
        return self._usable[b.branch_id]


def hourly_split(ctx: RunContext, served: ServedBranches) -> tuple[pd.DataFrame, list[str]]:
    """Step 9: every served branch's daily points split by hour (hourly.py), and what could not be split. Shares
    come from the branch's usable days only (never partial, missing or flagged days)."""
    h = ctx.marts.branch_hourly
    if h.empty or "hour" not in h.columns or h["hour"].isna().all():
        return pd.DataFrame(columns=hourly.COLUMNS), ["hourly split not available: the data has no sale times"]
    by_branch = dict(tuple(h.groupby(h["branch_id"].astype(str))))
    out, notes = [], []
    for b in served.branches:
        daily = pd.Series({pd.Timestamp(p.date): p.point for p in served.points.get(b.branch_id, [])})
        if daily.empty or b.branch_id not in by_branch:
            continue
        hist = by_branch[b.branch_id]
        hist = pd.DataFrame({"date": pd.to_datetime(hist["business_date"]), "hour": hist["hour"],
                             "value": hist["net_sales"]})  # fmt: skip
        meta = served.meta(b.branch_id)
        cutoff = pd.Timestamp(b.training_cutoff)
        hist = hist[hist["date"].isin(served.usable(b).index)]
        start = hist["date"].min() if len(hist) else cutoff
        cal = features_for(meta, start, daily.index.max(), as_of=cutoff.date())
        rows, reasons = hourly.split(daily, hist, cutoff, segment(cal) if cal is not None else None)
        out.append(rows.assign(branch_id=b.branch_id))
        notes += [f"branch {b.branch_id}: {r}" for r in reasons]
    frame = pd.concat(out, ignore_index=True)[hourly.COLUMNS] if out else pd.DataFrame(columns=hourly.COLUMNS)
    return frame, notes


def tenant_present(snap: Snapshot, metas: Mapping[str, BranchMeta]) -> date | None:
    """data_checks.tenant_until over the snapshot's sales lines: each branch's last line, capped at its source's
    data_until and at the day after the snapshot was taken."""
    lines = snap.tables["sales-lines"]
    last = pd.to_datetime(lines["business_date"]).groupby(lines["branch_id"].astype(str)).max().dropna()
    cap = snap.created_at.date() + timedelta(days=1)
    return tenant_until({str(b): t.date() for b, t in last.items()}, metas, cap)


class ForecastEngine(Engine):
    name = "forecast"
    version = (
        "0.16.1"  # 0.16.0: BE_FORECAST_CALENDAR gates the pooled model too (pre-launch 3, B); 0.16.1: a weekday that
    )
    # is always empty is a suspected closure where the source confirms its days too; not merged
    depends_on = ("metrics",)
    optional_deps = ()
    requires = ("sales",)
    packages = ("statsmodels", "lightgbm", "sklearn")  # the ml extra; candidates import them lazily
    result_kind = "forecasts"
    evaluated_models: tuple[ForecastModel, ...] = tuple(CANDIDATES.values())  # all go through one backtest
    # step 7: the pooled model joins every branch's candidates (BE_FORECAST_POOLED_LGBM); step 7b: the foundation
    # models (BE_FORECAST_FOUNDATION, needs the foundation extra)
    use_pool: bool = pooled.ENABLED
    use_foundation: bool = foundation.ENABLED
    use_blend: bool = blend.ENABLED  # round 1 (C): pooled x foundation 50/50 (BE_FORECAST_BLEND)
    use_orders_aov: bool = decompose.ENABLED  # step 5a: the orders x AOV candidate (BE_FORECAST_ORDERS_AOV)
    use_cold_start: bool = cold_start.ENABLED  # step 8: young branches (BE_FORECAST_COLD_START)
    use_hourly: bool = hourly.ENABLED  # step 9: hourly split, in-process only (BE_FORECAST_HOURLY)
    use_accuracy: bool = accuracy.ENABLED  # step 10: score past published forecasts (BE_FORECAST_ACCURACY)
    use_explain: bool = explain.ENABLED  # step 11: explanation per branch, in-process only (BE_FORECAST_EXPLAIN)
    targets: tuple[str, ...] = targets.ENABLED_TARGETS  # step 5b / C-002: net_sales [, orders [, aov]]

    def forecast_branch(
        self,
        ctx: RunContext,
        branch_id: str,
        meta: BranchMeta,
        pools: Sequence[PooledLightGBM | FoundationForecasts] = (),  # OrdersTimesAOV is a PooledLightGBM
        pool_until: pd.Timestamp | None = None,
        cold: ColdStart | None = None,
        target: str = TARGET,
        frame: pd.DataFrame | None = None,
    ) -> tuple[ForecastBranch, list[ForecastPoint], list[str]]:
        """data checks -> served model forecast (+ declared closures) -> backtest, for one branch. Each pool (the
        pooled model, the foundation models: models fitted once per origin over all branches) adds one candidate;
        pool_until: see pooled.model_for. cold: the tenant's branches for a short-history branch's cold start
        (step 8, BE_FORECAST_COLD_START)."""
        m = ctx.marts
        window_end = ctx.snapshot.window[1]
        if frame is None:  # the run passes the frame it already built for the pools
            frame = branch_frame(m.branch_daily, m.sales, branch_id, target, meta)
        check = safe_check_branch(frame, window_end, meta, branch_id)
        # the last day the model learns from; a branch whose data lags the snapshot is forecast from there,
        # so horizon 1 is the first day it has not seen (never trailing days filled in from earlier weeks)
        trained = trained_cutoff(check.day_class, window_end)
        cutoff = pd.Timestamp(trained)
        base: dict[str, Any] = dict(
            branch_id=branch_id,
            source_id=meta.source_id,
            data_until=meta.data_until,
            observed_until=meta.observed_until,
            training_cutoff=trained,
            checks=check.checks,
            reasons=check.reasons,
        )
        warnings = [f"branch {branch_id}: {w}" for w in check.warnings]
        if check.status == "excluded":
            warnings += [f"branch {branch_id} not forecast: {r}" for r in check.reasons]
            return ForecastBranch(status="excluded", **base), [], warnings
        if trained < window_end:
            warnings.append(
                f"branch {branch_id}: last known day {trained} is before the snapshot end "
                f"{window_end}; forecast starts the day after {trained}"
            )

        first = check.day_class.index.min()
        models = tuple(self.evaluated_models)
        models += tuple(p.model_for(branch_id, pool_until) for p in pools)
        bt = backtest_branch(frame, meta, first, cutoff, models, baselines_only=check.status == "short_history")
        selection = bt.selection
        if bt.warning:
            warnings.append(f"branch {branch_id}: {bt.warning}")
        usable, closed = check.usable(frame), sorted(meta.closed_weekdays)
        by_name = {m.name: m for m in models}
        if selection.served == ensemble.NAME and bt.errors is not None:
            by_name[ensemble.NAME] = ensemble.model(bt.errors, by_name)
        model = CANDIDATES.get(selection.served) or by_name.get(selection.served, REFERENCE_MODEL)
        calendar = features_for(meta, first, cutoff + pd.Timedelta(days=HORIZON_DAYS), as_of=None)
        try:
            raw = model.forecast(usable, closed, cutoff, HORIZON_DAYS, calendar)
        except ModelError as exc:  # the selected model cannot fit today's history: the reference is served
            why = "has too little regular history" if isinstance(exc, InsufficientHistory) else "failed"
            text = failures.describe("MODEL_FIT_FAILED", exc, f"branch_id={branch_id} model={model.name}")
            warnings.append(
                f"branch {branch_id}: {model.name} {why} on the live history ({text}); seasonal naive served"
            )
            selection = selection.model_copy(
                update=dict(
                    decision="live_fit_failed",
                    served=REFERENCE_MODEL.name,
                    reason=f"{selection.reason}; {model.name} {why} on the live history: {text}",
                )
            )
            model, raw = REFERENCE_MODEL, REFERENCE_MODEL.forecast(usable, closed, cutoff, HORIZON_DAYS)
        cold_raw = None
        if cold is not None and check.status == "short_history":  # step 8: served only where the tenant gate passes
            cold_raw, why = cold.for_branch(branch_id, usable, cutoff, closed, HORIZON_DAYS)
            update: dict[str, Any] = dict(reason=f"{selection.reason}; {why}")
            if cold_raw is not None:
                model, raw, update["served"] = cold_start.model(cold_raw), cold_raw, cold_start.NAME
            selection = selection.model_copy(update=update)
        adjust = None
        if bias.ENABLED and bt.errors is not None and cold_raw is None:  # one factor per branch (served model)
            correction = bias.factor(bt.errors, model.name, cutoff)
            raw = bias.apply(raw, correction)
            selection = selection.model_copy(update=dict(reason=f"{selection.reason}; {correction.describe()}"))
            if conformal.SERVED and not thief.ENABLED:  # round 2 (B): calibrate on the served (corrected) points;
                adjust = _bias_adjust(bt.errors, model.name)  # with THIEF the served points differ again: not used
        if thief.ENABLED and bt.errors is not None and cold_raw is None:  # round 2 (A): weekly reconciliation
            rec = thief.fit(bt.errors, model.name, usable)
            raw = thief.apply(raw, rec, usable, cutoff)
            selection = selection.model_copy(update=dict(reason=f"{selection.reason}; {rec.describe()}"))
        forecast = apply_declared_closures(raw, meta, as_of=None)
        quantiles: dict[int, float]
        if cold_raw is not None:
            intervals, quantiles = no_intervals("cold start: too little history to calibrate intervals"), {}
        elif bt.plan is not None and bt.errors is not None:  # F4: calibrate the model actually served
            intervals, quantiles = calibrate(frame, meta, model, bt.plan, first, bt.errors, cutoff, adjust)
        else:
            intervals, quantiles = no_intervals(f"no backtest: {selection.reason}"), {}
        branch = ForecastBranch(
            status=check.status,
            model=model.name,
            model_version=f"{model.name}@{self.version}",
            training_data_hash=history_hash(frame, check.day_class, trained),
            backtests=bt.scores,
            selection=selection,
            intervals=intervals,
            **base,
        )
        points = forecast_points(
            branch_id,
            forecast,
            meta.closed_weekdays,
            quantiles,
            target,
            closed_dates=frozenset(meta.closed_dates(None)),
            suspected_weekdays=frozenset(check.checks.possibly_closed_weekdays),
            declared_hours=meta.has_declared_hours,
            calendar=day_flags(meta, forecast.index.min(), forecast.index.max()) if len(forecast) else None,
        )
        return branch, points, warnings

    def safe_forecast_branch(
        self,
        ctx: RunContext,
        branch_id: str,
        meta: BranchMeta,
        pools: Sequence[Any],
        cold: ColdStart | None,
        target: str,
        frame: pd.DataFrame,
    ) -> tuple[ForecastBranch, list[ForecastPoint], list[str]]:
        """forecast_branch, where an unexpected error in one branch excludes that branch with the reason and the run
        goes on (a model's own failure is already handled inside: a failed candidate). Serial and parallel alike."""
        try:
            return self.forecast_branch(ctx, branch_id, meta, pools, cold=cold, target=target, frame=frame)
        except Exception as exc:  # noqa: BLE001 (reported on the branch; every branch failing fails the engine)
            why = f"{FAILED}: {failures.describe('BRANCH_FORECAST_FAILED', exc, f'branch_id={branch_id}')}"
            window_end = ctx.snapshot.window[1]
            check = safe_check_branch(frame, window_end, meta, branch_id)
            branch = ForecastBranch(
                status="excluded",
                branch_id=branch_id,
                source_id=meta.source_id,
                data_until=meta.data_until,
                observed_until=meta.observed_until,
                training_cutoff=trained_cutoff(check.day_class, window_end),
                checks=check.checks,
                reasons=[*check.reasons, why],
            )
            return branch, [], [f"branch {branch_id} not forecast: {why}"]

    def run(self, ctx: RunContext) -> EngineOutput:
        with failures.run_context(ctx.snapshot.tenant_id, ctx.run_id):  # the log lines of a failure name the run
            return self._run(ctx)

    def _run(self, ctx: RunContext) -> EngineOutput:
        # No ML = nothing published (ADR-0002): check every package up front, since a tenant whose branches only
        # reach the baselines would otherwise never import one and publish baseline forecasts from a broken image.
        for package in self.packages:
            with requires_package(package):
                import_module(package)
        snap = ctx.snapshot
        metas = branch_meta(snap)
        warnings: list[str] = completeness_notes(snap)
        if schedules.ENABLED:  # Task 11 (C-017), off by default: declared schedules become dated closures
            metas, notes = schedules.apply(metas, snap, HORIZON_DAYS)
            warnings += notes
        self._loaded: dict[str, Any] = {}  # foundation predictors loaded in this run, shared by its targets
        ids = sorted(ctx.marts.branch_daily["branch_id"].astype(str).unique())
        if (present := tenant_present(snap, metas)) is not None:  # F7's reference, the same for every branch
            metas = {b: replace(metas.get(b, BranchMeta()), tenant_until=present) for b in sorted({*metas, *ids})}
        frames, branches, points, notes = self._forecast_target(ctx, TARGET, ids, metas)
        warnings += notes
        live = None
        if self.use_accuracy:
            scored: list[str] = []
            try:  # F6: scoring past forecasts never fails the forecast itself (the read was already guarded)
                live = self.live_accuracy(ctx, frames, metas, scored)
                warnings += scored
            except Exception as exc:  # noqa: BLE001 (reported in the run's warnings; partial notes dropped)
                warnings.append(f"live accuracy: not scored ({failures.describe('LIVE_ACCURACY_FAILED', exc)})")
        if not points:
            return EngineOutput(
                status="skipped", warnings=["no branch has enough recent history to forecast", *warnings]
            )
        served = [b for b in branches if b.status != "excluded"]
        hourly_out = None
        by_branch: dict[str, list[ForecastPoint]] = {}
        for p in points:
            by_branch.setdefault(p.branch_id, []).append(p)
        shared = ServedBranches(frames, metas, served, by_branch)
        if self.use_hourly:  # step 9: in-process only (C-004 pending), so the published result is unchanged
            hourly_out, notes = hourly_split(ctx, shared)
            warnings += notes
        others: list[tuple[str, list[ForecastBranch], list[ForecastPoint], list[str]]] = []
        target_warnings: list[str] = []
        if len(self.targets) > 1:  # step 5b / C-002: one ForecastResult per target
            try:  # F5: the finished net_sales forecast is published whatever happens to an optional target
                others, target_warnings = self._other_targets(ctx, ids, metas, branches, points)
            except Exception as exc:  # noqa: BLE001 (reported in the run's warnings; net_sales stands)
                names = " and ".join(t for t in self.targets if t != TARGET)
                target_warnings = [f"targets {names} not published: {failures.describe('TARGET_FAILED', exc)}"]
        origin, label = validation_label(snap.capabilities.data_origin)
        extra: list[tuple[str, dict[str, Any]]] = []
        for name, t_branches, t_points, t_notes in others:
            try:  # F5: one target's result that cannot be built drops that target only
                extra.append((self.result_kind, self._result(ctx, name, t_branches, t_points, [label, *t_notes])))
            except Exception as exc:  # noqa: BLE001 (reported in the run's warnings)
                target_warnings.append(f"target {name} not published: {failures.describe('TARGET_FAILED', exc)}")
        warnings = [label, *warnings, *target_warnings]
        published = self._result(ctx, TARGET, branches, points, warnings)
        frame_out = pd.DataFrame([p.model_dump() for p in points])
        data: dict[str, Any] = {"daily": frame_out, "branches": branches}
        if hourly_out is not None:
            data["hourly"] = hourly_out
        if promotions.ENABLED:  # Task 10 (C-018), off by default: inputs only, in-process, nothing published
            promo, notes = promotions.horizon_inputs(snap, points)
            warnings += notes
            if promo is not None:
                data["promotions"] = promo
        signals: list[Signal] = []
        if live is not None:
            summary, signals, alerts, read, checked = live
            data["accuracy"], data["drift_checked"] = summary, checked
            try:  # live accuracy never fails the forecast (C-005 result built here)
                extra.append((accuracy.RESULT_KIND, self._accuracy_result(ctx, summary, alerts, read, origin, label)))
            except Exception as exc:  # noqa: BLE001
                text = failures.describe("LIVE_ACCURACY_FAILED", exc)
                warnings.append(f"live accuracy: accuracy result not built ({text})")
        if self.use_explain:  # step 11: C-007 pending, so the published result is unchanged
            data["explanations"] = [
                explain.explain_branch(
                    b,
                    shared.points.get(b.branch_id, []),
                    shared.usable(b),
                    shared.meta(b.branch_id),
                    data.get("accuracy"),
                    applied=explain.applies_calendar(b.model or ""),
                )
                for b in served
            ]
        return EngineOutput(data=data, result=published, warnings=warnings, signals=signals, extra_results=extra)

    def _forecast_target(
        self, ctx: RunContext, target: str, ids: list[str], metas: dict[str, BranchMeta]
    ) -> tuple[dict[str, pd.DataFrame], list[ForecastBranch], list[ForecastPoint], list[str]]:
        """Every branch's forecast of one target: its frames, branches, points and warnings. The pools (pooled and
        foundation models) are fitted on this target's values; orders x AOV and cold start serve net_sales only."""
        m = ctx.marts
        warnings: list[str] = []
        frames = {b: branch_frame(m.branch_daily, m.sales, b, target, metas.get(b, BranchMeta())) for b in ids}
        pools: list[Any] = [PooledLightGBM(frames, metas)] if self.use_pool else []
        if self.use_foundation or self.use_blend:
            if foundation.available():  # F3: also False on a broken install, with the reason below
                # one load per model and run: a second target reuses the weights the first one loaded
                members = [FoundationForecasts(name, frames, metas, cache=self._loaded) for name in foundation.MODELS]
                pools += members if self.use_foundation else []
                if self.use_blend and self.use_pool:
                    pools.append(BlendForecasts(pools[0], members))
                elif self.use_blend:
                    warnings.append("blend switched on but the pooled model is off: not used")
            else:
                on = [n for n, used in (("BE_FORECAST_FOUNDATION", self.use_foundation),
                                        ("BE_FORECAST_BLEND", self.use_blend)) if used]  # fmt: skip
                # the reason; the fallback only when a test forces available() off with the extra installed
                why = foundation.unavailable_reason() or "the foundation extra is not installed"
                warnings.append(f"{' and '.join(on)} on but the foundation models cannot be used ({why}): not used")
        if self.use_orders_aov and target == TARGET:
            daily = m.branch_daily
            if _has_orders(daily):
                orders = {b: branch_frame(daily, m.sales, b, "orders", metas.get(b, BranchMeta())) for b in ids}
                pools.append(OrdersTimesAOV(orders, frames, metas))
            else:
                warnings.append("orders x AOV switched on but the data has no orders: not used")
        cold = ColdStart(frames, metas) if self.use_cold_start and target == TARGET else None
        branches, points, notes = self._forecast_branches(ctx, ids, metas, pools, cold, target, frames)
        return frames, branches, points, warnings + notes

    def _forecast_branches(
        self,
        ctx: RunContext,
        ids: list[str],
        metas: dict[str, BranchMeta],
        pools: Sequence[Any],
        cold: ColdStart | None = None,
        target: str = TARGET,
        frames: dict[str, pd.DataFrame] | None = None,
    ) -> tuple[list[ForecastBranch], list[ForecastPoint], list[str]]:
        """forecast_branch for every branch. A foundation model that fails to load or forecast part way through is
        a failed candidate for EVERY branch: the branches are forecast once more without it (it then raises at
        once), so no branch serves a model the run reports as not used, whatever the branch order."""
        members = [p for p in pools if isinstance(p, FoundationForecasts)]
        members += [m for p in pools if isinstance(p, BlendForecasts) for m in p.members if m not in members]

        if frames is None:
            daily, sales = ctx.marts.branch_daily, ctx.marts.sales
            frames = {b: branch_frame(daily, sales, b, target, metas.get(b, BranchMeta())) for b in ids}

        def one(branch_id: str) -> tuple[ForecastBranch, list[ForecastPoint], list[str]]:
            meta = metas.get(branch_id, BranchMeta())
            return self.safe_forecast_branch(ctx, branch_id, meta, pools, cold, target, frames[branch_id])

        failed_before = {m.name for m in members if m.error}  # e.g. failed on an earlier target: raises at once
        results, first_failure = [], None
        workers = parallel.workers_for(len(ids))
        if workers > 1 and parallel.model_names(self) is not None and parallel.picklable(pools, cold, frames, metas):
            # BE_FORECAST_WORKERS: the same branches, points and warnings as the loop below (parallel.py)
            results = parallel.forecast_branches(self, ctx, ids, metas, pools, cold, target, frames, workers)
            seen = set(failed_before)
            while new := {m.name for m in members if m.error} - seen:
                # failed while redoing a branch here: every branch again without it, in the workers again (F4: this
                # pass ran serially, so a large tenant ran twice, the second time on one core). The failure travels
                # with the pools (FoundationForecasts.__getstate__ keeps `error`), so it raises at once there. A
                # failure first seen in this pass gets one more pass; failures never clear, so this ends.
                seen |= new
                results = parallel.forecast_branches(self, ctx, ids, metas, pools, cold, target, frames, workers)
        else:
            for i, branch_id in enumerate(ids):
                results.append(one(branch_id))
                if first_failure is None and any(m.error and m.name not in failed_before for m in members):
                    first_failure = i
        if first_failure is not None:  # the branches up to the failure may have used the model: forecast them again
            results[: first_failure + 1] = [one(b) for b in ids[: first_failure + 1]]
        failed = [r[0] for r in results if any(x.startswith(FAILED) for x in r[0].reasons)]
        if failed and all(r[0].status == "excluded" for r in results):
            raise AllBranchesFailed(  # the reasons are codes only, so the message is safe to show (orchestrator)
                f"every branch failed to forecast; first: {failed[0].branch_id}: {failed[0].reasons[-1]}"
            )
        branches = [r[0] for r in results]
        points = [p for r in results for p in r[1]]
        notes = [n for r in results for n in r[2]]
        # said once per model, by name
        notes += [f"{m.error}; {m.name} not used in this run" for m in members if m.error]
        return branches, points, notes

    def _other_targets(
        self,
        ctx: RunContext,
        ids: list[str],
        metas: dict[str, BranchMeta],
        sales_branches: list[ForecastBranch],
        sales_points: list[ForecastPoint],
    ) -> tuple[list[tuple[str, list[ForecastBranch], list[ForecastPoint], list[str]]], list[str]]:
        """orders and aov (targets.py) when switched on and the data has order counts; else the reason."""
        if not _has_orders(ctx.marts.branch_daily):
            return [], ["targets orders and aov not published: the data has no order counts"]
        _, o_branches, o_points, o_notes = self._forecast_target(ctx, "orders", ids, metas)
        if not o_points:
            return [], ["target orders not published: no branch has enough order history", *o_notes]
        out = [("orders", o_branches, o_points, [f"orders: {w}" for w in o_notes])]
        if "aov" in self.targets:
            a_branches, a_points = targets.aov(sales_branches, sales_points, o_branches, o_points, self.version)
            if a_points:
                out.append(("aov", a_branches, a_points, []))
        return out, []

    def _result(
        self,
        ctx: RunContext,
        target: str,
        branches: list[ForecastBranch],
        points: list[ForecastPoint],
        warnings: list[str],
    ) -> dict[str, Any]:
        snap = ctx.snapshot
        served = [b for b in branches if b.status != "excluded"]
        origin, label = validation_label(snap.capabilities.data_origin)
        result = ForecastResult(
            run=EngineRun(
                run_id=ctx.run_id,
                tenant_id=snap.tenant_id,
                engine_name=self.name,
                engine_version=self.version,
                input_snapshot_id=snap.snapshot_id,
                warnings=warnings,
            ),
            provenance=provenance(snap, served).model_copy(
                update=dict(
                    config_hash=config_hash(), libraries=library_versions(), calendar_version=calendar_version()
                )
            ),
            forecast_version=f"{self.name}@{self.version}",
            data_origin=origin,
            validation_label=label,
            evaluation_status=evaluation_status(served),  # AOV branches have no backtests: not_backtested
            target=target,
            unit=targets.UNITS[target],
            currency=money_currency(snap.capabilities),
            horizon_days=HORIZON_DAYS,
            branches=branches,
            points=points,
        )
        published = result.model_dump(mode="json")
        published["output_hash"] = output_hash(published)
        return published

    def _accuracy_result(
        self, ctx: RunContext, summary: pd.DataFrame, alerts: list[dict[str, Any]], read: int, origin: str, label: str
    ) -> dict[str, Any]:
        """C-005: the live accuracy as its own result (NaN -> null)."""
        snap = ctx.snapshot
        rows = [] if summary.empty else summary.astype(object).where(summary.notna(), None).to_dict("records")
        scored = next((int(r["n"]) for r in rows if r["branch_id"] == r["horizon_bucket"] == r["segment"] == "all"), 0)
        result = ForecastAccuracyResult(
            run=EngineRun(
                run_id=ctx.run_id,
                tenant_id=snap.tenant_id,
                engine_name=self.name,
                engine_version=self.version,
                input_snapshot_id=snap.snapshot_id,
            ),
            target=TARGET,
            as_of=snap.window[1],
            published_runs=read,
            scored_days=scored,
            summary=[ForecastAccuracyRow(**r) for r in rows],
            alerts=[ForecastDriftAlert(**{k: a[k] for k in ForecastDriftAlert.model_fields}) for a in alerts],
            data_origin=origin,
            validation_label=label,
        )
        return result.model_dump(mode="json")

    def live_accuracy(
        self, ctx: RunContext, frames: dict[str, pd.DataFrame], metas: dict[str, BranchMeta], warnings: list[str]
    ) -> tuple[pd.DataFrame, list[Signal], list[dict[str, Any]], int, set[str]] | None:
        """Step 10: score the net_sales forecasts published in the last accuracy.READ_DAYS days (C-006 read, with
        filters); drift alerts become signals, and the summary and alerts are published as their own result
        (C-005). A read failure is a warning, never a failed forecast. Returns (summary, signals, alerts, results
        read, branches with enough scored days to judge)."""
        reader = ctx.results_reader
        if reader is None:
            warnings.append("live accuracy switched on but no results reader is available: not scored")
            return None
        snap = ctx.snapshot
        as_of = snap.window[1]
        since = as_of - timedelta(days=accuracy.READ_DAYS)
        try:
            past = reader.published_results(self.result_kind, target=TARGET, issued_from=since.isoformat())
        except Exception as exc:  # noqa: BLE001 - the forecast itself must not fail on this read
            warnings.append(f"live accuracy: could not read past forecasts ({type(exc).__name__}): not scored")
            return None
        past = [r for r in past if r.get("target", TARGET) == TARGET]  # a store that ignores the filter
        rows = accuracy.score_published(past, frames, metas, as_of)
        warnings.append(f"live accuracy: {len(rows)} past forecast days scored from {len(past)} published runs")
        alerts = accuracy.drift(rows, as_of)
        signals = [
            Signal(
                type="forecast_drift",
                engine=self.name,
                engine_version=self.version,
                tenant_id=snap.tenant_id,
                scope=Scope(branch_id=a["branch_id"]),
                period=Period(start=as_of - timedelta(days=accuracy.DRIFT_DAYS - 1), end=as_of),
                metric=a["metric"],
                observed=a["observed"],
                expected=a["expected"],
                severity="medium",
                details={"i18n_key": a["i18n_key"], "params": a["params"]},
                input_snapshot_id=snap.snapshot_id,
            )
            for a in alerts
        ]
        summary = accuracy.summarize(rows) if len(rows) else pd.DataFrame()
        return summary, signals, alerts, len(past), accuracy.judged(rows, as_of)
