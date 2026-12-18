"""Rolling-origin backtest (F1): expanding window, weekly origins, horizons 1..H, WAPE and MASE per horizon.

    |---------- training (expanding) ----------| origin |-- forecast 1..H --|        | holdout ... |
    selection origins: their whole forecast window ends BEFORE the holdout starts
    holdout origins:   forecast windows inside the last `holdout_days` (3, 5 or 6 folds); never rank the candidates

No look-ahead, by construction:
  - at each origin the day classes are recomputed from data up to that origin only,
  - closures count only if they were declared by the origin (point in time); the actuals use every closure,
  - the forecaster receives only usable values at or before the origin,
  - forecasts dated at or before the origin, or a selection window reaching the holdout, are rejected,
  - the calendar (step 4) is the one known at the origin: a moon-sighting override announced later is not used.
Actuals are scored only on usable days (normal days and genuine zeros). The horizon of a forecast day is its
distance in days from the origin. Each scored day carries its `segment` (eid / ramadan / holiday_week / normal, from
the calendar as finally known; "normal" without a calendar) so each kind of day can be scored separately.
An origin with fewer than MIN_OBSERVED_DAYS usable days is skipped (an early gap would leave nothing to learn);
the fold counts reported are the folds actually scored.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass

import pandas as pd

from contracts.results import ForecastBacktest, ForecastHorizonScore
from engines.forecast.baselines import InsufficientHistory, ModelError
from engines.forecast.calendar_features import features_for, segment
from engines.forecast.closures import BranchMeta, apply_declared_closures
from engines.forecast.data_checks import MIN_OBSERVED_DAYS, USABLE, classify_days, usable_values
from engines.forecast.metrics import mase, mase_scale, wape
from engines.forecast.models import ForecastModel

HORIZON_DAYS = 14
ORIGIN_STEP_DAYS = 7
MIN_TRAIN_DAYS = 56
HOLDOUT_DAYS = 28  # the smallest holdout: 3 weekly folds of 14 days
HOLDOUT_FOLDS = (6, 5)  # tried first, largest first, when the history allows (Mohamed, 17 Dec 2026)
MIN_SELECTION_FOR_LONG_HOLDOUT = 8  # a bigger holdout never leaves fewer selection folds than this (4 above
# MIN_SHARED_FOLDS, so skipped folds on a young branch don't force seasonal naive; 0.7.8 code review)


@dataclass(frozen=True)
class BacktestPlan:
    selection_origins: tuple[pd.Timestamp, ...]
    holdout_origins: tuple[pd.Timestamp, ...]
    holdout_start: pd.Timestamp
    horizon: int


def plan_origins(
    first: pd.Timestamp,
    last: pd.Timestamp,
    horizon: int = HORIZON_DAYS,
    step: int = ORIGIN_STEP_DAYS,
    min_train_days: int = MIN_TRAIN_DAYS,
    holdout_days: int | None = None,
) -> BacktestPlan | None:
    """Weekly origins. None when the history is too short for at least one selection and one holdout fold.

    Without `holdout_days`, the holdout holds HOLDOUT_FOLDS folds (6, else 5) when at least
    MIN_SELECTION_FOR_LONG_HOLDOUT selection folds remain before it; otherwise 3 folds (HOLDOUT_DAYS at the default
    horizon and step), as before.
    """
    first, last = pd.Timestamp(first), pd.Timestamp(last)
    if holdout_days is not None:
        return _plan(first, last, horizon, step, min_train_days, holdout_days)
    for folds in HOLDOUT_FOLDS:
        plan = _plan(first, last, horizon, step, min_train_days, horizon + step * (folds - 1))
        if plan is not None and len(plan.selection_origins) >= MIN_SELECTION_FOR_LONG_HOLDOUT:
            return plan
    return _plan(first, last, horizon, step, min_train_days, horizon + step * 2)


def _plan(
    first: pd.Timestamp, last: pd.Timestamp, horizon: int, step: int, min_train_days: int, holdout_days: int
) -> BacktestPlan | None:
    holdout_start = last - pd.Timedelta(days=holdout_days - 1)
    earliest = first + pd.Timedelta(days=min_train_days - 1)
    latest_selection = holdout_start - pd.Timedelta(days=horizon + 1)  # window ends the day before holdout
    selection = []
    o = latest_selection
    while o >= earliest:
        selection.append(o)
        o -= pd.Timedelta(days=step)
    holdout = []
    o = holdout_start - pd.Timedelta(days=1)
    while o + pd.Timedelta(days=horizon) <= last:
        holdout.append(o)
        o += pd.Timedelta(days=step)
    if not selection or not holdout:
        return None
    return BacktestPlan(tuple(sorted(selection)), tuple(holdout), holdout_start, horizon)


def run_backtest(
    frame: pd.DataFrame, meta: BranchMeta, models: Sequence[ForecastModel], plan: BacktestPlan
) -> pd.DataFrame:
    """One row per (model, split, origin, forecast day): actual, forecast, absolute error, MASE scale. Every
    model goes through exactly the same folds, closures and scoring."""
    for o in plan.selection_origins:
        if o + pd.Timedelta(days=plan.horizon) >= plan.holdout_start:
            raise AssertionError(f"selection origin {o.date()} reaches into the holdout")
    return score_origins(
        frame, meta, models, (("selection", plan.selection_origins), ("holdout", plan.holdout_origins)), plan.horizon
    )


def score_origins(
    frame: pd.DataFrame,
    meta: BranchMeta,
    models: Sequence[ForecastModel],
    splits: Sequence[tuple[str, Sequence[pd.Timestamp]]],
    horizon: int,
) -> pd.DataFrame:
    """The leak-free scoring loop shared by the backtest (selection / holdout) and the interval calibration
    folds (F4): per origin, only data and closures known at that origin go in; usable actual days are scored."""
    all_origins = [o for _, origins in splits for o in origins]
    if not all_origins:
        return _empty_errors(models)
    end = max(all_origins) + pd.Timedelta(days=horizon)
    actual_class = classify_days(frame, end.date(), meta)  # the truth: every closure counts
    actual = frame["value"].reindex(actual_class.index).fillna(0.0)  # genuine zeros have no lines
    closed = sorted(meta.closed_weekdays)
    first = frame.index.min()
    final = features_for(meta, first, end, as_of=None)
    segments = segment(final) if final is not None else pd.Series(dtype=object)
    rows = []
    failed: list[tuple[str, str, pd.Timestamp]] = []
    for split, origins in splits:
        for origin in origins:
            known = frame[frame.index <= origin]  # nothing after the origin goes in
            cls = classify_days(known, origin.date(), meta, as_of=origin.date())
            trusted = usable_values(known, cls)
            if len(trusted) < MIN_OBSERVED_DAYS:
                continue
            scale = mase_scale(trusted)
            calendar = features_for(meta, first, origin + pd.Timedelta(days=horizon), as_of=origin.date())
            for model in models:
                if len(trusted) < model.min_history_days:
                    continue
                name = model.name
                try:
                    raw = model.forecast(trusted, closed, origin, horizon, calendar)
                except InsufficientHistory:
                    continue  # too little regular history here: skipped, as a short usable history is
                except ModelError:
                    failed.append((name, split, origin))  # this model at this origin only
                    continue
                fc = apply_declared_closures(raw, meta, origin.date())
                if (fc.index <= origin).any():
                    raise AssertionError(f"{name} forecast a day at or before its origin {origin.date()}")
                for day, point in fc["point"].items():
                    h = (day - origin).days
                    if h > horizon:
                        raise AssertionError(f"{name} forecast beyond the horizon from {origin.date()}")
                    if actual_class.get(day) not in USABLE:
                        continue
                    a = float(actual[day])
                    seg = segments.get(day, "normal")
                    rows.append((name, split, origin, day, h, a, float(point), abs(a - float(point)), scale, seg))
    errors = pd.DataFrame(rows, columns=COLUMNS)
    errors.attrs["failed"] = failed
    errors.attrs["kinds"] = {m.name: m.kind for m in models}
    return errors


COLUMNS = ["method", "split", "origin", "date", "horizon", "actual", "forecast", "abs_error", "scale", "segment"]


def _empty_errors(models: Sequence[ForecastModel]) -> pd.DataFrame:
    errors = pd.DataFrame(columns=COLUMNS)
    errors.attrs["failed"] = []
    errors.attrs["kinds"] = {m.name: m.kind for m in models}
    return errors


def summarize(errors: pd.DataFrame, plan: BacktestPlan) -> list[ForecastBacktest]:
    """Per method: WAPE / MASE overall and per horizon, for selection and holdout separately."""
    out = []
    failed = Counter(name for name, _, _ in errors.attrs.get("failed", []))
    kinds = errors.attrs.get("kinds", {})
    for name in sorted(errors["method"].unique()):
        e = errors[errors["method"] == name]
        sel, hold = e[e["split"] == "selection"], e[e["split"] == "holdout"]
        origins = sorted(e["origin"].unique())
        horizons = [
            ForecastHorizonScore(split=split, horizon_days=int(h), n=len(g), wape=wape(g), mase=mase(g))
            for split in ("selection", "holdout")
            for h, g in e[e["split"] == split].groupby("horizon")
        ]
        out.append(
            ForecastBacktest(
                method=name,
                folds_selection=int(sel["origin"].nunique()),
                folds_holdout=int(hold["origin"].nunique()),
                first_origin=pd.Timestamp(origins[0]).date(),
                last_origin=pd.Timestamp(origins[-1]).date(),
                selection_wape=wape(sel) if len(sel) else None,
                selection_mase=mase(sel) if len(sel) else None,
                holdout_wape=wape(hold) if len(hold) else None,
                holdout_mase=mase(hold) if len(hold) else None,
                horizons=horizons,
                model_kind=kinds.get(name),
                failed_folds=failed.get(name, 0),
            )
        )
    return out
