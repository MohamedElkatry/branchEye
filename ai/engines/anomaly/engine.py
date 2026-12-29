"""Anomaly engine: unusual sales days (M3 insights). Feeds the insight builder through signals (`unusual_day`).

    BE_INSIGHTS_ANOMALY   "1" (default): on. "0": skipped.

Per branch, on each final trading day (not a missing day, not a declared closed day, not a calendar day, inside the
data the source confirms complete):
  expected  the served forecast for that day, when one was published before it (read back through C-006, the
            forecast with the latest training cutoff before the day, whatever order they are read in), else the median
            of the latest SAME_WEEKDAYS comparable days of the same weekday (trading days of the same regime, below), at
            least MIN_SAME_WEEKDAYS of them and at most LOOK_BACK_WEEKS back (Ramadan and Eid fill six weeks: with only
            the last eight, a branch had no usual level for two months after Eid);
  residual  actual - expected;
  robust z  0.6745 x (residual - median) / MAD, the median and MAD of the branch's residuals over the previous
            SCALE_DAYS days (Iglewicz & Hoaglin); at least MIN_HISTORY_DAYS residuals. |z| >= Z_FLAG flags the day.
Calendar days (calendar_info) are expected trade, not news: the branch's declared public holidays; for Hijri
countries (HIJRI) both Eids from the eve to day 7 and the first day of Ramadan; for Saudi branches Founding Day and
National Day. They never enter a baseline and are reported only as an outage (below OUTAGE_SHARE of the expected
level: a POS that stopped on Eid). Ramadan is its own regime: its days are compared only with earlier Ramadan days of
the same weekday (at least MIN_RAMADAN_WEEKDAYS) and kept out of the other days' baselines, so a month at a lower
level is not a run of drops. Point in time: data/calendar.py with the Saudi overrides (moon sightings) known at the
snapshot's end, for Saudi branches only. A calendar that cannot be built is a warning, never a failed engine. The
forecast's calendar features are a separate switch and stay off.
Consecutive flagged days in the same direction are one event, so one signal: its period is the run of days, observed
and expected are their totals. Only events ending in the last LOOKBACK_DAYS of the snapshot are reported.
`data["judged"]`: per branch, the days that could be scored (a calendar day: checked for an outage). A day without an
expected level or a scale is not among them: nobody looked, which is not "nothing unusual".
Signals only: the alerts engine (engines/alerts) turns them into published alerts (C-040).
"""

from __future__ import annotations

import os
from datetime import date
import warnings
from collections import defaultdict
from collections.abc import Iterable, Mapping
from typing import Any

import numpy as np
import pandas as pd

from contracts import failures
from contracts.common import Period, Scope
from contracts.signals import Signal
from data import calendar as cal
from data.occasions import calendar_for
from engines.base import Engine, EngineOutput, RunContext
from engines.forecast.calendar_features import EID_GROUPS
from engines.forecast.closures import branch_meta

ENABLED = os.environ.get("BE_INSIGHTS_ANOMALY", "1").strip() != "0"
SAME_WEEKDAYS = 8
LOOK_BACK_WEEKS = 16
MIN_SAME_WEEKDAYS = 4
SCALE_DAYS = 56
MIN_HISTORY_DAYS = 28
MIN_DAILY_ORDERS = 10  # a branch below this many orders on a median trading day is too small for a sales alert (P2-1)
Z_FLAG = 3.5
Z_HIGH = 5.0
LOOKBACK_DAYS = 91
FORECAST_HORIZON_DAYS = 28  # a forecast issued this long before the scored days can still cover them
MAD_TO_SIGMA = 0.6745


NEVER = pd.Timestamp.min.tz_localize("UTC")


