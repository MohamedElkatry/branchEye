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

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from importlib import import_module
from typing import Any, Final, Literal

import pandas as pd

from contracts.common import Period
from contracts.data import money_currency
from contracts.results import (
    EngineRun,
    ForecastBacktest,
    ForecastBranch,
    ForecastPoint,
    ForecastProvenance,
    ForecastResult,
    ForecastSelection,
    ForecastSource,
)
from data.snapshot import Snapshot
from engines.base import Engine, EngineOutput, RunContext, requires_package
from engines.forecast.backtest import HORIZON_DAYS, BacktestPlan, plan_origins, run_backtest, summarize
from engines.forecast.calendar_features import features_for
from engines.forecast.closures import BranchMeta, apply_declared_closures, branch_meta
from engines.forecast.data_checks import branch_frame, check_branch, history_hash, trained_cutoff
from engines.forecast.baselines import InsufficientHistory, ModelError
from engines.forecast.models import CANDIDATES, SERVED_MODEL, ForecastModel
from engines.forecast import bias, decompose, ensemble, foundation, pooled
from engines.forecast.decompose import OrdersTimesAOV
from engines.forecast.foundation import FoundationForecasts
from engines.forecast.pooled import PooledLightGBM
from engines.forecast.intervals import LEVEL as INTERVAL_LEVEL
from engines.forecast.intervals import calibrate, no_intervals
from engines.forecast.selection import not_backtested, select_model
from engines.forecast.versioning import config_hash, library_versions, output_hash, validation_label

REFERENCE_MODEL = SERVED_MODEL  # seasonal naive: the reference every selected model must beat

TARGET: Final[Literal["net_sales"]] = "net_sales"
EvaluationStatus = Literal["not_backtested", "partially_backtested", "backtested"]


def forecast_points(
    branch_id: str, forecast: pd.DataFrame, closed_weekdays: frozenset[int], quantiles: dict[int, float] | None = None
) -> list[ForecastPoint]:
    """Contract points (horizon 1 = the first forecast day). Seasonal naive is traced to a history day; any other
    served model's points have method "model" (branch.model names it), or the declared-closure method.
    lower / upper only with accepted F4 quantiles (one per horizon)."""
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
            src, val = None, None
        out.append(
            ForecastPoint(
                branch_id=branch_id,
                date=d.date(),
                horizon_days=h,
                target=TARGET,
                point=point,
                method=method,
                source_date=None if pd.isna(src) else src,
                source_value=None if pd.isna(val) else round(float(val), 2),
                **bounds,
            )
        )
    return out


@dataclass
class BranchBacktest:
    scores: list[ForecastBacktest]
    selection: ForecastSelection
    warning: str | None = None
    plan: BacktestPlan | None = None
    errors: pd.DataFrame | None = None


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
        return BranchBacktest([], not_backtested(f"backtest failed: {exc}"), f"backtest skipped: {exc}")
    if errors.empty:
        return BranchBacktest([], not_backtested("no fold could be scored"))
    if ensemble.ENABLED:  # step 7b: built from the members' rows already scored (ensemble.py)
        errors = ensemble.add_rows(errors)
    selection = select_model(errors, {**{m.name: m.kind for m in models}, **errors.attrs["kinds"]}, baselines_only)
    return BranchBacktest(summarize(errors, plan), selection, None, plan, errors)


def evaluation_status(served: list[ForecastBranch]) -> EvaluationStatus:
    tested = sum(1 for b in served if b.backtests)
    return "backtested" if tested == len(served) else "partially_backtested" if tested else "not_backtested"


def provenance(snap: Snapshot, served: list[ForecastBranch]) -> ForecastProvenance:
    """Tenant, snapshot, data window and the POS sources (with data_until) the served branches came from."""
    sources = {(b.source_id, b.data_until) for b in served if b.source_id}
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


