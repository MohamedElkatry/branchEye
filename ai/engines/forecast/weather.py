"""Daily weather features for the pooled model (BE_FORECAST_WEATHER=1, off by default; CHANGELOG, engine 0.13.0).

Canonical input, nothing source-specific: hourly readings (date, hour, temp, precip) per branch, turned into one row
per day here. Only the benchmark fills `BranchMeta.weather` today (Sandwich: NOAA hourly readings at each store's
station); .NET sends no weather and has no contract for it, so in production the switch changes nothing.

    temp_max      highest temperature in the trading hours (TRADING_HOURS)
    temp_anomaly  temp_max minus the mean temp_max of the 28 days before (looks back only)
    precip        precipitation in the trading hours (trace counts 0)
    wet_hours     trading hours with any precipitation, trace included

A day without readings is unknown (NaN), never 0; so is a day's precipitation when no hour reports it.

The pooled model reads the weather for every day of its design, the forecast days included. Fed the OBSERVED weather
(as the benchmark does), the gain it measures is an upper bound: a live forecast would use a weather forecast, which
is less accurate.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import numpy as np
import pandas as pd

if TYPE_CHECKING:
    from engines.forecast.closures import BranchMeta

TRADING_HOURS = (6, 21)  # inclusive, local time: a quick-service day; fixed before the first run, not tuned
ANOMALY_DAYS = 28
TRACE = -1.0  # NOAA ISD-Lite code for a trace of precipitation
COLUMNS = ("temp_max", "temp_anomaly", "precip", "wet_hours")


def daily_from_hourly(hourly: pd.DataFrame) -> pd.DataFrame:
    """Hourly readings (date, hour, temp, precip; NaN = no reading) -> one row per day with readings, indexed by
    date: temp_max, precip, wet_hours."""
    lo, hi = TRADING_HOURS
    h = hourly[(hourly["hour"] >= lo) & (hourly["hour"] <= hi)].copy()
    h["date"] = pd.to_datetime(h["date"]).dt.normalize()
    reported = h["precip"].notna()
    h["amount"] = h["precip"].where(h["precip"] != TRACE, 0.0)
    h["wet"] = ((h["precip"] > 0) | (h["precip"] == TRACE)).astype(float).where(reported)
    g = h.groupby("date")
    out = pd.DataFrame(
        {
            "temp_max": g["temp"].max(),
            "precip": g["amount"].sum(min_count=1),
            "wet_hours": g["wet"].sum(min_count=1),
        }
    )
    return out.sort_index()


def columns_for(meta: BranchMeta, days: pd.DatetimeIndex) -> list[np.ndarray]:
    """The COLUMNS on `days` (all NaN without weather)."""
    if meta.weather is None:
        return [np.full(len(days), np.nan) for _ in COLUMNS]
    w = meta.weather
    full = w.reindex(w.index.union(days))  # the anomaly needs the days before the first design day too
    temp = full["temp_max"]
    before = temp.shift(1).rolling(ANOMALY_DAYS, min_periods=ANOMALY_DAYS // 2).mean()
    cols = {"temp_max": temp, "temp_anomaly": temp - before, "precip": full["precip"], "wet_hours": full["wet_hours"]}
    return [cols[c].reindex(days).to_numpy(dtype=float) for c in COLUMNS]
