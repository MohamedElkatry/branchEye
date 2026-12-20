"""F4 prediction intervals: split conformal, per horizon, for the model a branch serves.

    calibration folds   dedicated origins, CALIBRATION_OFFSET_DAYS before each selection origin: never used to
                        select a model, and their whole window ends before the holdout
    score               s = |actual - forecast| / forecast   (relative: sales trend up, so absolute errors from
                        an older, lower level would give intervals that are too narrow today)
    quantile, horizon h q_h = the ceil((n_h + 1) * LEVEL)-th smallest score of horizon h (finite-sample conformal);
                        too few scores for that rank -> no interval
    interval            [max(0, p * (1 - q_h)), p * (1 + q_h)]; a 0 point (declared closure) gets [0, 0]
    validation          the SAME q_h applied to the served model's holdout forecasts (the holdout is never used
                        to calibrate); coverage = share of holdout actuals inside their interval
    acceptance          coverage within LEVEL +/- TOLERANCE and at least MIN_HOLDOUT_POINTS holdout days;
                        otherwise no interval is published for that branch, and the reason is reported
Forecast points with forecast <= 0 are left out of the calibration scores (relative error undefined).

Step 6, per day class (BE_FORECAST_INTERVALS_WEEKDAY, ON by default since engine 0.13.0; CHANGELOG), METHOD_WEEKDAY:
    keys                (forecast week 1 or 2, weekday) for normal days, from the same calibration folds: a live
                        horizon falls on a fixed weekday, which the per-horizon key mixes up (calibration origins
                        sit 3 days before the selection origins). A day in an event segment (holiday week, Ramadan,
                        Eid: calendar_features.segment) gets its own key, pooled over weekdays, with at least
                        EVENT_MIN_SCORES scores; otherwise it is `low_history`: its normal key at LOW_HISTORY_LEVEL
                        (wider, never narrower). Too few scores for a key: its week's normal scores at the same
                        level. Still too few: no interval for the branch
    rolling check       the SAME quantiles on every backtest row of the served model (selection and holdout: none
                        is a calibration row): coverage within LEVEL +/- TOLERANCE, every weekday with at least
                        MIN_WEEKDAY_ROWS rows at MIN_WEEKDAY_COVERAGE or more, and MIN_HOLDOUT_POINTS rows overall.
                        low_history rows are counted apart, never in the coverage figure
    contract            unchanged: `quantiles` lists the quantile each live horizon gets (its key's), `method` is
                        METHOD_WEEKDAY, holdout_points / holdout_coverage are the rolling check's, and the reason
                        names the low_history horizons

Accuracy round 2 (B), BE_FORECAST_INTERVALS_SERVED=1 (off by default): the calibration scores and the rows that
validate them are the FINAL served points, not the selected model's raw points: with the bias correction on, each row's
forecast is multiplied by the factor bias.py gives at that row's own origin (from rows known there), as the live point
is. Same keys (horizon or week x weekday), level and acceptance; the live points are unchanged.

Accuracy round 2 (B2), BE_FORECAST_INTERVALS_CALIBRATION_LEVEL (default LEVEL): the conformal rank of the normal-day
and event quantiles. The calibration folds sit before the selection origins, so on the development benchmarks the
80% intervals covered a little less than 80% of later days; a rank fixed slightly above LEVEL corrects that. The
published `interval_level`, the acceptance band and the rolling check stay LEVEL +/- TOLERANCE.
"""

from __future__ import annotations

import math
import os
from collections.abc import Callable, Mapping
from typing import Any

import numpy as np
import pandas as pd

from contracts.results import ForecastHorizonQuantile, ForecastIntervals
from engines.forecast.backtest import BacktestPlan, score_origins
from engines.forecast.calendar_features import features_for, segment
from engines.forecast.closures import BranchMeta
from engines.forecast.data_checks import MIN_DAYS_FOR_MODELS
from engines.forecast.models import ForecastModel

