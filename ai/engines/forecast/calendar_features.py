"""Step 4: the calendar in the models (docs/plans/FORECAST_COMPLETE.md, docs/CALENDAR.md).

The calendar layer (data/calendar.py) gives one row per date; this module turns it into what the models use, point
in time (a moon-sighting override counts only from its announcement, so a backtest origin sees what was known then):

    EVENT_COLUMNS   0/1 per date: holiday (Founding Day and National Day in SA and the branch's declared public
                    holidays; Arafah is the Eid al-Adha eve), the day before and after one, payday, Ramadan,
                    its last 10 nights, and Eid groups (the eve, days 1-3, days 4-7; al-Fitr and al-Adha
                    together so each group has enough days)
    day_class       one class per date (CLASS_PRIORITY), for the models that take events as day classes
    segment         eid / ramadan / holiday_week / normal, for scoring each kind of day separately

How each model uses it (candidates.py):
    AutoARIMA       exogenous dummies; a dummy with fewer than MIN_EVENT_DAYS days in the training window is dropped
    LightGBM        the dummies as features (still experimental; never day of month)
    ETS, Theta      day classes: days of a class with a learned factor are left out of the fit (filled forward as a
                    gap), and the forecast for a day of that class is multiplied by the factor, the median ratio of
                    the branch's own past days of that class to the same weekday's recent normal days. With fewer
                    than MIN_EVENT_DAYS past days the class has no factor (1) and its days stay in the fit.
Baselines never see the calendar.

Hijri events (Ramadan, Eid, Arafah) apply only in HIJRI_COUNTRIES; a branch without a known country and without
declared holidays gets no calendar at all (the models run as in 0.7.9). Off by default: BE_FORECAST_CALENDAR=1
turns it on (it failed the accuracy bar on the public development data).
"""

from __future__ import annotations

import os
from datetime import date, datetime, time, timezone
from functools import lru_cache
from zoneinfo import ZoneInfo
from typing import TYPE_CHECKING

import numpy as np
import pandas as pd

from hijridate import Gregorian

from data import calendar as cal
from data import calendar_context as cc

if TYPE_CHECKING:
    from engines.forecast.closures import BranchMeta


def calendar_enabled(env: dict[str, str] | os._Environ[str]) -> bool:
    return env.get("BE_FORECAST_CALENDAR", "0") == "1"


# OFF by default (BE_FORECAST_CALENDAR=1 turns it on): on the dev benchmarks it helped Sandwich but worsened Recruit
# overall and on holiday weeks, so it failed the accuracy bar (plan section 11.2; CHANGELOG, engine 0.8.0)
CALENDAR = calendar_enabled(os.environ)
# Which countries get Ramadan and Eid, and whose announcements count, come from the Calendar Context Service
# (data/calendar_context.py; Mohamed's decision of 22 Dec 2026): Saudi Arabia official, Egypt, the UAE, Kuwait,
# Qatar, Bahrain, Oman and Jordan on the unverified Umm al-Qura fallback. Before, only SA, AE and EG had them, so the
# other five got no Ramadan or Eid in the forecast (review finding F8).
HIJRI_COUNTRIES = frozenset(cc.OFFICIAL) | cc.FALLBACK
RIYADH = ZoneInfo("Asia/Riyadh")  # the forecast's origins are business dates; an announcement counts from its day
ALL_KNOWN = datetime.max.replace(tzinfo=timezone.utc)  # as_of None: every announcement in the table
SAUDI_PAYDAY_COUNTRIES = frozenset({"SA"})  # government salary day; other countries: only when declared (D11)
MIN_EVENT_DAYS = 3  # past days a dummy or a day class needs before it is used; else dropped, never guessed
FACTOR_WEEKS = 8  # a past event day is compared with the same weekday's normal days in the 8 weeks before it
FACTOR_MIN_BASE = 2  # ... at least 2 of them
EID_GROUPS = {"eid_eve": range(0, 1), "eid_1_3": range(1, 4), "eid_4_7": range(4, 8)}
LAST_EID_DAY = 7  # C-027 flags Eid days 1-7, the days the models' Eid groups cover
EVENT_COLUMNS = (
    "holiday", "pre_holiday", "post_holiday", "payday", "ramadan", "last_10_nights", *EID_GROUPS,
)  # fmt: skip
CLASS_PRIORITY = (*EID_GROUPS, "holiday", "pre_holiday", "post_holiday", "last_10_nights", "ramadan", "payday")
SEGMENTS = ("eid", "ramadan", "holiday_week", "normal")


def saudi_overrides(country: str | None, as_of: date | None) -> dict[tuple[int, int], date]:
    """The month starts announced by the country's own authority as known at the end of as_of's day (Riyadh time),
    from the Calendar Context Service: only official countries have announcements (Saudi Arabia: sa_overrides.csv), so
    a Saudi moon sighting moves Saudi branches only (F9) and fallback countries keep Umm al-Qura. None: all known."""
    if country not in cc.OFFICIAL:
        return {}
    moment = ALL_KNOWN if as_of is None else datetime.combine(as_of, time.max, tzinfo=RIYADH)
    return {k: a.month_start for k, a in cc.known_overrides(moment).items()}


