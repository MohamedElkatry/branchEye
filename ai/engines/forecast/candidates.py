"""F2 candidate models: statistical (AutoETS, Theta, AutoARIMA) and experimental ML (LightGBM on a detrended
target, Ridge regression on a trend + weekly Fourier terms). Wrapped as ForecastModel in models.py.

Each one follows the forecaster contract of baselines.py (only usable history up to the cutoff goes in) and
ends with baselines.finish (finite, non-negative, 0 on declared closed weekdays). Every fit is deterministic:
fixed search spaces chosen by AIC, fixed seeds, one thread.

These models need a regular daily series, which the usable history is not (missing and partial days are left
out). regular_series builds one and is explicit about it:
  - a declared closed weekday is 0 (declared, so a true zero),
  - any other gap gets the last EARLIER usable value of the same weekday, from before the window too (never 0:
    missing data is not a zero; never a later value: forward-fill only, CLAUDE.md rule 6),
  - a weekday with no value in the whole history (e.g. an undeclared weekly closure) -> ModelError (as v0.7.1);
    a weekday first seen inside the window is not filled from later: the series starts after it,
  - a weekday with no usable value of its own in the window -> ModelError (as v0.7.1),
  - fewer than min_days (the model's declared minimum, MIN_DAYS_FOR_MODELS by default) days left ->
    InsufficientHistory (a skip at that origin, not a failed fold); more than MAX_FILLED_SHARE filled days in the
    series the model trains on -> ModelError (a failed fold, as before).
"""

from __future__ import annotations

import itertools
import warnings

import numpy as np
import pandas as pd

from engines.base import requires_package
from engines.forecast import calendar_features as cf
from engines.forecast.baselines import InsufficientHistory, ModelError, finish, future_dates
from engines.forecast.data_checks import MIN_DAYS_FOR_MODELS
from engines.forecast.metrics import SEASON

MODEL_WINDOW_DAYS = 365  # statistical / ML models train on at most the last year
MAX_FILLED_SHARE = 0.2
LGBM_MIN_DAYS = 98  # 14-day level lag + 28-day level + 28-day ratio lag + 4 weeks of rows to learn from
ARIMA_ORDERS = tuple(itertools.product((0, 1), (0, 1)))  # (p, q) searched; SARIMA(p,0,q)(0,1,1)7 + constant
LGBM_LAGS = (14, 21, 28)  # >= the 14-day horizon: every feature is known at the cutoff (direct, no recursion)
LEVEL_DAYS = 28
LEVEL_LAG = 14
RIDGE_WINDOW_DAYS = 84
FOURIER_TERMS = 3


def regular_series(
    trusted: pd.Series,
    closed_weekdays: list[int],
    cutoff: pd.Timestamp,
    max_days: int = MODEL_WINDOW_DAYS,
    min_days: int = MIN_DAYS_FOR_MODELS,
    events: pd.DatetimeIndex | None = None,
) -> pd.Series:
    """A gap-free daily series ending at the cutoff (see module doc). Forward-fill only (CLAUDE.md rule 6).
    min_days must equal the calling model's ForecastModel.min_history_days (models.py).
    events: calendar days left out of the fit (day classes, step 4); filled forward like a gap, but they had a value,
    so they count as the day's own value for the weekday and filled-share rules."""
    h = trusted[trusted.index <= cutoff].dropna().sort_index()
    had_value = h.index
    if events is not None and len(events):
        h = h[~h.index.isin(events)]
    if h.empty:
        raise InsufficientHistory("no usable history before the cutoff")
    if set(range(7)) - set(closed_weekdays) - set(h.index.day_of_week):  # e.g. an undeclared weekly closure
        raise ModelError("a weekday has no usable value at all in the history")
    start = max(h.index.min(), cutoff - pd.Timedelta(days=max_days - 1))
    days = pd.date_range(start, cutoff, freq="D")
    y = h.reindex(days).astype(float)
    y[days.day_of_week.isin(closed_weekdays)] = 0.0
    own = y.notna() | pd.Series(days.isin(had_value), index=days)  # own value (or a declared closed 0)
    weekday = pd.Series(days.day_of_week, index=days)
    before = h[h.index < start]  # seed: the last value of each weekday before the window (still forward)
    y = y.groupby(weekday).ffill().fillna(weekday.map(before.groupby(before.index.day_of_week).last()))
    if y.isna().any():  # a weekday first seen later in the window: start after it, never back-fill
        y = y[y.index > y.index[y.isna()].max()]
    # failures first (v0.7.1 rules), then the skip: a series both gappy and short stays a failed fold
    if not own[y.index].groupby(y.index.day_of_week).any().all():  # as v0.7.1: no stale copies of one old value
        raise ModelError("a weekday has no usable value at all in the window")
    if (~own[y.index]).mean() > MAX_FILLED_SHARE:
        raise ModelError(f"more than {MAX_FILLED_SHARE:.0%} of the days the model trains on have no usable value")
    if len(y) < min_days:
        raise InsufficientHistory(f"fewer than {min_days} days once every weekday is known from the past")
    return pd.Series(y.to_numpy(), index=pd.DatetimeIndex(y.index, freq="D"))


