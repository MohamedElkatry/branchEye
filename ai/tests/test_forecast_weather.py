"""Weather features for the pooled model (engines/forecast/weather.py, BE_FORECAST_WEATHER, off by default).

SYNTHETIC data: these check the mechanics (aggregation, unknown never 0, the switch, the design matrix), not accuracy.
"""

from __future__ import annotations

from dataclasses import replace

import numpy as np
import pandas as pd
import pytest

from engines.forecast import pooled as pl
from engines.forecast import weather as wx
from engines.forecast.closures import BranchMeta

pytest.importorskip("lightgbm")


def _hourly(day: str, temps: dict[int, float], precip: dict[int, float]) -> pd.DataFrame:
    hours = sorted(set(temps) | set(precip))
    return pd.DataFrame(
        {
            "date": pd.Timestamp(day),
            "hour": hours,
            "temp": [temps.get(h, np.nan) for h in hours],
            "precip": [precip.get(h, np.nan) for h in hours],
        }
    )


def test_off_by_default_and_in_the_options() -> None:
    assert pl.options_from({}).weather is False
    assert pl.options_from({"BE_FORECAST_WEATHER": "1"}).weather is True
    assert "weather" in pl.settings()["options"]  # in the config hash with the pooled model


def test_daily_from_hourly_uses_trading_hours_and_counts_trace_as_wet() -> None:
    h = _hourly("2024-01-01", {3: 99.0, 8: 40.0, 12: 50.0, 23: 99.0}, {3: 1.0, 8: 0.0, 12: -1.0, 23: 1.0})
    d = wx.daily_from_hourly(h)
    row = d.loc[pd.Timestamp("2024-01-01")]
    assert row["temp_max"] == 50.0  # hours outside the trading window (3, 23) are ignored
    assert row["precip"] == 0.0  # trace (-1, NOAA ISD) adds no amount
    assert row["wet_hours"] == 1.0  # ... but is a wet hour


def test_a_day_without_readings_is_unknown_never_zero() -> None:
    h = pd.concat([_hourly("2024-01-01", {10: 50.0}, {10: 0.1}), _hourly("2024-01-03", {10: 60.0}, {})])
    d = wx.daily_from_hourly(h)
    assert pd.Timestamp("2024-01-02") not in d.index  # no row: unknown
    assert np.isnan(d.loc[pd.Timestamp("2024-01-03"), "precip"])  # no precipitation reading: unknown, not 0
    cols = wx.columns_for(BranchMeta(weather=d), pd.date_range("2024-01-01", "2024-01-03"))
    assert len(cols) == len(wx.COLUMNS)
    assert np.isnan(cols[0][1])  # the missing day is NaN in the features


def test_temperature_anomaly_looks_back_only() -> None:
    days = pd.date_range("2024-01-01", periods=40)
    d = pd.DataFrame({"temp_max": np.arange(40.0), "precip": 0.0, "wet_hours": 0.0}, index=days)
    cols = dict(zip(wx.COLUMNS, wx.columns_for(BranchMeta(weather=d), days), strict=True))
    # day 30: its temperature minus the mean of the 28 days before it (days 2..29), never the day itself or later
    assert cols["temp_anomaly"][30] == pytest.approx(30.0 - np.arange(2.0, 30.0).mean())


def test_no_weather_gives_nan_columns() -> None:
    cols = wx.columns_for(BranchMeta(), pd.date_range("2024-01-01", periods=5))
    assert all(np.isnan(c).all() for c in cols)


def _frames_and_metas(n: int = 3) -> tuple[dict[str, pd.DataFrame], dict[str, BranchMeta]]:
    days = pd.date_range("2023-01-01", "2024-03-31")
    rng = np.random.default_rng(5)
    rain = (rng.random(len(days)) < 0.25).astype(float)
    weather = pd.DataFrame(
        {"temp_max": 60 + 20 * np.sin(np.arange(len(days)) / 58), "precip": rain * 0.3, "wet_hours": rain * 4},
        index=days,
    )
    frames, metas = {}, {}
    for i in range(n):
        y = (200 + 30 * i) * (1 - 0.35 * rain) * rng.normal(1, 0.03, len(days))
        frames[f"b{i}"] = pd.DataFrame(
            {"value": y, "lines": 10.0, "positive_amount": y, "negative_amount": 0.0, "first_hour": 8.0,
             "last_hour": 20.0},
            index=days,
        )  # fmt: skip
        metas[f"b{i}"] = BranchMeta(country="US", weather=weather)
    return frames, metas


def test_the_switch_adds_the_weather_columns_to_the_design() -> None:
    frames, metas = _frames_and_metas()
    origin = pd.Timestamp("2024-03-01")
    off = pl.PooledLightGBM(frames, metas, options=pl.PooledOptions(tweedie=False))
    on = pl.PooledLightGBM(frames, metas, options=pl.PooledOptions(tweedie=False, weather=True))
    d_off, d_on = (m._design(frames["b0"], metas["b0"], origin) for m in (off, on))
    assert d_off is not None and d_on is not None
    assert d_on.plain_features.shape[1] == d_off.plain_features.shape[1] + len(wx.COLUMNS)


def test_weather_helps_when_sales_follow_the_rain() -> None:
    """Synthetic: rain cuts sales by 35%. With the (observed) weather the pooled model forecasts better."""
    frames, metas = _frames_and_metas()
    errors = {}
    for weather in (False, True):
        model = pl.PooledLightGBM(frames, metas, options=pl.PooledOptions(tweedie=False, weather=weather))
        err = []
        for origin in pd.date_range("2024-01-07", "2024-03-10", freq="7D"):
            pts = model.points("b1", origin)
            actual = frames["b1"]["value"].loc[origin + pd.Timedelta(days=1) : origin + pd.Timedelta(days=14)]
            err.append(np.abs(pts - actual.to_numpy()).mean())
        errors[weather] = float(np.mean(err))
    assert errors[True] < 0.8 * errors[False]


def test_meta_with_weather_still_compares_and_hashes() -> None:
    frames, metas = _frames_and_metas(1)
    meta = metas["b0"]
    assert meta == replace(meta, weather=None)  # weather is data, not part of the branch's identity
    hash(meta)
