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
"""

from __future__ import annotations

import math

import pandas as pd

from contracts.results import ForecastHorizonQuantile, ForecastIntervals
from engines.forecast.backtest import BacktestPlan, score_origins
from engines.forecast.closures import BranchMeta
from engines.forecast.data_checks import MIN_DAYS_FOR_MODELS
from engines.forecast.models import ForecastModel

METHOD = "split_conformal_relative.v1"
LEVEL = 0.80
TOLERANCE = 0.10  # agreed acceptance band: holdout coverage within 70% .. 90%
MIN_HOLDOUT_POINTS = 20
CALIBRATION_OFFSET_DAYS = 3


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
    qh = rows["horizon"].map(q)
    lower = (rows["forecast"] * (1 - qh)).clip(lower=0)
    upper = rows["forecast"] * (1 + qh)
    return (rows["actual"] >= lower) & (rows["actual"] <= upper) & qh.notna()


def apply(points: pd.Series, horizons: pd.Series, q: dict[int, float]) -> tuple[pd.Series, pd.Series]:
    """(lower, upper) for forecast points at the given horizons."""
    qh = horizons.map(q).astype(float)
    return (points * (1 - qh)).clip(lower=0), points * (1 + qh)


def _report(accepted: bool, reason: str, **kw) -> ForecastIntervals:
    return ForecastIntervals(method=METHOD, level=LEVEL, tolerance=TOLERANCE, accepted=accepted, reason=reason, **kw)


def no_intervals(reason: str) -> ForecastIntervals:
    return _report(False, reason)


def calibrate(
    frame: pd.DataFrame,
    meta: BranchMeta,
    model: ForecastModel,
    plan: BacktestPlan,
    first: pd.Timestamp,
    errors: pd.DataFrame,
) -> tuple[ForecastIntervals, dict[int, float]]:
    """Calibrate the served model on its calibration folds, validate on its backtest holdout rows (`errors`).
    Returns the report and the per-horizon quantiles to apply (empty unless accepted)."""
    origins = calibration_origins(plan, first)
    cal = score_origins(frame, meta, [model], (("calibration", origins),), plan.horizon)
    scores = relative_scores(cal)
    q: dict[int, float] = {}
    quantiles = []
    for h in range(1, plan.horizon + 1):
        s = scores.loc[scores["horizon"] == h, "score"].tolist()
        qh = conformal_quantile(s)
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
