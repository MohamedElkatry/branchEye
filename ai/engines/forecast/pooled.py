"""Step 7: a global (pooled) LightGBM, `pooled_lightgbm` (docs/plans/FORECAST_COMPLETE.md step 7).

One model per origin, fitted on ALL the tenant's branches with the data each had up to that origin:

    target      a day's value / the branch's scale at the anchor (the mean of its last SCALE_DAYS usable days on or
                before the anchor), the anchor being the origin the day is forecast from (day - horizon)
    direct      one training row per (day, horizon 1..H); every lag is at least MIN_LAG days before the day it
                describes, so all features of a forecast day are known at the origin (nothing is fed back)
    features    horizon, weekday, same-weekday lags LAGS (scaled), the mean of the 7 days ending MIN_LAG days back
                (scaled), the calendar dummies (calendar_features.EVENT_COLUMNS, as known at the origin) with
                BE_FORECAST_CALENDAR=1, else NaN, as where the branch's calendar is unknown (pre-launch 3, B: until
                0.15.1 they bypassed the flag; NaN keeps the columns, so a branch without a calendar is forecast as
                before). No day of month, no branch id.
    forecast    prediction x the branch's scale at the origin; baselines.finish (finite, >= 0, declared closures 0)

Only usable values go in (data_checks.usable_values, point in time per origin). A day without a usable value is NaN
in every lag (CLAUDE.md rule 6: unknown is never zero; LightGBM treats NaN as missing), never filled.

Three extra inputs, each behind its own switch (the accuracy bar decides, plan section 11.2; CHANGELOG 0.9.0):
    BE_FORECAST_POOLED_TWEEDIE     ON by default. Objective "tweedie"; the variance power (TWEEDIE_POWERS) is
                                   chosen per origin on the tenant's past folds that end before the largest holdout
                                   could start (POWER_GAP_DAYS), so a holdout never picks it; with fewer than
                                   MIN_POWER_FOLDS such folds the L2 objective is used, as without the switch
    BE_FORECAST_POOLED_HIJRI=1     off by default. The same Hijri date one Hijri year back (354/355 days,
                                   calendar_features.hijri_year_ago, Hijri months as known at the origin) and the
                                   7-day mean around it
    BE_FORECAST_POOLED_DISTANCE=1  off by default. Days to the next / since the last Eid (first day of al-Fitr or
                                   al-Adha; Hijri countries only) and to / since payday (only where the payday is
                                   known, as for the step 4 dummy), capped at DISTANCE_CAP, from the calendar as
                                   known at the origin; NaN where the event is unknown for the branch
    BE_FORECAST_WEATHER=1          off by default. Four daily weather columns (weather.py) where the branch has
                                   weather (benchmarks only; .NET sends none); the forecast days' weather is
                                   whatever the caller supplies (the benchmark: observed, an upper bound)
    BE_FORECAST_POOLED_HGROUPS=1   off by default (accuracy round 1). A second model per origin for days
                                   1..SHORT_HORIZON, trained on those horizons only, with fresher same-weekday lags
                                   SHORT_LAGS (lag 7 is known at the anchor only for h <= 7) and the mean of the
                                   MEAN_DAYS days ending at the anchor (day - h) instead of the 14-day-back mean;
                                   days SHORT_HORIZON+1..H come from the model above, unchanged
    BE_FORECAST_POOLED_ROLLING=1   off by default (accuracy round 1). Four features as of the anchor: the mean and
                                   the standard deviation of the last ROLL_DAYS calendar days (scaled), the mean of the
                                   last MEAN_DAYS over the mean of the last ROLL_DAYS, and the mean of the last
                                   SAME_WEEKDAY_WEEKS values of the day's weekday on or before the anchor (scaled)
Every feature of a training row uses only values up to that row's anchor (day - h): the rule the forecast rows obey.
The pooled model itself: BE_FORECAST_POOLED_LGBM, ON by default (0 turns it off). It is one more candidate in each
branch's selection, through the same backtest and holdout gate (selection.py), so it is served only where it beats
seasonal naive on the holdout (rule 7).

The fit at an origin is shared by every branch: PooledLightGBM caches it per origin (and objective), so a branch's
backtest and the next branch's reuse it. `until` on model_for refuses any origin past the data a caller may use.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from typing import Any

import numpy as np
import pandas as pd

from engines.base import requires_package
from engines.forecast import calendar_features as cf
from engines.forecast import weather
from engines.forecast.baselines import InsufficientHistory, ModelError, finish
from engines.forecast.closures import BranchMeta
from engines.forecast.data_checks import MIN_DAYS_FOR_MODELS, classify_days, usable_values

NAME = "pooled_lightgbm"
HORIZON = 14
SCALE_DAYS = 28
MIN_LAG = 14  # >= the horizon: every lag of a forecast day is known at the origin
LAGS = (14, 21, 28, 35)
MEAN_DAYS = 7
SHORT_HORIZON = 7  # BE_FORECAST_POOLED_HGROUPS
SHORT_LAGS = (7, 14, 21, 28)
ROLL_DAYS = 28  # BE_FORECAST_POOLED_ROLLING
SAME_WEEKDAY_WEEKS = 4
WINDOW_DAYS = 365  # target days per branch per fit (the lags reach further back)
HISTORY_DAYS = WINDOW_DAYS + 400  # history kept per branch: room for the Hijri year-ago lag and its 7-day mean
HIJRI_HALF_WINDOW = 3
DISTANCE_CAP = 45
MIN_TRAIN_ROWS = 28 * HORIZON
TWEEDIE_POWERS = (1.1, 1.2, 1.3, 1.4, 1.5)
POWER_FOLDS = 8
MIN_POWER_FOLDS = 3
POWER_GAP_DAYS = 70  # >= the largest holdout (14 + 7 x 5 = 49 days) + the 14-day window, on the weekly grid
L2 = "l2"
LGBM_PARAMS: dict[str, Any] = dict(
    n_estimators=300,
    learning_rate=0.05,
    num_leaves=31,
    min_child_samples=50,
    random_state=0,
    n_jobs=1,
    deterministic=True,
    force_row_wise=True,
    verbose=-1,
)


@dataclass(frozen=True)
class PooledOptions:
    tweedie: bool = False
    hijri_lag: bool = False
    distance: bool = False
    weather: bool = False  # weather.py: four daily weather columns, where the branch has weather
    hgroups: bool = False  # a fresher-lag model for days 1..SHORT_HORIZON
    rolling: bool = False  # rolling level, spread and same-weekday features as of the anchor


ROUND1 = ("hgroups", "rolling")  # in the config only when on, so the default config hash is unchanged


def _on(env: Mapping[str, str], name: str, default: str = "0") -> bool:
    return env.get(name, default) == "1"


def enabled(env: Mapping[str, str]) -> bool:
    return _on(env, "BE_FORECAST_POOLED_LGBM", "1")


def options_from(env: Mapping[str, str]) -> PooledOptions:
    return PooledOptions(
        tweedie=_on(env, "BE_FORECAST_POOLED_TWEEDIE", "1"),
        hijri_lag=_on(env, "BE_FORECAST_POOLED_HIJRI"),
        distance=_on(env, "BE_FORECAST_POOLED_DISTANCE"),
        weather=_on(env, "BE_FORECAST_WEATHER"),
        hgroups=_on(env, "BE_FORECAST_POOLED_HGROUPS"),
        rolling=_on(env, "BE_FORECAST_POOLED_ROLLING"),
    )


# Pooled model and Tweedie ON by default: each beat engine 0.8.0 on both dev benchmarks (rel. MASE, WAPE, bias);
# the Hijri lag and distances stay OFF: the public data can't measure them (CHANGELOG, engine 0.9.0). Set a switch
# to 0 to turn it off.
ENABLED = enabled(os.environ)
OPTIONS = options_from(os.environ)


def config() -> dict[str, object] | bool:
    """For the config hash (versioning.py): off, these settings change nothing."""
    return settings() if ENABLED else False


def settings() -> dict[str, object]:
    """Every setting a PooledLightGBM fit depends on (the orders x AOV candidate records them too, decompose.py)."""
    options = {k: v for k, v in asdict(OPTIONS).items() if k not in ROUND1 or v}
    extra: dict[str, object] = {}
    if OPTIONS.hgroups:
        extra |= {"SHORT_HORIZON": SHORT_HORIZON, "SHORT_LAGS": list(SHORT_LAGS)}
    if OPTIONS.rolling:
        extra |= {"ROLL_DAYS": ROLL_DAYS, "SAME_WEEKDAY_WEEKS": SAME_WEEKDAY_WEEKS}
    return {
        **extra,
        "options": options,
        "SCALE_DAYS": SCALE_DAYS,
        "LAGS": list(LAGS),
        "MEAN_DAYS": MEAN_DAYS,
        "WINDOW_DAYS": WINDOW_DAYS,
        "HIJRI_HALF_WINDOW": HIJRI_HALF_WINDOW,
        "DISTANCE_CAP": DISTANCE_CAP,
        "TWEEDIE_POWERS": list(TWEEDIE_POWERS),
        "POWER_FOLDS": POWER_FOLDS,
        "MIN_POWER_FOLDS": MIN_POWER_FOLDS,
        "POWER_GAP_DAYS": POWER_GAP_DAYS,
        "LGBM_PARAMS": LGBM_PARAMS,
    }


def usable_at(frame: pd.DataFrame, meta: BranchMeta, origin: pd.Timestamp) -> pd.Series:
    """The branch's usable values up to the origin, classified with what was known at the origin (backtest.py)."""
    known = frame[frame.index <= origin]
    if known.empty:
        return pd.Series(dtype=float, index=pd.DatetimeIndex([]))
    return usable_values(known, classify_days(known, origin.date(), meta, as_of=origin.date()))