def features_for(meta: BranchMeta, start: pd.Timestamp, end: pd.Timestamp, as_of: date | None) -> pd.DataFrame | None:
    """EVENT_COLUMNS (int 0/1) for start..end as known on as_of (None: everything known), or None when the calendar
    is off or nothing is known about the branch's calendar. BE_FORECAST_CALENDAR is the one gate for every model's
    calendar inputs, the pooled model's included (pre-launch 3, B: until 0.15.1 the pooled model bypassed it). The
    points' calendar_events / calendar_status (day_flags below) are shown whatever it says."""
    country = (meta.country or "").upper() or None
    if not CALENDAR or (country is None and not meta.holidays):
        return None
    known = saudi_overrides(country, as_of)
    return _features(
        country, meta.city, meta.payday_day, meta.holidays, pd.Timestamp(start).date(), pd.Timestamp(end).date(),
        tuple(sorted(known.items())),
    ).copy()  # fmt: skip


@lru_cache(maxsize=512)
def _features(
    country: str | None,
    city: str | None,
    payday_day: int | None,
    holidays: tuple[date, ...],
    start: date,
    end: date,
    overrides: tuple[tuple[tuple[int, int], date], ...],
) -> pd.DataFrame:
    # one day either side, so the day before / after a holiday at the edges is right
    lo, hi = pd.Timestamp(start) - pd.Timedelta(days=1), pd.Timestamp(end) + pd.Timedelta(days=1)
    days = pd.date_range(lo, hi, freq="D")
    out = pd.DataFrame(0, index=days, columns=list(EVENT_COLUMNS), dtype=int)
    holiday = pd.Series(days.isin(pd.to_datetime(list(holidays))), index=days)
    if country is not None:
        c = cal.build_calendar(
            lo.date(), hi.date(), country, city, payday_day or cal.DEFAULT_PAYDAY, announced=dict(overrides)
        )
        if country == "SA":  # Saudi days; other countries' public holidays come from the branch's declared list
            holiday |= c["founding_day"] | c["national_day"]
        if payday_day is not None:
            out["payday"] = c["payday"].astype(int)
        if country in HIJRI_COUNTRIES:
            out["ramadan"] = c["ramadan_day"].notna().astype(int)
            out["last_10_nights"] = c["last_10_nights"].astype(int)
            eid = c["eid_fitr_day"].fillna(c["eid_adha_day"])
            for name, window in EID_GROUPS.items():
                out[name] = eid.isin(list(window)).fillna(False).astype(int)
    eid_any = out[list(EID_GROUPS)].any(axis=1)
    out["holiday"] = (holiday & ~eid_any).astype(int)
    busy = holiday | eid_any
    out["pre_holiday"] = (busy.shift(-1, fill_value=False) & ~busy).astype(int)
    out["post_holiday"] = (busy.shift(1, fill_value=False) & ~busy).astype(int)
    return out.loc[pd.Timestamp(start) : pd.Timestamp(end)]


def day_flags(meta: BranchMeta, start: pd.Timestamp, end: pd.Timestamp) -> dict[date, tuple[list[str], str]]:
    """C-027: per forecast day with a Hijri event, (events, expected | confirmed), from the calendar as known now
    (every announcement in the table, as the served forecast uses), for any year. Hijri countries only; a Saudi moon
    sighting counts for Saudi branches only (F9). Shown whatever BE_FORECAST_CALENDAR says: the flag tells .NET and
    the reader that a day is Eid or one of the last ten nights, whether or not the served model adjusted for it."""
    country = (meta.country or "").upper() or None
    if country not in HIJRI_COUNTRIES:
        return {}
    known = tuple(sorted(saudi_overrides(country, None).items()))
    return dict(_day_flags(country, pd.Timestamp(start).date(), pd.Timestamp(end).date(), known))


@lru_cache(maxsize=512)
def _day_flags(
    country: str, start: date, end: date, overrides: tuple[tuple[tuple[int, int], date], ...]
) -> tuple[tuple[date, tuple[list[str], str]], ...]:
    c = cal.build_calendar(start, end, country, announced=dict(overrides))
    out = []
    for ts, r in c.iterrows():
        fitr, adha = r["eid_fitr_day"], r["eid_adha_day"]
        events = [
            name
            for name, on in (
                ("ramadan", pd.notna(r["ramadan_day"])),
                ("last_10_nights", bool(r["last_10_nights"])),
                ("eid_al_fitr_eve", pd.notna(fitr) and fitr == 0),
                ("eid_al_fitr", pd.notna(fitr) and 1 <= fitr <= LAST_EID_DAY),
                ("eid_al_adha_eve", bool(r["arafah"])),
                ("eid_al_adha", pd.notna(adha) and 1 <= adha <= LAST_EID_DAY),
            )
            if on
        ]
        if events:
            out.append((pd.Timestamp(ts).date(), (events, str(r["status"]))))
    return tuple(out)