METHOD = "split_conformal_relative.v1"
LEVEL = 0.80
TOLERANCE = 0.10  # agreed acceptance band: holdout coverage within 70% .. 90%
MIN_HOLDOUT_POINTS = 20
CALIBRATION_OFFSET_DAYS = 3
# step 6: fixed before the first run, not tuned
METHOD_WEEKDAY = "split_conformal_weekday.v2"
LOW_HISTORY_LEVEL = 0.95
EVENT_MIN_SCORES = 20
MIN_WEEKDAY_ROWS = 20
MIN_WEEKDAY_COVERAGE = 0.60
WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


def weekday_enabled(env: Mapping[str, str]) -> bool:
    return env.get("BE_FORECAST_INTERVALS_WEEKDAY", "1") == "1"


# ON by default since engine 0.13.0 (Mohamed, 19 Dec 2026: better availability and weekday coverage on both dev
# benchmarks, same points; CHANGELOG). BE_FORECAST_INTERVALS_WEEKDAY=0 restores split_conformal_relative.v1.
WEEKDAY = weekday_enabled(os.environ)


def served_enabled(env: Mapping[str, str]) -> bool:
    return env.get("BE_FORECAST_INTERVALS_SERVED", "0") == "1"


# OFF by default (accuracy round 2, CHANGELOG)
SERVED = served_enabled(os.environ)

Adjust = Callable[[pd.DataFrame], pd.DataFrame]  # backtest rows -> the same rows with the served forecast


def calibration_level(env: Mapping[str, str]) -> float:
    """Round 2 (B2): the conformal rank used for the 80% intervals (BE_FORECAST_INTERVALS_CALIBRATION_LEVEL; default
    LEVEL). The published level, the acceptance band and the rolling check stay at LEVEL +/- TOLERANCE."""
    value = float(env.get("BE_FORECAST_INTERVALS_CALIBRATION_LEVEL", LEVEL))
    if not LEVEL <= value < LOW_HISTORY_LEVEL:
        raise ValueError(f"BE_FORECAST_INTERVALS_CALIBRATION_LEVEL must be in [{LEVEL}, {LOW_HISTORY_LEVEL})")
    return value


# LEVEL by default (accuracy round 2, CHANGELOG)
CALIBRATION_LEVEL = calibration_level(os.environ)


def config() -> dict[str, object]:
    """For the config hash: exactly the 0.12.0 settings when the switch is off (BE_FORECAST_INTERVALS_WEEKDAY=0)."""
    out: dict[str, object] = {
        k: globals()[k] for k in ("METHOD", "LEVEL", "TOLERANCE", "MIN_HOLDOUT_POINTS", "CALIBRATION_OFFSET_DAYS")
    }
    if WEEKDAY:
        out["WEEKDAY"] = {
            k: globals()[k]
            for k in ("METHOD_WEEKDAY", "LOW_HISTORY_LEVEL", "EVENT_MIN_SCORES", "MIN_WEEKDAY_ROWS",
                      "MIN_WEEKDAY_COVERAGE")
        }  # fmt: skip
    if SERVED:
        out["SERVED"] = True  # round 2 (B): only when on, so the default hash is unchanged
    if CALIBRATION_LEVEL != LEVEL:
        out["CALIBRATION_LEVEL"] = CALIBRATION_LEVEL  # round 2 (B2), likewise
    return out


def calibration_origins(
    plan: BacktestPlan, first: pd.Timestamp, min_train_days: int = MIN_DAYS_FOR_MODELS
) -> tuple[pd.Timestamp, ...]:
    """One origin CALIBRATION_OFFSET_DAYS before each selection origin, with enough history; all windows end
    before the holdout, and none coincides with a selection or holdout origin."""
    earliest = pd.Timestamp(first) + pd.Timedelta(days=min_train_days - 1)
    taken = set(plan.selection_origins) | set(plan.holdout_origins)
    out = tuple(o - pd.Timedelta(days=CALIBRATION_OFFSET_DAYS) for o in plan.selection_origins)
    out = tuple(o for o in out if o >= earliest and o not in taken)
    for o in out:
        if o + pd.Timedelta(days=plan.horizon) >= plan.holdout_start:
            raise AssertionError(f"calibration origin {o.date()} reaches into the holdout")
    return out


