"""Anomaly engine: unusual sales days (M3 insights). Feeds the insight builder through signals (`unusual_day`).

    BE_INSIGHTS_ANOMALY   "1" (default): on. "0": skipped.

Per branch, on each final trading day (not a missing day, not a declared closed day, inside the data the source
confirms complete):
  expected  the served forecast for that day, when one was published before it (read back through C-006, the
            latest forecast whose training cutoff is before the day), else the median of the same weekday over
            the previous SAME_WEEKDAYS weeks (trading days only, at least MIN_SAME_WEEKDAYS of them);
  residual  actual - expected;
  robust z  0.6745 x (residual - median) / MAD, the median and MAD of the branch's residuals over the previous
            SCALE_DAYS days (Iglewicz & Hoaglin); at least MIN_HISTORY_DAYS residuals. |z| >= Z_FLAG flags the day.
Consecutive flagged days in the same direction are one event, so one signal: its period is the run of days, observed
and expected are their totals. Only events ending in the last LOOKBACK_DAYS of the snapshot are reported.
Signals only: the `alerts` result shape is not in the .NET contract yet, so nothing is published from here.
"""

from __future__ import annotations

import os
import warnings
from collections import defaultdict
from collections.abc import Iterable, Mapping
from typing import Any

import numpy as np
import pandas as pd

from contracts.common import Period, Scope
from contracts.signals import Signal
from engines.base import Engine, EngineOutput, RunContext
from engines.forecast.closures import branch_meta

ENABLED = os.environ.get("BE_INSIGHTS_ANOMALY", "1").strip() != "0"
SAME_WEEKDAYS = 8
MIN_SAME_WEEKDAYS = 4
SCALE_DAYS = 56
MIN_HISTORY_DAYS = 28
Z_FLAG = 3.5
Z_HIGH = 5.0
LOOKBACK_DAYS = 91
FORECAST_HORIZON_DAYS = 28  # a forecast issued this long before the scored days can still cover them
MAD_TO_SIGMA = 0.6745


def served_forecasts(published: Iterable[Mapping[str, Any]]) -> dict[tuple[str, pd.Timestamp], float]:
    """(branch, day) -> the point of the latest published net_sales forecast made before that day (its training
    cutoff is earlier). Results are read oldest first, so a later forecast replaces an earlier one."""
    out: dict[tuple[str, pd.Timestamp], float] = {}
    for res in published:
        if res.get("target", "net_sales") != "net_sales":
            continue
        cutoffs = {
            str(b["branch_id"]): pd.Timestamp(b["training_cutoff"])
            for b in res.get("branches", [])
            if b.get("training_cutoff")
        }
        for p in res.get("points", []):
            branch, day, point = str(p.get("branch_id")), pd.Timestamp(p.get("date")), p.get("point")
            if point is not None and branch in cutoffs and day > cutoffs[branch]:
                out[(branch, day)] = float(point)
    return out


def _rolling_mad(values: pd.Series, centre: pd.Series) -> pd.Series:
    """MAD of each trailing SCALE_DAYS window of `values` (NaN ignored) around that window's median `centre`, NaN
    where the window holds fewer than MIN_HISTORY_DAYS values: rolling(...).apply(mad) without a Python call a day."""
    x = np.concatenate([np.full(SCALE_DAYS - 1, np.nan), values.to_numpy(dtype=float)])
    w = np.lib.stride_tricks.sliding_window_view(x, SCALE_DAYS)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)  # an all-NaN window: NaN, as wanted
        mad = np.nanmedian(np.abs(w - centre.to_numpy(dtype=float)[:, None]), axis=1)
    return pd.Series(np.where(np.isfinite(w).sum(axis=1) >= MIN_HISTORY_DAYS, mad, np.nan), index=values.index)


def score_branch(daily: pd.DataFrame, closed: set[pd.Timestamp], served: Mapping[pd.Timestamp, float]) -> pd.DataFrame:
    """One branch's days (business_date, net_sales, is_missing_day, is_final) with expected, basis and z."""
    d = daily.sort_values("business_date").set_index("business_date")
    d = d.reindex(pd.date_range(d.index.min(), d.index.max(), freq="D"))  # the grid is daily; be sure of it
    trading = ~d["is_missing_day"].fillna(True).astype(bool) & ~d.index.isin(list(closed))
    actual = d["net_sales"].where(trading)
    past = pd.concat([actual.shift(7 * k) for k in range(1, SAME_WEEKDAYS + 1)], axis=1)
    median = past.median(axis=1).where(past.notna().sum(axis=1) >= MIN_SAME_WEEKDAYS)
    forecast = pd.Series(served, dtype=float).reindex(d.index)
    expected = forecast.where(forecast.notna(), median)
    resid = actual - expected
    prior = resid.shift(1)
    centre = prior.rolling(SCALE_DAYS, min_periods=MIN_HISTORY_DAYS).median()
    scale = _rolling_mad(prior, centre)
    z = MAD_TO_SIGMA * (resid - centre) / scale.where(scale > 0)
    return pd.DataFrame(
        {
            "actual": actual,
            "expected": expected,
            "basis": np.where(forecast.notna(), "forecast", "same_weekday_median"),
            "z": z,
            "final": d["is_final"].fillna(False).astype(bool),
        }
    )


