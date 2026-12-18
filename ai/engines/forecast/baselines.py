"""Baseline forecasters (wrapped as ForecastModel in models.py). Every candidate model must beat these in
the backtest to be used (F2-F3).

A forecaster gets ONLY what is known at the cutoff:
    trusted          date -> value of the branch's usable days up to the cutoff (normal days and genuine zeros,
                     see data_checks.classify_days)
    closed_weekdays  weekdays .NET DECLARES closed (never inferred from empty POS days)
and returns one row per future day (index = date) with `point`, plus the trace of where the value came from.
"""

from __future__ import annotations

from datetime import date

import numpy as np
import pandas as pd

from engines.forecast.metrics import SEASON

ROLLING_DAYS = 7


class ModelError(ValueError):
    """A model could not produce a valid forecast at this origin (too little or too gappy history, a fit that
    did not converge, non-finite output). The backtest records it as a failed fold for that model only."""


class InsufficientHistory(ModelError):
    """Too little regular history for this model at this origin. Like a short usable history, it is a skip, not a
    failure: the backtest does not count it as a failed fold (a failed fold makes the model ineligible)."""


def future_dates(cutoff: pd.Timestamp, horizon: int) -> pd.DatetimeIndex:
    return pd.date_range(cutoff + pd.Timedelta(days=1), periods=horizon, freq="D")


def weekday_history(trusted: pd.Series, cutoff: pd.Timestamp) -> tuple[dict[int, pd.Series], float]:
    """Usable values at or before the cutoff grouped by weekday, plus the mean of the last 7 usable days (the
    fallback for a weekday never seen). Raises ValueError when nothing usable is known."""
    h = trusted[trusted.index <= cutoff].dropna().sort_index()
    if h.empty:
        raise ValueError("no usable history before the cutoff")
    return {int(wd): g for wd, g in h.groupby(h.index.day_of_week)}, float(h.iloc[-SEASON:].mean())


def seasonal_naive(trusted: pd.Series, closed_weekdays: list[int], cutoff: pd.Timestamp, horizon: int) -> pd.DataFrame:
    """Each future day = the most recent usable value on the same weekday, at or before the cutoff.

    method: last_week      the latest same weekday before the cutoff was usable
            earlier_week   it was missing / partial / zero, so an earlier week was used
            declared_closed_weekday  .NET declares the branch closed on that weekday -> 0
            recent_mean    that weekday was never usable -> mean of the last 7 usable days
    """
    by_weekday, recent_mean = weekday_history(trusted, cutoff)
    rows: list[tuple[pd.Timestamp, float, str, date | None, float | None]] = []
    for d in future_dates(cutoff, horizon):
        wd = int(d.day_of_week)
        if wd in closed_weekdays:
            rows.append((d, 0.0, "declared_closed_weekday", None, None))
            continue
        same = by_weekday.get(wd)
        if same is None or same.empty:
            rows.append((d, recent_mean, "recent_mean", None, None))
            continue
        src = same.index[-1]
        latest_same_weekday = cutoff - pd.Timedelta(days=(int(cutoff.day_of_week) - wd) % 7)
        method = "last_week" if src == latest_same_weekday else "earlier_week"
        rows.append((d, float(same.iloc[-1]), method, src.date(), float(same.iloc[-1])))
    out = pd.DataFrame(rows, columns=["date", "point", "method", "source_date", "source_value"])
    return out.set_index("date")


def weekday_mean(
    trusted: pd.Series, closed_weekdays: list[int], cutoff: pd.Timestamp, horizon: int, weeks: int = 4
) -> pd.DataFrame:
    """Each future day = mean of the last `weeks` usable values on the same weekday. A smoother baseline."""
    by_weekday, recent_mean = weekday_history(trusted, cutoff)
    points = []
    for d in future_dates(cutoff, horizon):
        wd = int(d.day_of_week)
        if wd in closed_weekdays:
            points.append(0.0)
        else:
            same = by_weekday.get(wd)
            points.append(float(same.iloc[-weeks:].mean()) if same is not None and not same.empty else recent_mean)
    return pd.DataFrame({"point": points}, index=future_dates(cutoff, horizon))


def finish(
    points: np.ndarray | list[float], cutoff: pd.Timestamp, horizon: int, closed_weekdays: list[int]
) -> pd.DataFrame:
    """The common output rule for untraced models: one finite, non-negative point per future day, and 0 on a
    weekday .NET declares closed. Raises ModelError on anything else."""
    days = future_dates(cutoff, horizon)
    values = np.asarray(points, dtype=float)
    if values.shape != (horizon,) or not np.isfinite(values).all():
        raise ModelError("forecast is not one finite value per day")
    values = np.where(days.day_of_week.isin(closed_weekdays), 0.0, np.clip(values, 0.0, None))
    return pd.DataFrame({"point": values}, index=days)


def _history(trusted: pd.Series, cutoff: pd.Timestamp) -> pd.Series:
    h = trusted[trusted.index <= cutoff].dropna().sort_index()
    if h.empty:
        raise ValueError("no usable history before the cutoff")
    return h


def naive(trusted: pd.Series, closed_weekdays: list[int], cutoff: pd.Timestamp, horizon: int) -> pd.DataFrame:
    """Every future day = the last usable value."""
    h = _history(trusted, cutoff)
    return finish([float(h.iloc[-1])] * horizon, cutoff, horizon, closed_weekdays)


def rolling_average(
    trusted: pd.Series, closed_weekdays: list[int], cutoff: pd.Timestamp, horizon: int, days: int = ROLLING_DAYS
) -> pd.DataFrame:
    """Every future day = the mean of the last `days` usable values (no weekday pattern)."""
    h = _history(trusted, cutoff)
    return finish([float(h.iloc[-days:].mean())] * horizon, cutoff, horizon, closed_weekdays)


def drift(trusted: pd.Series, closed_weekdays: list[int], cutoff: pd.Timestamp, horizon: int) -> pd.DataFrame:
    """The last usable value plus the average change per day between the first and the last usable day,
    extended by the number of days from the last usable day."""
    h = _history(trusted, cutoff)
    first, last = h.index[0], h.index[-1]
    span = (last - first).days
    slope = (float(h.iloc[-1]) - float(h.iloc[0])) / span if span > 0 else 0.0
    steps = np.array([(d - last).days for d in future_dates(cutoff, horizon)], dtype=float)
    return finish(float(h.iloc[-1]) + slope * steps, cutoff, horizon, closed_weekdays)