def conformal_quantile(scores: list[float], level: float = LEVEL) -> float | None:
    """The ceil((n + 1) * level)-th smallest score; None when n is too small for that rank to exist."""
    n = len(scores)
    k = math.ceil((n + 1) * level)
    return sorted(scores)[k - 1] if 1 <= k <= n else None


def relative_scores(rows: pd.DataFrame) -> pd.DataFrame:
    rows = rows[rows["forecast"] > 0]
    return rows.assign(score=(rows["actual"] - rows["forecast"]).abs() / rows["forecast"])


def covered(rows: pd.DataFrame, q: dict[int, float]) -> pd.Series:
    """Whether each row's actual lies inside the interval of its horizon (rows without a quantile: False)."""
    return covered_by(rows, rows["horizon"].map(q))


def apply(points: pd.Series, horizons: pd.Series, q: dict[int, float]) -> tuple[pd.Series, pd.Series]:
    """(lower, upper) for forecast points at the given horizons."""
    qh = horizons.map(q).astype(float)
    return (points * (1 - qh)).clip(lower=0), points * (1 + qh)


def _report(accepted: bool, reason: str, **kw) -> ForecastIntervals:
    kw.setdefault("method", METHOD)
    return ForecastIntervals(level=LEVEL, tolerance=TOLERANCE, accepted=accepted, reason=reason, **kw)


def no_intervals(reason: str) -> ForecastIntervals:
    return _report(False, reason)


def calibrate(
    frame: pd.DataFrame,
    meta: BranchMeta,
    model: ForecastModel,
    plan: BacktestPlan,
    first: pd.Timestamp,
    errors: pd.DataFrame,
    cutoff: pd.Timestamp | None = None,
    adjust: Adjust | None = None,
) -> tuple[ForecastIntervals, dict[int, float]]:
    """Calibrate the served model on its calibration folds, validate on its backtest holdout rows (`errors`).
    Returns the report and the per-horizon quantiles to apply (empty unless accepted). With WEEKDAY on and the
    live forecast's `cutoff`: per day class, validated by the rolling check (step 6). `adjust` (round 2, B): maps
    the calibration and validation rows to the final served points."""
    origins = calibration_origins(plan, first)
    cal = score_origins(frame, meta, [model], (("calibration", origins),), plan.horizon)
    if adjust is not None:
        cal = adjust(cal)
        errors = adjust(errors[errors["method"] == model.name])
    scores = relative_scores(cal)
    if WEEKDAY and cutoff is not None:
        folds = int(cal["origin"].nunique()) if not cal.empty else 0  # origins actually scored, as below
        return _calibrate_weekday(scores, meta, model, plan, first, errors, pd.Timestamp(cutoff), folds)
    q: dict[int, float] = {}
    quantiles = []
    for h in range(1, plan.horizon + 1):
        s = scores.loc[scores["horizon"] == h, "score"].tolist()
        qh = conformal_quantile(s, CALIBRATION_LEVEL)
        quantiles.append(
            ForecastHorizonQuantile(horizon_days=h, n=len(s), quantile=None if qh is None else round(qh, 4))
        )
        if qh is not None:
            q[h] = qh
    folds = int(cal["origin"].nunique()) if not cal.empty else 0
    common = dict(calibration_folds=folds, quantiles=quantiles)
    if len(q) < plan.horizon:
        missing = [x.horizon_days for x in quantiles if x.quantile is None]
        return _report(False, f"too few calibration scores for horizons {missing}", **common), {}

    hold = errors[(errors["method"] == model.name) & (errors["split"] == "holdout")]
    n = len(hold)
    coverage = float(covered(hold, q).mean()) if n else None
    common.update(holdout_points=n, holdout_coverage=None if coverage is None else round(coverage, 4))
    if n < MIN_HOLDOUT_POINTS or coverage is None:
        return _report(False, f"only {n} holdout days to validate coverage; need {MIN_HOLDOUT_POINTS}", **common), {}
    lo, hi = LEVEL - TOLERANCE, LEVEL + TOLERANCE
    if not lo <= coverage <= hi:
        return _report(
            False, f"holdout coverage {coverage:.0%} is outside the accepted {lo:.0%}-{hi:.0%}", **common
        ), {}
    return _report(True, f"holdout coverage {coverage:.0%} is within {lo:.0%}-{hi:.0%}", **common), q