def _issued(created_at: Any) -> pd.Timestamp:
    """run.created_at as a UTC instant (a naive time is UTC); missing or unreadable sorts first."""
    try:
        t = pd.Timestamp(created_at)
    except (TypeError, ValueError):
        return NEVER
    if pd.isna(t):
        return NEVER
    return t.tz_localize("UTC") if t.tzinfo is None else t.tz_convert("UTC")


def served_forecasts(published: Iterable[Mapping[str, Any]]) -> dict[tuple[str, pd.Timestamp], float]:
    """(branch, day) -> the point of the published net_sales forecast with the latest training cutoff before that
    day. Chosen by cutoff, never by the order .NET returns the results in (C-006 promises no order); two results with
    the same cutoff (a rerun) are decided by the later run.created_at, then run_id, so the choice is deterministic."""
    best: dict[tuple[str, pd.Timestamp], tuple[tuple[pd.Timestamp, pd.Timestamp, str], float]] = {}
    for res in published:
        if res.get("target", "net_sales") != "net_sales":
            continue
        run = res.get("run") or {}
        issued, run_id = _issued(run.get("created_at")), str(run.get("run_id") or "")
        cutoffs = {
            str(b["branch_id"]): pd.Timestamp(b["training_cutoff"])
            for b in res.get("branches", [])
            if b.get("training_cutoff")
        }
        for p in res.get("points", []):
            branch, day, point = str(p.get("branch_id")), pd.Timestamp(p.get("date")), p.get("point")
            if point is None or branch not in cutoffs or day <= cutoffs[branch]:
                continue
            rank = (cutoffs[branch], issued, run_id)
            if (branch, day) not in best or rank > best[(branch, day)][0]:
                best[(branch, day)] = (rank, float(point))
    return {k: v for k, (_, v) in best.items()}


# the eve (0) and days 1 to 7: the forecast's Eid groups, from one definition
EID_DAYS = range(min(r.start for r in EID_GROUPS.values()), max(r.stop for r in EID_GROUPS.values()))
HIJRI = cal.HIJRI_HOLIDAY_COUNTRIES
OUTAGE_SHARE = 0.2  # a calendar day below this share of the usual level is still reported (a POS outage on Eid)
MIN_RAMADAN_WEEKDAYS = 2  # Ramadan days are compared with earlier Ramadan days of the same weekday, at least this many


def calendar_info(
    start: date, end: date, country: str | None, as_of: date
) -> tuple[set[pd.Timestamp], set[pd.Timestamp]]:
    """(calendar days, Ramadan days) for a branch in `country`, as known at `as_of` (module doc). Built only for
    Saudi Arabia and Hijri countries; Saudi moon-sighting overrides apply to Saudi branches only."""
    if country not in HIJRI:  # Saudi Arabia is one of them
        return set(), set()
    c = calendar_for(start, end, country, as_of)
    skip = pd.Series(False, index=c.index)
    if country == "SA":
        skip |= c["founding_day"].astype(bool) | c["national_day"].astype(bool)
    eid = c["eid_fitr_day"].fillna(c["eid_adha_day"])
    skip |= eid.isin(list(EID_DAYS)).fillna(False).astype(bool)
    skip |= (c["ramadan_day"] == 1).fillna(False).astype(bool)
    ramadan = c["ramadan_day"].notna()
    return set(c.index[skip.to_numpy()]), set(c.index[ramadan.to_numpy()])


def country_calendar(
    cache: dict[str | None, tuple[set[pd.Timestamp], set[pd.Timestamp]]],
    warnings: list[str],
    who: str,
    span: tuple[date, date],
    country: str | None,
) -> tuple[set[pd.Timestamp], set[pd.Timestamp]]:
    """calendar_info over `span` (as known at its end), once per country per run; a broken calendar table is a
    warning and an empty calendar, never a stopped engine."""
    if country not in cache:
        try:
            cache[country] = calendar_info(span[0], span[1], country, span[1])
        except Exception as exc:  # noqa: BLE001
            warnings.append(f"{who}: no calendar for {country} ({type(exc).__name__})")
            cache[country] = (set(), set())
    return cache[country]