def _shift(a: np.ndarray, k: int) -> np.ndarray:
    out = np.full(len(a), np.nan)
    if k < len(a):
        out[k:] = a[: len(a) - k]
    return out


def _distances(days: pd.DatetimeIndex, events: pd.DatetimeIndex) -> tuple[np.ndarray, np.ndarray]:
    """(days to the next event, days since the last), capped at DISTANCE_CAP (also when none is in range)."""
    ev = np.sort(events.to_numpy().astype("datetime64[D]"))
    d = days.to_numpy().astype("datetime64[D]")
    cap = float(DISTANCE_CAP)
    if len(ev) == 0:
        return np.full(len(d), cap), np.full(len(d), cap)
    i = np.searchsorted(ev, d, side="left")
    nxt = np.where(i < len(ev), (ev[np.minimum(i, len(ev) - 1)] - d).astype(float), cap)
    j = np.searchsorted(ev, d, side="right") - 1
    last = np.where(j >= 0, (d - ev[np.maximum(j, 0)]).astype(float), cap)
    return np.minimum(nxt, cap), np.minimum(last, cap)


@dataclass
class _Design:
    """One branch at one origin: unscaled value features, plain features, and the scale per day."""

    days: pd.DatetimeIndex
    values: np.ndarray  # usable value or NaN; NaN after the origin
    scale: np.ndarray  # as of each day; NaN where fewer than SCALE_DAYS usable days so far
    value_features: np.ndarray  # divided by the anchor's scale per row
    plain_features: np.ndarray
    origin_pos: int
    short_features: np.ndarray | None = None  # hgroups: lags SHORT_LAGS of the day (scaled per row)
    mean_at: np.ndarray | None = None  # hgroups / rolling: the mean of the MEAN_DAYS days ending at each day
    roll_at: np.ndarray | None = None  # rolling: (mean, std) of the ROLL_DAYS days ending at each day