# ---------------------------------------------------------------- step 6: per day class
def _week(horizon: Any) -> Any:  # an int, array or Series alike
    """Forecast week 1 (horizons 1-7) or 2 (8-14)."""
    return (horizon - 1) // 7 + 1


def keys(horizons: pd.Series, days: pd.Series) -> pd.Series:
    """(forecast week 1 or 2, weekday 0 = Monday) per row."""
    week = _week(horizons.to_numpy())
    wd = pd.to_datetime(days).dt.day_of_week.to_numpy()
    return pd.Series(list(zip(week.tolist(), wd.tolist(), strict=True)), index=horizons.index)


def _normal_lookup(scores: pd.DataFrame, level: float) -> tuple[dict, dict]:
    """Quantile and n per (week, weekday) key and per week, at `level`, from the normal-day scores."""
    normal = scores[scores["segment"] == "normal"]
    by_key = {k: g["score"].tolist() for k, g in normal.groupby(keys(normal["horizon"], normal["date"]))}
    by_week = {w: g["score"].tolist() for w, g in normal.groupby(_week(normal["horizon"]))}
    q_key = {k: (conformal_quantile(v, level), len(v)) for k, v in by_key.items()}
    q_week = {w: (conformal_quantile(v, level), len(v)) for w, v in by_week.items()}
    return q_key, q_week


Lookups = tuple[dict[float, tuple[dict, dict]], dict[str, tuple[float | None, int]]]  # see lookups()


def lookups(scores: pd.DataFrame) -> Lookups:
    """The quantile tables of the calibration scores: normal keys at both levels, and event segments."""
    tables = {  # keyed by the level a day asks for; normal days use the calibration rank (round 2, B2)
        LEVEL: _normal_lookup(scores, CALIBRATION_LEVEL),
        LOW_HISTORY_LEVEL: _normal_lookup(scores, LOW_HISTORY_LEVEL),
    }
    events = {
        seg: (conformal_quantile(g["score"].tolist(), CALIBRATION_LEVEL), len(g))
        for seg, g in scores[scores["segment"] != "normal"].groupby("segment")
        if len(g) >= EVENT_MIN_SCORES
    }
    return tables, events


def weekday_quantiles(scores: pd.DataFrame, days: pd.DataFrame, tables: Lookups | None = None) -> pd.DataFrame:
    """For each row of `days` (horizon, date, segment): quantile, n and basis ("normal", the event segment's
    name, or "low_history"). NaN quantile when neither the key nor its week has enough scores. `tables`: the
    scores' lookups(), when the caller already built them."""
    tables_by_level, events = tables or lookups(scores)
    out = []
    for key, seg in zip(keys(days["horizon"], days["date"]), days["segment"], strict=True):
        if seg != "normal" and seg in events and events[seg][0] is not None:
            (q, n), basis = events[seg], seg
        else:
            level = LEVEL if seg == "normal" else LOW_HISTORY_LEVEL
            q_key, q_week = tables_by_level[level]
            q, n = q_key.get(key, (None, 0))
            if q is None:
                q, n = q_week.get(key[0], (None, 0))
            basis = "normal" if seg == "normal" else "low_history"
        out.append((np.nan if q is None else q, n, basis))
    res = pd.DataFrame(out, columns=["quantile", "n", "basis"], index=days.index)
    return pd.concat([days, res], axis=1)