def _quiet_fit(fit):
    """statsmodels warns on every non-converged fit; the AIC choice and the backtest judge the result."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        try:
            return fit()
        except (ValueError, ArithmeticError, np.linalg.LinAlgError) as exc:
            raise ModelError(f"fit failed: {exc}") from exc


def _day_classes(
    trusted: pd.Series, cutoff: pd.Timestamp, horizon: int, calendar: pd.DataFrame | None
) -> tuple[pd.DatetimeIndex | None, pd.Series]:
    """(past days to leave out of the fit, factor per forecast day). Only classes with a learned factor are used
    (calendar_features.event_factors); without a calendar nothing changes."""
    ones = pd.Series(1.0, index=future_dates(cutoff, horizon))
    if calendar is None:
        return None, ones
    classes = cf.day_class(calendar)
    factors = cf.event_factors(trusted, classes, cutoff)
    if not factors:
        return None, ones
    known = classes[classes.isin(list(factors))]
    events = known.index[known.index <= cutoff]
    future = classes.reindex(ones.index)
    return events, future.map(factors).fillna(1.0).astype(float)


def _with_factors(fc: pd.DataFrame, factors: pd.Series) -> pd.DataFrame:
    if (factors == 1.0).all():
        return fc
    return fc.assign(point=fc["point"] * factors.reindex(fc.index).fillna(1.0).to_numpy())


def auto_ets(
    trusted: pd.Series,
    closed_weekdays: list[int],
    cutoff: pd.Timestamp,
    horizon: int,
    calendar: pd.DataFrame | None = None,
) -> pd.DataFrame:
    """ETS with additive error and additive weekly season; trend none or additive damped, chosen by AIC. With a
    calendar, event days are day classes (calendar_features)."""
    with requires_package("statsmodels"):
        from statsmodels.tsa.exponential_smoothing.ets import ETSModel

    events, factors = _day_classes(trusted, cutoff, horizon, calendar)
    y = regular_series(trusted, closed_weekdays, cutoff, events=events)
    best = None
    for trend, damped in ((None, False), ("add", True)):
        res = _quiet_fit(
            lambda t=trend, d=damped: ETSModel(
                y, error="add", trend=t, damped_trend=d, seasonal="add", seasonal_periods=SEASON
            ).fit(disp=False, maxiter=200)
        )
        if best is None or res.aic < best.aic:
            best = res
    assert best is not None
    return _with_factors(finish(best.forecast(horizon).to_numpy(), cutoff, horizon, closed_weekdays), factors)


def theta(
    trusted: pd.Series,
    closed_weekdays: list[int],
    cutoff: pd.Timestamp,
    horizon: int,
    calendar: pd.DataFrame | None = None,
) -> pd.DataFrame:
    """The Theta method on a series with the weekly pattern removed additively (zeros allowed). With a calendar,
    event days are day classes (calendar_features)."""
    with requires_package("statsmodels"):
        from statsmodels.tsa.forecasting.theta import ThetaModel

    events, factors = _day_classes(trusted, cutoff, horizon, calendar)
    y = regular_series(trusted, closed_weekdays, cutoff, events=events)
    res = _quiet_fit(lambda: ThetaModel(y, period=SEASON, deseasonalize=True, method="additive").fit())
    return _with_factors(finish(res.forecast(horizon).to_numpy(), cutoff, horizon, closed_weekdays), factors)


def _exog(calendar: pd.DataFrame | None, y: pd.Series, horizon: int) -> pd.DataFrame | None:
    """Calendar dummies for the training days and the horizon, weekly differenced like the series; a dummy with
    fewer than MIN_EVENT_DAYS days in the training window (or no change after differencing) is dropped."""
    if calendar is None:
        return None
    days = y.index.append(future_dates(y.index[-1], horizon))
    x = calendar.reindex(days)[list(cf.EVENT_COLUMNS)]
    if x.isna().any().any():
        raise ModelError("calendar does not cover the training window and horizon")
    dx = (x - x.shift(SEASON)).iloc[SEASON:].astype(float)
    train = dx.index <= y.index[-1]
    keep = [c for c in dx.columns if x.loc[y.index, c].sum() >= cf.MIN_EVENT_DAYS and dx.loc[train, c].any()]
    return dx[keep] if keep else None


def auto_arima(
    trusted: pd.Series,
    closed_weekdays: list[int],
    cutoff: pd.Timestamp,
    horizon: int,
    calendar: pd.DataFrame | None = None,
) -> pd.DataFrame:
    """SARIMA(p,0,q)(0,1,1)7 with a constant, (p, q) from ARIMA_ORDERS by AIC; with a calendar, a regression on
    its dummies with SARIMA errors.

    Fitted on the weekly-differenced series (simple differencing, much faster); the forecast is turned back into
    sales with y[t] = z[t] + y[t-7], using earlier forecast days where t-7 is past the cutoff. With dummies, the
    series and the dummies are differenced first and the same seasonal MA(1) is fitted on the differences."""
    with requires_package("statsmodels"):
        from statsmodels.tsa.statespace.sarimax import SARIMAX

    y = regular_series(trusted, closed_weekdays, cutoff)
    dx = _exog(calendar, y, horizon)
    z = (y - y.shift(SEASON)).iloc[SEASON:]
    best = None
    for p, q in ARIMA_ORDERS:
        if dx is None:
            fit = lambda p=p, q=q: SARIMAX(  # noqa: E731
                y, order=(p, 0, q), seasonal_order=(0, 1, 1, SEASON), trend="c", simple_differencing=True
            ).fit(disp=False, maxiter=50)
        else:
            fit = lambda p=p, q=q: SARIMAX(  # noqa: E731
                z, exog=dx.loc[z.index], order=(p, 0, q), seasonal_order=(0, 0, 1, SEASON), trend="c"
            ).fit(disp=False, maxiter=50)
        res = _quiet_fit(fit)
        if best is None or res.aic < best.aic:
            best = res
    assert best is not None
    future = dx.index > cutoff if dx is not None else None
    diffs = np.asarray(best.forecast(horizon) if dx is None else best.forecast(horizon, exog=dx[future]), dtype=float)
    path = list(y.to_numpy())
    for z in diffs:
        path.append(z + path[-SEASON])
    return finish(path[-horizon:], cutoff, horizon, closed_weekdays)


def _level(y: pd.Series) -> pd.Series:
    """Mean of LEVEL_DAYS days ending LEVEL_LAG days before each day: known at the cutoff for every horizon."""
    return y.shift(LEVEL_LAG).rolling(LEVEL_DAYS, min_periods=LEVEL_DAYS).mean()


def lightgbm_detrended(
    trusted: pd.Series,
    closed_weekdays: list[int],
    cutoff: pd.Timestamp,
    horizon: int,
    calendar: pd.DataFrame | None = None,
) -> pd.DataFrame:
    """LightGBM on sales / recent level (the trend divided out), with the weekday and same-weekday ratios 14, 21
    and 28 days back, plus the calendar dummies when given (never day of month). Direct: every feature of a forecast
    day is known at the cutoff, so nothing is fed back."""
    with requires_package("lightgbm"):
        import lightgbm as lgb

    if horizon > min(LGBM_LAGS) or horizon > LEVEL_LAG:
        raise ModelError("horizon longer than the shortest lag")
    y = regular_series(trusted, closed_weekdays, cutoff, min_days=LGBM_MIN_DAYS)
    days = y.index.append(future_dates(cutoff, horizon))
    full = pd.Series(np.r_[y.to_numpy(), np.full(horizon, np.nan)], index=days)
    level = _level(full)
    ratio = full / level.where(level > 0)
    X = pd.DataFrame({"weekday": days.day_of_week, **{f"ratio_lag{k}": ratio.shift(k) for k in LGBM_LAGS}}, index=days)
    if calendar is not None:
        events = calendar.reindex(days)[list(cf.EVENT_COLUMNS)]
        if events.isna().any().any():
            raise ModelError("calendar does not cover the training window and horizon")
        X = X.join(events.astype(int))
    train = X.index <= cutoff
    ok = train & ratio.notna().to_numpy() & X.notna().all(axis=1).to_numpy()
    if ok.sum() < 4 * SEASON:
        raise ModelError("too few training rows after the lags")
    model = lgb.LGBMRegressor(
        n_estimators=200,
        learning_rate=0.05,
        num_leaves=15,
        min_child_samples=10,
        random_state=0,
        n_jobs=1,
        deterministic=True,
        force_row_wise=True,
        verbose=-1,
    )
    model.fit(X[ok], ratio[ok], categorical_feature=["weekday"])
    future = X[~train]
    if future.isna().any().any() or level[~train].isna().any():
        raise ModelError("features unknown for a forecast day")
    return finish(model.predict(future) * level[~train].to_numpy(), cutoff, horizon, closed_weekdays)


def ridge_fourier(trusted: pd.Series, closed_weekdays: list[int], cutoff: pd.Timestamp, horizon: int) -> pd.DataFrame:
    """Ridge regression on a linear trend and FOURIER_TERMS weekly sine/cosine pairs, last RIDGE_WINDOW_DAYS."""
    with requires_package("sklearn"):
        from sklearn.linear_model import Ridge

    y = regular_series(trusted, closed_weekdays, cutoff, max_days=RIDGE_WINDOW_DAYS)
    t = np.arange(len(y) + horizon, dtype=float)

    def features(steps: np.ndarray) -> np.ndarray:
        cols = [steps / len(y)]
        for k in range(1, FOURIER_TERMS + 1):
            cols += [np.sin(2 * np.pi * k * steps / SEASON), np.cos(2 * np.pi * k * steps / SEASON)]
        return np.column_stack(cols)

    model = Ridge(alpha=1.0).fit(features(t[: len(y)]), y.to_numpy())
    return finish(model.predict(features(t[len(y) :])), cutoff, horizon, closed_weekdays)