class ForecastEngine(Engine):
    name = "forecast"
    version = "0.12.0"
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
    use_orders_aov: bool = decompose.ENABLED  # step 5a: the orders x AOV candidate (BE_FORECAST_ORDERS_AOV)

    def forecast_branch(
        self,
        ctx: RunContext,
        branch_id: str,
        meta: BranchMeta,
        pools: Sequence[PooledLightGBM | FoundationForecasts] = (),  # OrdersTimesAOV is a PooledLightGBM
        pool_until: pd.Timestamp | None = None,
    ) -> tuple[ForecastBranch, list[ForecastPoint], list[str]]:
        """data checks -> served model forecast (+ declared closures) -> backtest, for one branch. Each pool (the
        pooled model, the foundation models: models fitted once per origin over all branches) adds one candidate;
        pool_until: see pooled.model_for."""
        m = ctx.marts
        window_end = ctx.snapshot.window[1]
        frame = branch_frame(m.branch_daily, m.sales, branch_id, TARGET, meta)
        check = check_branch(frame, window_end, meta)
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
            warnings.append(
                f"branch {branch_id}: {model.name} {why} on the live history ({exc}); seasonal naive served"
            )
            selection = selection.model_copy(
                update=dict(
                    decision="live_fit_failed",
                    served=REFERENCE_MODEL.name,
                    reason=f"{selection.reason}; {model.name} {why} on the live history: {exc}",
                )
            )
            model, raw = REFERENCE_MODEL, REFERENCE_MODEL.forecast(usable, closed, cutoff, HORIZON_DAYS)
        if bias.ENABLED and bt.errors is not None:  # one factor per branch from its served model's past residuals
            correction = bias.factor(bt.errors, model.name, cutoff)
            raw = bias.apply(raw, correction)
            selection = selection.model_copy(update=dict(reason=f"{selection.reason}; {correction.describe()}"))
        forecast = apply_declared_closures(raw, meta, as_of=None)
        if bt.plan is not None and bt.errors is not None:  # F4: calibrate the model actually served
            intervals, quantiles = calibrate(frame, meta, model, bt.plan, first, bt.errors)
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
        return branch, forecast_points(branch_id, forecast, meta.closed_weekdays, quantiles), warnings

    def run(self, ctx: RunContext) -> EngineOutput:
        # No ML = nothing published (ADR-0002): check every package up front, since a tenant whose branches only
        # reach the baselines would otherwise never import one and publish baseline forecasts from a broken image.
        for package in self.packages:
            with requires_package(package):
                import_module(package)
        snap = ctx.snapshot
        metas = branch_meta(snap)
        branches: list[ForecastBranch] = []
        points: list[ForecastPoint] = []
        warnings: list[str] = []
        ids = sorted(ctx.marts.branch_daily["branch_id"].astype(str).unique())
        m = ctx.marts
        frames = {b: branch_frame(m.branch_daily, m.sales, b, TARGET, metas.get(b, BranchMeta())) for b in ids}
        pools: list[PooledLightGBM | FoundationForecasts] = [PooledLightGBM(frames, metas)] if self.use_pool else []
        if self.use_foundation:
            if foundation.available():
                pools += [FoundationForecasts(name, frames, metas) for name in foundation.MODELS]
            else:
                warnings.append("foundation models switched on but the foundation extra is not installed: not used")
        if self.use_orders_aov:
            daily = m.branch_daily
            if "orders" in daily.columns and (daily["orders"] > 0).any():
                orders = {b: branch_frame(daily, m.sales, b, "orders", metas.get(b, BranchMeta())) for b in ids}
                pools.append(OrdersTimesAOV(orders, frames, metas))
            else:
                warnings.append("orders x AOV switched on but the data has no orders: not used")
        for branch_id in ids:
            branch, pts, notes = self.forecast_branch(ctx, branch_id, metas.get(branch_id, BranchMeta()), pools)
            branches.append(branch)
            points += pts
            warnings += notes

        if not points:
            return EngineOutput(
                status="skipped", warnings=["no branch has enough recent history to forecast", *warnings]
            )
        served = [b for b in branches if b.status != "excluded"]
        origin, label = validation_label(snap.capabilities.data_origin)
        warnings = [label, *warnings]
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
                update=dict(config_hash=config_hash(), libraries=library_versions())
            ),
            forecast_version=f"{self.name}@{self.version}",
            data_origin=origin,
            validation_label=label,
            evaluation_status=evaluation_status(served),
            target=TARGET,
            currency=money_currency(snap.capabilities),
            horizon_days=HORIZON_DAYS,
            branches=branches,
            points=points,
        )
        published = result.model_dump(mode="json")
        published["output_hash"] = output_hash(published)
        frame_out = pd.DataFrame([p.model_dump() for p in points])
        return EngineOutput(data={"daily": frame_out, "branches": branches}, result=published, warnings=warnings)