def hijri_year_ago(meta: BranchMeta, days: pd.DatetimeIndex, as_of: date | None) -> np.ndarray:
    """Per date, how many days back the same Hijri date one Hijri year earlier is (354 or 355, 353 to 356 around a
    corrected month start), from the Hijri months as known on as_of. Day 30 of a month that had 29 days a year
    earlier maps to its day 29. Moon-sighting overrides apply to Saudi branches only (F9), as for the events."""
    country = (meta.country or "").upper() or None
    known = saudi_overrides(country, as_of)
    back = _year_ago(days[0].date(), days[-1].date(), tuple(sorted(known.items())))
    return back.copy()


@lru_cache(maxsize=256)
def _year_ago(start: date, end: date, overrides: tuple[tuple[tuple[int, int], date], ...]) -> np.ndarray:
    corrected = dict(overrides)
    hy0 = Gregorian(start.year, 1, 1).to_hijri().year - 2
    hy1 = Gregorian(end.year, 12, 31).to_hijri().year + 1
    months = sorted(
        (corrected.get((y, m), cal.umm_al_qura_month_start(y, m)), y, m)
        for y in range(hy0, hy1 + 1)
        for m in range(1, 13)
    )
    begin = {(y, m): s for s, y, m in months}
    length = {(y, m): (months[i + 1][0] - s).days for i, (s, y, m) in enumerate(months[:-1])}
    firsts = np.array([np.datetime64(s, "D") for s, _, _ in months])
    days = pd.date_range(start, end, freq="D")
    pos = np.searchsorted(firsts, days.to_numpy().astype("datetime64[D]"), side="right") - 1
    out = np.empty(len(days), dtype=int)
    for i, (d, p) in enumerate(zip(days, pos, strict=True)):
        s, y, m = months[p]
        hd = (d.date() - s).days + 1
        prev = (y - 1, m)
        out[i] = (d.date() - begin[prev]).days - (min(hd, length[prev]) - 1)
    return out


def day_class(features: pd.DataFrame) -> pd.Series:
    """One class per date (the first of CLASS_PRIORITY that applies), None on a normal day."""
    out = pd.Series(None, index=features.index, dtype=object)
    for name in reversed(CLASS_PRIORITY):
        out[features[name].to_numpy() == 1] = name
    return out


def segment(features: pd.DataFrame) -> pd.Series:
    """eid / ramadan / holiday_week (the ISO week of a holiday) / normal, per date."""
    iso = features.index.isocalendar()
    week = list(zip(iso["year"], iso["week"], strict=True))
    holiday_weeks = {w for w, h in zip(week, features["holiday"].to_numpy(), strict=True) if h}
    eid = features[list(EID_GROUPS)].any(axis=1).to_numpy()
    ramadan = features["ramadan"].to_numpy() == 1
    hw = np.array([w in holiday_weeks for w in week])
    return pd.Series(np.select([eid, ramadan, hw], ["eid", "ramadan", "holiday_week"], "normal"), index=features.index)


def event_factors(trusted: pd.Series, classes: pd.Series, cutoff: pd.Timestamp) -> dict[str, float]:
    """Per class: the median ratio of its past days (up to the cutoff) to the median of the same weekday's normal
    days in the FACTOR_WEEKS weeks before each; only classes with at least MIN_EVENT_DAYS such ratios."""
    h = trusted[trusted.index <= cutoff].dropna()
    cls = classes.reindex(h.index)
    normal = h[cls.isna().to_numpy()]
    ratios: dict[str, list[float]] = {}
    for d, k in cls.dropna().items():
        base = normal[(normal.index < d) & (normal.index >= d - pd.Timedelta(weeks=FACTOR_WEEKS))]
        base = base[base.index.day_of_week == d.day_of_week]
        if len(base) >= FACTOR_MIN_BASE and (b := float(base.median())) > 0:
            ratios.setdefault(str(k), []).append(float(h[d]) / b)
    return {k: float(np.median(v)) for k, v in ratios.items() if len(v) >= MIN_EVENT_DAYS}


def config() -> dict[str, object] | bool:
    """For the config hash (versioning.py): off, these settings change nothing."""
    if not CALENDAR:
        return False
    return {
        "HIJRI_COUNTRIES": sorted(HIJRI_COUNTRIES),
        "SAUDI_PAYDAY_COUNTRIES": sorted(SAUDI_PAYDAY_COUNTRIES),
        "MIN_EVENT_DAYS": MIN_EVENT_DAYS,
        "FACTOR_WEEKS": FACTOR_WEEKS,
        "FACTOR_MIN_BASE": FACTOR_MIN_BASE,
        "EID_GROUPS": {k: [v.start, v.stop] for k, v in EID_GROUPS.items()},
        "EVENT_COLUMNS": list(EVENT_COLUMNS),
        "CLASS_PRIORITY": list(CLASS_PRIORITY),
    }