def rolling_check(
    scores: pd.DataFrame, rows: pd.DataFrame, tables: Lookups | None = None
) -> tuple[bool, str, dict[str, float | int | None]]:
    """The calibration `scores`' quantiles applied to past forecast `rows` (actual, forecast, horizon, date,
    segment) never used to calibrate them: (accepted, reason, stats)."""
    q = weekday_quantiles(scores, rows[["horizon", "date", "segment"]], tables)
    inside = covered_by(rows, q["quantile"])
    low = q["basis"] == "low_history"
    counted = ~low & q["quantile"].notna()
    n = int(counted.sum())
    coverage = float(inside[counted].mean()) if n else None
    stats: dict[str, float | int | None] = {"points": n, "coverage": coverage, "low_history_points": int(low.sum())}
    if n < MIN_HOLDOUT_POINTS or coverage is None:
        return False, f"only {n} past days to validate coverage; need {MIN_HOLDOUT_POINTS}", stats
    lo, hi = LEVEL - TOLERANCE, LEVEL + TOLERANCE
    if not lo <= coverage <= hi:
        return False, f"rolling coverage {coverage:.0%} is outside the accepted {lo:.0%}-{hi:.0%}", stats
    wd = pd.to_datetime(rows["date"]).dt.day_of_week
    for d in range(7):
        sel = counted & (wd == d)
        if sel.sum() >= MIN_WEEKDAY_ROWS and inside[sel].mean() < MIN_WEEKDAY_COVERAGE:
            share = float(inside[sel].mean())
            return False, f"rolling coverage on {WEEKDAYS[d]} {share:.0%} is below {MIN_WEEKDAY_COVERAGE:.0%}", stats
    return True, f"rolling coverage {coverage:.0%} is within {lo:.0%}-{hi:.0%}", stats


def covered_by(rows: pd.DataFrame, q: pd.Series) -> pd.Series:
    """Whether each row's actual lies inside [max(0, f (1 - q)), f (1 + q)] for its own q (NaN q: False)."""
    lower = (rows["forecast"] * (1 - q)).clip(lower=0)
    upper = rows["forecast"] * (1 + q)
    return (rows["actual"] >= lower) & (rows["actual"] <= upper) & q.notna()


def live_days(meta: BranchMeta, first: pd.Timestamp, cutoff: pd.Timestamp, horizon: int) -> pd.DataFrame:
    """The live forecast's days: horizon, date and segment, from the calendar as known at the cutoff."""
    days = pd.date_range(cutoff + pd.Timedelta(days=1), periods=horizon)
    cal = features_for(meta, first, days[-1], as_of=cutoff.date())
    seg = segment(cal).reindex(days).fillna("normal") if cal is not None else pd.Series("normal", index=days)
    return pd.DataFrame({"horizon": range(1, horizon + 1), "date": days, "segment": seg.to_numpy()})


def _calibrate_weekday(
    scores: pd.DataFrame,
    meta: BranchMeta,
    model: ForecastModel,
    plan: BacktestPlan,
    first: pd.Timestamp,
    errors: pd.DataFrame,
    cutoff: pd.Timestamp,
    folds: int,
) -> tuple[ForecastIntervals, dict[int, float]]:
    tables = lookups(scores)  # built once, for the live days and the rolling check
    live = weekday_quantiles(scores, live_days(meta, first, cutoff, plan.horizon), tables)
    quantiles = [
        ForecastHorizonQuantile(horizon_days=int(h), n=int(n), quantile=None if np.isnan(q) else round(float(q), 4))
        for h, n, q in zip(live["horizon"], live["n"], live["quantile"], strict=True)
    ]
    common: dict = dict(method=METHOD_WEEKDAY, calibration_folds=folds, quantiles=quantiles)
    if live["quantile"].isna().any():
        missing = live.loc[live["quantile"].isna(), "horizon"].tolist()
        return _report(False, f"too few calibration scores for horizons {missing}", **common), {}
    past = errors[errors["method"] == model.name]
    ok, reason, stats = rolling_check(scores, past, tables)
    cov = stats["coverage"]
    common.update(holdout_points=int(stats["points"] or 0), holdout_coverage=None if cov is None else round(cov, 4))
    low = live.loc[live["basis"] == "low_history", "horizon"].tolist()
    if low:
        reason += f"; low_history (normal-day quantile at {LOW_HISTORY_LEVEL:.0%}) for horizons {low}"
    if stats["low_history_points"]:
        reason += f"; {stats['low_history_points']} past low_history days not in the coverage figure"
    if not ok:
        return _report(False, reason, **common), {}
    q = dict(zip(live["horizon"].astype(int), live["quantile"].astype(float), strict=True))
    return _report(True, reason, **common), q