def _at(a: np.ndarray, pos: np.ndarray) -> np.ndarray:
    """a[pos] (rows of a 1-D or 2-D array), NaN where pos < 0."""
    out = np.full((len(pos), *a.shape[1:]), np.nan)
    ok = pos >= 0
    out[ok] = a[pos[ok]]
    return out


class PooledLightGBM:
    """The tenant's branches (canonical frames and metadata); fits cached per (origin, objective)."""

    name = NAME  # the candidate's name; a subclass (decompose.OrdersTimesAOV) sets its own

    def __init__(
        self,
        frames: Mapping[str, pd.DataFrame],
        metas: Mapping[str, BranchMeta],
        options: PooledOptions = OPTIONS,
        horizon: int = HORIZON,
    ) -> None:
        if horizon > MIN_LAG:
            raise ValueError("horizon longer than the shortest lag")
        self.frames, self.metas = dict(frames), dict(metas)
        self.options, self.horizon = options, horizon
        self._fits: dict[tuple[pd.Timestamp, str], dict[str, np.ndarray]] = {}
        self._choice: dict[pd.Timestamp, str] = {}

    # ------------------------------------------------------------ objectives and the cache
    def objectives(self) -> tuple[str, ...]:
        return (L2, *(f"tweedie_{p}" for p in TWEEDIE_POWERS)) if self.options.tweedie else (L2,)

    def fitted(self) -> dict[tuple[pd.Timestamp, str], dict[str, np.ndarray]]:
        return self._fits

    def preload(self, fits: Mapping[tuple[pd.Timestamp, str], dict[str, np.ndarray]]) -> None:
        """Fits computed elsewhere from the same branches (the benchmark fits each origin once, in parallel)."""
        self._fits.update(fits)

    def fit_origin(self, origin: pd.Timestamp, objectives: tuple[str, ...] | None = None) -> None:
        """Fit every objective missing at this origin, on one design matrix."""
        origin = pd.Timestamp(origin)
        todo = [o for o in (objectives or self.objectives()) if (origin, o) not in self._fits]
        if not todo:
            return
        X, y, preds = self._matrix(origin)
        short = self._matrix(origin, short=True) if self.options.hgroups else None
        for objective in todo:
            fit = self._fit(objective, X, y, preds)
            if short is not None:  # days 1..SHORT_HORIZON from the fresher-lag model, where it has a forecast
                near = self._fit(objective, *short)
                fit = {b: np.concatenate([near[b], p[SHORT_HORIZON:]]) if b in near else p for b, p in fit.items()}
            self._fits[(origin, objective)] = fit

    def points(self, branch_id: str, origin: pd.Timestamp, objective: str | None = None) -> np.ndarray:
        origin = pd.Timestamp(origin)
        objective = objective or self.objective_at(origin)
        if (origin, objective) not in self._fits:
            self.fit_origin(origin, (objective,))
        fit = self._fits[(origin, objective)]
        if branch_id not in fit:
            raise InsufficientHistory(f"no pooled forecast for this branch at {origin.date()} (too little history)")
        return fit[branch_id]

    def objective_at(self, origin: pd.Timestamp) -> str:
        """L2, or with the Tweedie switch the variance power with the lowest scaled error over the tenant's folds
        that end POWER_GAP_DAYS or more before the origin (never inside a holdout)."""
        origin = pd.Timestamp(origin)
        if not self.options.tweedie:
            return L2
        if origin not in self._choice:
            self._choice[origin] = self._choose_power(origin)
        return self._choice[origin]

    def _choose_power(self, origin: pd.Timestamp) -> str:
        folds = [origin - pd.Timedelta(days=POWER_GAP_DAYS + 7 * k) for k in range(POWER_FOLDS)]
        actual = {b: usable_at(f, self.metas.get(b, BranchMeta()), origin) for b, f in self.frames.items()}
        powers = [f"tweedie_{p}" for p in TWEEDIE_POWERS]
        errors: dict[str, list[float]] = {p: [] for p in powers}
        scored = 0
        for fold in folds:
            self.fit_origin(fold, tuple(powers))
            per_fold: dict[str, list[float]] = {p: [] for p in powers}
            for b, a in actual.items():
                window = a[(a.index > fold) & (a.index <= fold + pd.Timedelta(days=self.horizon))]
                scale = a[a.index <= fold].tail(SCALE_DAYS)
                if window.empty or len(scale) < SCALE_DAYS or (s := float(scale.mean())) <= 0:
                    continue
                if any(b not in self._fits[(fold, p)] for p in powers):
                    continue
                for p in powers:
                    pts = pd.Series(self._fits[(fold, p)][b], index=pd.date_range(fold, periods=self.horizon + 1)[1:])
                    per_fold[p] += list((pts.reindex(window.index) - window).abs() / s)
            if per_fold[powers[0]]:
                scored += 1
                for p in powers:
                    errors[p] += per_fold[p]
        if scored < MIN_POWER_FOLDS:
            return L2
        return min(powers, key=lambda p: (float(np.mean(errors[p])), p))

    # ------------------------------------------------------------ the forecaster seen by the backtest
    def model_for(self, branch_id: str, until: pd.Timestamp | None = None):
        """A ForecastModel (kind candidate) forecasting `branch_id` from the pooled fit; `until` = the last origin
        the caller may use (a benchmark origin): a later one raises, so no fit can see past it."""
        from engines.forecast.models import ForecastModel

        meta = self.metas.get(branch_id, BranchMeta())

        def forecaster(_usable: pd.Series, closed: list[int], cutoff: pd.Timestamp, horizon: int) -> pd.DataFrame:
            cutoff = pd.Timestamp(cutoff)
            if until is not None and cutoff > pd.Timestamp(until):
                raise AssertionError(f"{self.name} forecast asked at {cutoff} past the allowed origin {until}")
            if horizon > self.horizon:
                raise ModelError(f"horizon longer than the {self.name} model's")
            pts = self.branch_points(branch_id, meta, cutoff, horizon)
            return finish(pts, cutoff, horizon, sorted(set(closed) | set(meta.closed_weekdays)))

        return ForecastModel(self.name, forecaster, "candidate", MIN_DAYS_FOR_MODELS)

    def branch_points(self, branch_id: str, meta: BranchMeta, cutoff: pd.Timestamp, horizon: int) -> np.ndarray:
        """The candidate's points for one branch at the cutoff (a subclass changes only this)."""
        return self.points(branch_id, cutoff)[:horizon]

    # ------------------------------------------------------------ design matrix
    def _design(self, frame: pd.DataFrame, meta: BranchMeta, origin: pd.Timestamp) -> _Design | None:
        u = usable_at(frame, meta, origin)
        if len(u) < SCALE_DAYS:
            return None
        start = max(u.index.min(), origin - pd.Timedelta(days=HISTORY_DAYS))
        days = pd.date_range(start, origin + pd.Timedelta(days=self.horizon), freq="D")
        y = u.reindex(days)
        values = y.to_numpy(dtype=float, copy=True)
        rolled = u.rolling(SCALE_DAYS).mean()  # as of each day: the last value on or before it (forward only)
        scale = rolled.reindex(rolled.index.union(days)).ffill().reindex(days).to_numpy(dtype=float, copy=True)
        scale[days > origin] = np.nan
        val_cols = [_shift(values, k) for k in LAGS]
        mean_at = y.rolling(MEAN_DAYS, min_periods=4).mean().to_numpy(dtype=float)
        val_cols.append(_shift(mean_at, MIN_LAG))
        plain = [days.day_of_week.to_numpy(dtype=float)]
        as_of = origin.date()
        calendar = cf.features_for(meta, days[0], days[-1], as_of=as_of)  # None with BE_FORECAST_CALENDAR off
        for c in cf.EVENT_COLUMNS:
            plain.append(np.full(len(days), np.nan) if calendar is None else calendar[c].to_numpy(dtype=float))
        if self.options.hijri_lag and not cf.CALENDAR:  # Hijri dates are calendar inputs: the flag gates them too
            val_cols += [np.full(len(days), np.nan), np.full(len(days), np.nan)]
        elif self.options.hijri_lag:
            back = cf.hijri_year_ago(meta, days, as_of)
            src = np.arange(len(days)) - back
            ok = src >= 0
            around = y.rolling(2 * HIJRI_HALF_WINDOW + 1, center=True, min_periods=4).mean().to_numpy(dtype=float)
            # the centred mean reaches HIJRI_HALF_WINDOW days past the year-ago date: still >= 351 days back
            lag, mean = np.full(len(days), np.nan), np.full(len(days), np.nan)
            lag[ok], mean[ok] = values[src[ok]], around[src[ok]]
            val_cols += [lag, mean]
        if self.options.distance:
            plain += self._distance_columns(meta, days, as_of)
        if self.options.weather:
            plain += weather.columns_for(meta, days)
        d = _Design(days, values, scale, np.column_stack(val_cols), np.column_stack(plain), days.get_loc(origin))
        if self.options.hgroups:
            d.short_features = np.column_stack([_shift(values, k) for k in SHORT_LAGS])
        if self.options.hgroups or self.options.rolling:
            d.mean_at = mean_at
        if self.options.rolling:
            roll = y.rolling(ROLL_DAYS, min_periods=ROLL_DAYS // 2)
            d.roll_at = np.column_stack([roll.mean().to_numpy(dtype=float), roll.std().to_numpy(dtype=float)])
        return d

    def _distance_columns(self, meta: BranchMeta, days: pd.DatetimeIndex, as_of) -> list[np.ndarray]:
        nan = np.full(len(days), np.nan)
        ahead = days[-1] + pd.Timedelta(days=DISTANCE_CAP + 1)  # an event just past the horizon still counts
        f = cf.features_for(meta, days[0], ahead, as_of=as_of)  # None with BE_FORECAST_CALENDAR off: NaN distances
        country = (meta.country or "").upper()
        eid = [nan, nan]
        if f is not None and country in cf.HIJRI_COUNTRIES:
            first = (f["eid_1_3"] == 1) & (f["eid_1_3"].shift(1, fill_value=0) == 0)
            eid = list(_distances(days, f.index[first.to_numpy()]))
        pay = [nan, nan]
        if f is not None and meta.payday_day is not None:
            pay = list(_distances(days, f.index[f["payday"].to_numpy() == 1]))
        return [*eid, *pay]

    def _matrix(
        self, origin: pd.Timestamp, short: bool = False
    ) -> tuple[np.ndarray, np.ndarray, dict[str, tuple[np.ndarray, float]]]:
        """Training rows of every branch and the H prediction rows of each branch with a scale at the origin
        (short: horizons 1..SHORT_HORIZON only, with the fresher-lag features)."""
        horizons = range(1, (SHORT_HORIZON if short else self.horizon) + 1)
        xs, ys = [], []
        preds: dict[str, tuple[np.ndarray, float]] = {}
        first_target = origin - pd.Timedelta(days=WINDOW_DAYS - 1)
        for b in sorted(self.frames):
            d = self._design(self.frames[b], self.metas.get(b, BranchMeta()), origin)
            if d is None:
                continue
            n = len(d.days)
            pos = np.arange(n)
            target_ok = (d.days <= origin) & (d.days >= first_target) & ~np.isnan(d.values)
            rows = []
            for h in horizons:
                anchor = pos - h
                sc = np.where(anchor >= 0, d.scale[np.maximum(anchor, 0)], np.nan)
                ok = target_ok & (sc > 0)
                if ok.any():
                    xs.append(self._rows(d, pos[ok], sc[ok], h, short))
                    ys.append(d.values[ok] / sc[ok])
                rows.append(d.origin_pos + h)
            s0 = d.scale[d.origin_pos]
            if np.isfinite(s0) and s0 > 0:
                idx = np.array(rows)
                rows_h = [self._rows(d, idx[[h - 1]], np.array([s0]), h, short) for h in horizons]
                preds[b] = (np.vstack(rows_h), s0)
        X = np.vstack(xs) if xs else np.empty((0, 0))
        y = np.concatenate(ys) if ys else np.empty(0)
        return X, y, preds

    @staticmethod
    def _rows(d: _Design, idx: np.ndarray, sc: np.ndarray, h: int, short: bool = False) -> np.ndarray:
        """Feature rows of the days at idx forecast h days ahead; sc: each row's anchor scale. Day-indexed lags are
        at least h days back; the anchor features are read at idx - h."""
        anchor = idx - h
        cols = [np.full(len(idx), float(h)), d.plain_features[idx]]
        if short:
            assert d.short_features is not None and d.mean_at is not None
            cols += [d.short_features[idx] / sc[:, None], _at(d.mean_at, anchor) / sc]
        else:
            cols.append(d.value_features[idx] / sc[:, None])
        if d.roll_at is not None and d.mean_at is not None:
            roll = _at(d.roll_at, anchor)
            first = -(-h // 7)  # the first same weekday on or before the anchor is `first` weeks back
            same = np.column_stack([_at(d.values, idx - 7 * (first + k)) for k in range(SAME_WEEKDAY_WEEKS)])
            n = (~np.isnan(same)).sum(axis=1)
            wd = np.where(n > 0, np.nansum(same, axis=1) / np.maximum(n, 1), np.nan)
            with np.errstate(invalid="ignore", divide="ignore"):
                ratio = _at(d.mean_at, anchor) / roll[:, 0]
            cols += [roll / sc[:, None], ratio, wd / sc]
        return np.column_stack(cols).astype(np.float32)

    def _fit(
        self, objective: str, X: np.ndarray, y: np.ndarray, preds: dict[str, tuple[np.ndarray, float]]
    ) -> dict[str, np.ndarray]:
        """branch -> H points; empty when too few training rows (every branch then skips that origin)."""
        if len(y) < MIN_TRAIN_ROWS or not preds:
            return {}
        with requires_package("lightgbm"):
            import lightgbm as lgb

        params = dict(LGBM_PARAMS)
        if objective.startswith("tweedie_"):
            params.update(objective="tweedie", tweedie_variance_power=float(objective.split("_", 1)[1]))
        model = lgb.LGBMRegressor(**params)
        model.fit(X, y, categorical_feature=[1])  # column 1: weekday
        names = list(preds)
        out = np.asarray(model.predict(np.vstack([preds[b][0] for b in names]))).reshape(len(names), -1)
        return {b: out[i] * preds[b][1] for i, b in enumerate(names)}
