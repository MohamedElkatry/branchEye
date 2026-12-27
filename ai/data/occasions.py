"""Occasions: the calendar's Ramadan, last ten nights, Eid, Arafah and Saudi days as dated spans (expected/confirmed).

Built on data/calendar.py (the tables of the Calendar Context Service: Umm al-Qura, Saudi moon-sighting announcements
known at `as_of`, school holidays). No date is written here: every span comes from the calendar for any year and any
date, so the same code answers for 2027 or 2031. Hijri occasions only for the Hijri-holiday countries
(`calendar.HIJRI_HOLIDAY_COUNTRIES`); Saudi days and school holidays only for Saudi Arabia; any other country has none
(never an empty "nothing happens" claimed for it: `occasion_frame` is simply empty).

`confirmed`: every day of the span follows an announced month start (Saudi moon sighting); otherwise the span is
`expected` (the Umm al-Qura estimate, which a sighting can move by a day).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any

import pandas as pd

from data import calendar as cal

# The calendar's occasions in the order a note lists them. Eid: the eve and the first three days of the window.
OCCASIONS = (
    "ramadan",
    "ramadan_last_10",
    "eid_fitr",
    "eid_adha",
    "arafah",
    "founding_day",
    "national_day",
    "school_holiday",
)
EID_DAYS = range(0, 4)
HIJRI_OCCASIONS = frozenset({"ramadan", "ramadan_last_10", "eid_fitr", "eid_adha", "arafah"})
SAUDI_OCCASIONS = frozenset({"founding_day", "national_day", "school_holiday"})
FLAGS = ("weekend", "payday")  # not occasions: kept in the same frame so a consumer builds the calendar once


@dataclass(frozen=True)
class Span:
    """One run of consecutive days of an occasion in one country."""

    key: str
    start: date
    end: date
    confirmed: bool  # every day of it is confirmed

    @property
    def days(self) -> int:
        return (self.end - self.start).days + 1


def calendar_for(
    start: date, end: date, country: str | None, as_of: date, payday_day: int | None = None
) -> pd.DataFrame:
    """THE calendar the engines read (C-063): the Calendar Context Service's table for `country` from `start` to
    `end`, as known at `as_of`, with the Saudi moon-sighting overrides for Saudi Arabia only. Occasions and anomaly
    read it here, so no two screens can disagree on the day of Eid; a change to which overrides apply is made once,
    here. `payday_day` only when the caller knows it (the service's default otherwise)."""
    overrides = cal.OVERRIDES if country == "SA" else None
    extra: dict[str, Any] = {} if payday_day is None else {"payday_day": payday_day}
    return cal.build_calendar(start, end, country, as_of=as_of, overrides=overrides, **extra)


def occasion_frame(
    start: date, end: date, country: str | None, as_of: date, payday_day: int | None = None
) -> pd.DataFrame:
    """One row per day from `start` to `end` (a Timestamp index): a bool column per OCCASIONS key and per FLAGS key,
    and `confirmed`: a Hijri occasion day follows an announced month start; a fixed-date occasion (Founding Day,
    National Day, school holiday) is always confirmed. A country the calendar has no occasions for keeps the weekend
    and payday flags with every occasion column False."""
    hijri = country in cal.HIJRI_HOLIDAY_COUNTRIES
    c = calendar_for(start, end, country, as_of, payday_day or 1)
    eid = {k: c[f"{k}_day"].isin(list(EID_DAYS)).fillna(False).astype(bool) for k in ("eid_fitr", "eid_adha")}
    saudi = country == "SA"
    out = pd.DataFrame(index=c.index)
    out["ramadan"] = c["ramadan_day"].notna().astype(bool) & ~c["last_10_nights"].astype(bool)
    out["ramadan_last_10"] = c["last_10_nights"].astype(bool)
    out["eid_fitr"], out["eid_adha"] = eid["eid_fitr"], eid["eid_adha"]
    out["arafah"] = c["arafah"].astype(bool)
    for key in ("founding_day", "national_day"):
        out[key] = c[key].astype(bool) & saudi
    out["school_holiday"] = c["school_holiday"].fillna(False).astype(bool) & saudi
    out["weekend"] = c["weekend"].fillna(False).astype(bool)
    out["payday"] = c["payday"].astype(bool) & (payday_day is not None)
    out[list(HIJRI_OCCASIONS)] &= hijri
    hijri_day = out[list(HIJRI_OCCASIONS)].any(axis=1)
    out["confirmed"] = ((c["status"] == "confirmed") | ~hijri_day).astype(bool)
    return out


def spans(frame: pd.DataFrame, within: tuple[date, date] | None = None) -> list[Span]:
    """The occasion spans of a frame (consecutive days of one key), earliest first; `within`: spans touching it."""
    found: list[Span] = []
    for key in OCCASIONS:
        if frame.empty or key not in frame:
            continue
        days = frame.index[frame[key].to_numpy()]
        if not len(days):
            continue
        run = [days[0]]
        for d in [*days[1:], None]:
            if d is not None and (d - run[-1]).days == 1:
                run.append(d)
                continue
            confirmed = bool(frame.loc[run, "confirmed"].all())
            found.append(Span(key, run[0].date(), run[-1].date(), confirmed))
            run = [d] if d is not None else []
    if within is not None:
        found = [s for s in found if s.start <= within[1] and s.end >= within[0]]
    return sorted(found, key=lambda s: (s.start, OCCASIONS.index(s.key)))