def with_holidays(days: set[pd.Timestamp], holidays: Iterable[date]) -> set[pd.Timestamp]:
    """A branch's calendar days: its country's (calendar_info) plus its own declared holidays."""
    return days | {pd.Timestamp(h) for h in holidays}


def calendar_days(
    start: date, end: date, country: str | None, holidays: Iterable[date], as_of: date
) -> set[pd.Timestamp]:
    """The calendar days for a branch between start and end, as known at as_of."""
    inside = [h for h in holidays if start <= h <= end]
    return with_holidays(calendar_info(start, end, country, as_of)[0], inside)


def _rolling_mad(values: pd.Series, centre: pd.Series) -> pd.Series:
    """MAD of each trailing SCALE_DAYS window of `values` (NaN ignored) around that window's median `centre`, NaN
    where the window holds fewer than MIN_HISTORY_DAYS values: rolling(...).apply(mad) without a Python call a day."""
    x = np.concatenate([np.full(SCALE_DAYS - 1, np.nan), values.to_numpy(dtype=float)])
    w = np.lib.stride_tricks.sliding_window_view(x, SCALE_DAYS)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)  # an all-NaN window: NaN, as wanted
        mad = np.nanmedian(np.abs(w - centre.to_numpy(dtype=float)[:, None]), axis=1)
    return pd.Series(np.where(np.isfinite(w).sum(axis=1) >= MIN_HISTORY_DAYS, mad, np.nan), index=values.index)


def score_branch(
    daily: pd.DataFrame,
    closed: set[pd.Timestamp],
    served: Mapping[pd.Timestamp, float],
    calendar: set[pd.Timestamp] | frozenset[pd.Timestamp] = frozenset(),
    ramadan: set[pd.Timestamp] | frozenset[pd.Timestamp] = frozenset(),
) -> pd.DataFrame:
    """One branch's days (business_date, net_sales, is_missing_day, is_final) with expected, basis and z.
    `closed`: declared closed days, left out entirely. `calendar`: never in a baseline and flagged only as an outage
    (below OUTAGE_SHARE of the expected level). `ramadan`: its own regime, compared only with earlier Ramadan days
    of the same weekday, and kept out of the other days' baselines."""
    d = daily.sort_values("business_date").set_index("business_date")
    d = d.reindex(pd.date_range(d.index.min(), d.index.max(), freq="D"))  # the grid is daily; be sure of it
    trading = ~d["is_missing_day"].fillna(True).astype(bool) & ~d.index.isin(list(closed))
    actual = d["net_sales"].where(trading)
    cal_day, ram = d.index.isin(list(calendar)), d.index.isin(list(ramadan))
    base = actual.where(~cal_day)
    # the same weekday over the previous weeks, once; each day compares only with days of its own regime
    shifts = range(1, LOOK_BACK_WEEKS + 1)
    past = pd.concat([base.shift(7 * k) for k in shifts], axis=1).to_numpy(dtype=float)
    past_ram = pd.concat([pd.Series(ram, index=d.index).shift(7 * k, fill_value=False) for k in shifts], axis=1)
    same = past_ram.to_numpy(dtype=bool) == ram[:, None]
    own = np.where(same, past, np.nan)
    own[np.isfinite(own).cumsum(axis=1) > SAME_WEEKDAYS] = np.nan  # the latest ones only
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)  # no value of its regime yet: NaN, as wanted
        med = np.nanmedian(own, axis=1)
    need = np.where(ram, MIN_RAMADAN_WEEKDAYS, MIN_SAME_WEEKDAYS)
    median = pd.Series(np.where(np.isfinite(own).sum(axis=1) >= need, med, np.nan), index=d.index)
    forecast = pd.Series(served, dtype=float).reindex(d.index)
    expected = forecast.where(forecast.notna(), median)
    resid = actual - expected
    prior = resid.where(~cal_day).shift(1)
    centre = prior.rolling(SCALE_DAYS, min_periods=MIN_HISTORY_DAYS).median()
    scale = _rolling_mad(prior, centre)
    z = MAD_TO_SIGMA * (resid - centre) / scale.where(scale > 0)
    judged = z.notna()  # a calendar day too: it is checked for an outage
    outage = cal_day & (actual < OUTAGE_SHARE * expected).to_numpy()
    z = z.where(~cal_day | outage)
    return pd.DataFrame(
        {
            "actual": actual,
            "expected": expected,
            "basis": np.where(forecast.notna(), "forecast", "same_weekday_median"),
            "z": z,
            "judged": judged,
            "final": d["is_final"].fillna(False).astype(bool),
        }
    )