def events(scored: pd.DataFrame, since: pd.Timestamp) -> list[pd.DataFrame]:
    """Runs of consecutive flagged days with the same direction, ending on or after `since`."""
    flag = scored[(scored["z"].abs() >= Z_FLAG) & scored["final"]]
    sign = np.sign(flag["z"])
    new = (flag.index.to_series().diff() != pd.Timedelta(days=1)) | (sign != sign.shift())
    out = [g for _, g in flag.groupby(new.cumsum().to_numpy())]
    # no positive expected value: no percentage can be stated, and a zero baseline is not a usual level to depart from
    return [e for e in out if e.index.max() >= since and e["expected"].sum() > 0]


class AnomalyEngine(Engine):
    name = "anomaly"
    version = "0.1.0"
    depends_on = ("metrics",)
    optional_deps = ("forecast",)
    requires = ("sales",)
    result_kind = "alerts"

    def run(self, ctx: RunContext) -> EngineOutput:
        if not ENABLED:
            return EngineOutput(status="skipped", warnings=["anomaly: off (BE_INSIGHTS_ANOMALY=0)"])
        daily = ctx.marts.branch_daily
        metas = branch_meta(ctx.snapshot)
        served: defaultdict[str, dict[pd.Timestamp, float]] = defaultdict(dict)  # branch -> day -> point
        warnings: list[str] = []
        window_end = pd.Timestamp(ctx.snapshot.window[1])
        if ctx.results_reader is not None:
            since_issued = window_end - pd.Timedelta(days=SCALE_DAYS + LOOKBACK_DAYS + FORECAST_HORIZON_DAYS)
            try:
                published = ctx.results_reader.published_results(
                    "forecasts", target="net_sales", issued_from=since_issued.date().isoformat()
                )
                for (b, day), v in served_forecasts(published).items():
                    served[b][day] = v
            except Exception as exc:  # noqa: BLE001 (no published forecasts yet: the weekday median is used)
                warnings.append(f"anomaly: published forecasts not read ({type(exc).__name__}); weekday medians used")
        since = window_end - pd.Timedelta(days=LOOKBACK_DAYS - 1)
        signals: list[Signal] = []
        for branch, g in daily.groupby(daily["branch_id"].astype(str)):
            meta = metas.get(branch)
            days = pd.DatetimeIndex(g["business_date"])
            closed: set[pd.Timestamp] = set()
            if meta is not None:  # declared weekly closed days and closure dates, once per branch
                shut = days.weekday.isin(list(meta.closed_weekdays)) | days.normalize().isin(
                    [pd.Timestamp(d) for d in meta.closed_dates()]
                )
                closed = set(days[shut])
            scored = score_branch(g, closed, served.get(branch, {}))
            for e in events(scored, since):
                signals.append(self._signal(ctx, branch, e))
        return EngineOutput(signals=signals, warnings=warnings)

    def _signal(self, ctx: RunContext, branch: str, e: pd.DataFrame) -> Signal:
        observed, expected = float(e["actual"].sum()), float(e["expected"].sum())
        peak = float(e["z"].iloc[int(e["z"].abs().to_numpy().argmax())])
        return Signal(
            type="unusual_day",
            engine=self.name,
            engine_version=self.version,
            tenant_id=ctx.snapshot.tenant_id,
            scope=Scope(branch_id=branch),
            period=Period(start=e.index.min().date(), end=e.index.max().date()),
            metric="net_sales",
            observed=round(observed, 2),
            expected=round(expected, 2),
            severity="high" if abs(peak) >= Z_HIGH else "medium",
            details={
                "direction": "spike" if peak > 0 else "drop",
                "days": len(e),
                "peak_z": round(peak, 2),
                "pct_vs_expected": round((observed - expected) / expected * 100, 1),  # events() keeps expected > 0
                "basis": "forecast" if (e["basis"] == "forecast").any() else "same_weekday_median",
            },
            input_snapshot_id=ctx.snapshot.snapshot_id,
        )