def low_volume(daily: pd.DataFrame) -> bool:
    """True when the branch's median trading day has fewer than MIN_DAILY_ORDERS orders: a day of 3 orders against 5 is
    noise, not news, so the branch gets no sales signal (the alerts say `insufficient_data`, never "all clear")."""
    if "orders" not in daily:
        return False  # no order counts to judge by: the other gates apply
    trading = daily[~daily["is_missing_day"].fillna(True).astype(bool)]
    return bool(len(trading)) and float(trading["orders"].median()) < MIN_DAILY_ORDERS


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
    version = "0.1.3"  # 0.1.1: the served forecast is chosen by training cutoff, not by read order; 0.1.2: `judged`;
    # 0.1.3: after Eid, compared with the last normal weeks before Ramadan
    depends_on = ()  # C-055: no engine reads the metrics output (every engine reads the shared marts), so a failed
    # metrics run must not skip it; `metrics` stays an ordering dependency
    optional_deps = ("metrics", "forecast")
    requires = ("sales",)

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
        first, as_of = daily["business_date"].min().date(), window_end.date()
        countries = ctx.marts.branch_countries
        # the calendar once per country, not per branch: (calendar days, Ramadan days)
        by_country: dict[str | None, tuple[set[pd.Timestamp], set[pd.Timestamp]]] = {}
        signals: list[Signal] = []
        judged: dict[str, set[pd.Timestamp]] = {}
        for branch, g in daily.groupby(daily["branch_id"].astype(str)):
            meta = metas.get(branch)
            days = pd.DatetimeIndex(g["business_date"])
            closed: set[pd.Timestamp] = set()
            if meta is not None:  # declared weekly closed days and closure dates, once per branch
                shut = days.weekday.isin(list(meta.closed_weekdays)) | days.normalize().isin(
                    [pd.Timestamp(d) for d in meta.closed_dates()]
                )
                closed = set(days[shut])
            country = countries.get(branch)
            if country not in by_country:
                try:
                    by_country[country] = calendar_info(first, as_of, country, as_of)
                except Exception as exc:  # noqa: BLE001 (a broken calendar table must not stop the alerts)
                    text = failures.describe("CALENDAR_UNAVAILABLE", exc, f"country={country}")
                    warnings.append(f"anomaly: no calendar for {country} ({text}); calendar "
                                    "days are scored like other days")  # fmt: skip
                    by_country[country] = (set(), set())
            if low_volume(g):
                warnings.append(
                    f"anomaly: {branch} has under {MIN_DAILY_ORDERS} orders on a median day; no sales signal"
                )
                judged[branch] = set()
                continue
            skip, ramadan = by_country[country]
            calendar = with_holidays(skip, meta.holidays if meta is not None else ())
            scored = score_branch(g, closed, served.get(branch, {}), calendar=calendar, ramadan=ramadan)
            judged[branch] = set(scored.index[scored["judged"] & scored["final"]])
            for e in events(scored, since):
                signals.append(self._signal(ctx, branch, e))
        return EngineOutput(data={"judged": judged}, signals=signals, warnings=warnings)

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
