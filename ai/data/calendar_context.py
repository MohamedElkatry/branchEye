"""Calendar Context Service (Task 16): one deterministic, point-in-time calendar answer per tenant branch and date.

Interface contract: docs/contracts/CALENDAR_CONTEXT.md (`calendar_context.v1`). Built on data/calendar.py (Umm al-Qura
via hijridate, effective-dated weekends, payday rule) and data/calendars/*.csv; adds no second calendar. No LLM, no
network: the same inputs and calendar tables give the same answer.

Policy (contract rule 4):
    SA                       official: Umm al-Qura + Saudi moon-sighting announcements (sa_overrides.csv), each
                             announcement known only from its `announced_at` timestamp
    EG AE KW QA BH OM JO     temporary fallback: the Umm al-Qura estimate, always `expected`, authority
                             `umm_al_qura_fallback`, coverage `partial` (`hijri_authority:<CC>` missing). The same
                             countries data/calendar.py already treats as Hijri-holiday countries (M3 insights)
    any other country        no Hijri date and no Hijri events (`events:<CC>` missing)
    AE-SH (Sharjah)          weekend not verified: `is_weekend` null, `weekend:AE-SH` missing
Three flags stay apart: is_weekend (the jurisdiction's official rest days), is_open / is_closed (only from a declared
schedule or a declared closure; POS data never sets them). Unknown is null, never false.

`run_tool` is the thin wrapper for the assistant's `get_calendar_context` tool: it validates arguments, calls
`calendar_context` and returns its output unchanged (the tool adds no date logic). The tenant and the allowed branches
come from the caller's session, never from the arguments.
"""

from __future__ import annotations

import csv
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import pandas as pd

from data import calendar as cal

CONTRACT_VERSION = "calendar_context.v1"
MAX_RANGE_DAYS = 92
OFFICIAL = {"SA": "umm_al_qura"}
FALLBACK = frozenset(cal.HIJRI_HOLIDAY_COUNTRIES - set(OFFICIAL))
UNVERIFIED_WEEKEND = frozenset({"AE-SH"})  # Sharjah's rest days differ for government; not verified from a source
MAINTENANCE_MONTHS = 18
SAUDI_TIME = ZoneInfo("Asia/Riyadh")  # an announcement written without a UTC offset is Saudi local time
BRANCH_FIELDS = frozenset({"schedule", "business_day_cutoff"})  # branch facts from .NET, not calendar coverage
MONTHS = {
    1: ("Muharram", "محرم"),
    2: ("Safar", "صفر"),
    3: ("Rabi al-Awwal", "ربيع الأول"),
    4: ("Rabi al-Thani", "ربيع الآخر"),
    5: ("Jumada al-Ula", "جمادى الأولى"),
    6: ("Jumada al-Akhirah", "جمادى الآخرة"),
    7: ("Rajab", "رجب"),
    8: ("Shaban", "شعبان"),
    9: ("Ramadan", "رمضان"),
    10: ("Shawwal", "شوال"),
    11: ("Dhu al-Qadah", "ذو القعدة"),
    12: ("Dhu al-Hijjah", "ذو الحجة"),
}
WEEKDAYS = (
    ("Monday", "الاثنين"),
    ("Tuesday", "الثلاثاء"),
    ("Wednesday", "الأربعاء"),
    ("Thursday", "الخميس"),
    ("Friday", "الجمعة"),
    ("Saturday", "السبت"),
    ("Sunday", "الأحد"),
)
EVENT_NAMES = {
    "ramadan": ("Ramadan", "رمضان"),
    "last_ten_nights": ("Last ten nights of Ramadan", "العشر الأواخر من رمضان"),
    "eid_al_fitr": ("Eid al-Fitr", "عيد الفطر"),
    "arafah": ("Day of Arafah", "يوم عرفة"),
    "eid_al_adha": ("Eid al-Adha", "عيد الأضحى"),
    "hajj_season": ("Hajj season", "موسم الحج"),
    "islamic_new_year": ("Islamic New Year", "رأس السنة الهجرية"),
    "national_day": ("Saudi National Day", "اليوم الوطني"),
    "founding_day": ("Founding Day", "يوم التأسيس"),
    "payday": ("Payday", "يوم صرف الرواتب"),
}


@dataclass(frozen=True)
class OperatingSchedule:
    """A declared weekly schedule version (contract request C-017)."""

    version: str
    effective_from: date
    open_weekdays: frozenset[int]  # 0 = Monday; a weekday not listed is closed
    published_at: datetime
    effective_to: date | None = None


@dataclass(frozen=True)
class DeclaredClosure:
    day: date
    declared_on: datetime | None = None  # None: known only from its own day (recorded after the fact)
    kind: str = "closed"  # "closed" or "open" (a temporary opening on a normally closed day)


@dataclass(frozen=True)
class BranchCalendarProfile:
    """Per branch, from .NET (handoff docs/handoff/CALENDAR_FIELDS.md, C-016)."""

    tenant_id: str
    branch_id: str
    country: str | None = None
    jurisdiction: str | None = None
    city: str | None = None
    timezone: str | None = None
    business_day_cutoff: time | None = None
    schedules: tuple[OperatingSchedule, ...] = ()
    closures: tuple[DeclaredClosure, ...] = ()
    payday_day: int | None = None  # the tenant's rule; SA defaults to the 27th


@dataclass(frozen=True)
class CustomEvent:
    event_id: str
    version: int
    tenant_id: str
    type: str
    name: str
    start_date: date
    end_date: date
    created_at: datetime
    updated_at: datetime
    status: str = "planned"  # or "cancelled"
    branch_ids: tuple[str, ...] | None = None  # None: every branch of the tenant
    name_ar: str | None = None
    name_en: str | None = None


# ---------------------------------------------------------------- announcements, point in time to the second
@dataclass(frozen=True)
class Announcement:
    hijri_year: int
    hijri_month: int
    month_start: date
    announced_at: datetime
    source: str


def announcements(path: Path | None = None) -> list[Announcement]:
    """Every row of the Saudi moon-sighting table. `announced_at` should carry its UTC offset; one without is read
    as Riyadh time (the table holds Saudi announcements), so a row typed without an offset never stops a forecast."""
    p = Path(path or cal.OVERRIDES)
    if not p.exists():
        return []
    out = []
    with open(p, newline="") as f:
        for row in csv.DictReader(f):
            announced = datetime.fromisoformat(row["announced_at"])
            if announced.tzinfo is None:
                announced = announced.replace(tzinfo=SAUDI_TIME)
            month = cal.EVENT_MONTH[row["event"]]
            out.append(
                Announcement(
                    int(row["hijri_year"]),
                    month,
                    date.fromisoformat(row["month_start"]),
                    announced,
                    row.get("source", ""),
                )
            )
    return out


def known_overrides(as_of: datetime, path: Path | None = None) -> dict[tuple[int, int], Announcement]:
    """(hijri year, month) -> the latest announcement published at or before `as_of`."""
    out: dict[tuple[int, int], Announcement] = {}
    for a in sorted(announcements(path), key=lambda a: a.announced_at):
        if a.announced_at <= as_of:
            out[(a.hijri_year, a.hijri_month)] = a
    return out


def _month_start(y: int, m: int, overrides: Mapping[tuple[int, int], Announcement]) -> date:
    return overrides[(y, m)].month_start if (y, m) in overrides else cal.umm_al_qura_month_start(y, m)


def _month(y: int, m: int, overrides: Mapping[tuple[int, int], Announcement]) -> tuple[date, date]:
    nxt = (y + 1, 1) if m == 12 else (y, m + 1)
    return _month_start(y, m, overrides), _month_start(*nxt, overrides) - timedelta(days=1)


# ---------------------------------------------------------------- events
def _event(
    country: str,
    kind: str,
    key: str,
    start: date,
    end: date,
    status: str,
    authority: str,
    source: str,
    published_at: datetime | None,
    today: date | None,
    version: str,
) -> dict[str, Any]:
    name_en, name_ar = EVENT_NAMES.get(kind, (kind, None))
    return {
        "event_id": f"{country}-{kind}-{key}-{status}",
        "type": kind,
        "name_en": name_en,
        "name_ar": name_ar,
        "country": country,
        "jurisdiction": None,
        "start_date": start.isoformat(),
        "end_date": end.isoformat(),
        "status": status,
        "authority": authority,
        "source_ref": source,
        "published_at": published_at.isoformat() if published_at else None,
        "calendar_version": version,
        **_phase(start, end, today),
    }


def _phase(start: date, end: date, today: date | None) -> dict[str, int | None]:
    if today is None:
        return {"days_until_start": None, "day_number": None, "days_since_end": None}
    return {
        "days_until_start": (start - today).days if today < start else None,
        "day_number": (today - start).days + 1 if start <= today <= end else None,
        "days_since_end": (today - end).days if today > end else None,
    }


def hijri_events(
    country: str, city: str | None, start: date, end: date, as_of: datetime, today: date | None, version: str
) -> list[dict[str, Any]]:
    """Ramadan, last ten nights, both Eids, Arafah, Hajj season (holy cities) and the Islamic New Year overlapping
    start..end. Saudi Arabia: an expected record from Umm al-Qura and, once every date it spans is announced by
    as_of, a separate confirmed record (the expected one is kept, marked `superseded_by`). Ramadan and its last ten
    nights end the day before 1 Shawwal, so they are confirmed only once 1 Shawwal is announced too; until then the
    days already show the announced 1 Ramadan (code review, 23 Dec 2026). Fallback countries: expected only."""
    official = country in OFFICIAL
    authority = OFFICIAL.get(country, "umm_al_qura_fallback")
    table = f"Umm al-Qura (hijridate {cal_version_note()})"
    known = known_overrides(as_of) if official else {}
    holy = (city or "").strip().lower() in cal.HOLY_CITIES
    y0 = cal.Gregorian(start.year, start.month, start.day).to_hijri().year - 1
    y1 = cal.Gregorian(end.year, end.month, end.day).to_hijri().year + 1
    out: list[dict[str, Any]] = []
    for y in range(y0, y1 + 1):
        for overrides, status in (({}, "expected"), (known, "confirmed")):
            if status == "confirmed" and not any(k[0] == y for k in known):
                continue
            ram = _month(y, 9, overrides)
            shawwal1 = _month_start(y, 10, overrides)
            dh1 = _month_start(y, 12, overrides)
            muharram1 = _month_start(y, 1, overrides)
            spans: dict[str, tuple[tuple[date, date], tuple[tuple[int, int], ...]]] = {
                "ramadan": (ram, ((y, 9), (y, 10))),
                "last_ten_nights": ((ram[0] + timedelta(days=cal.LAST_NIGHTS_FROM - 1), ram[1]), ((y, 9), (y, 10))),
                "eid_al_fitr": ((shawwal1, shawwal1), ((y, 10),)),
                "arafah": ((dh1 + timedelta(days=8), dh1 + timedelta(days=8)), ((y, 12),)),
                "eid_al_adha": ((dh1 + timedelta(days=9), dh1 + timedelta(days=9)), ((y, 12),)),
                "islamic_new_year": ((muharram1, muharram1), ((y, 1),)),
            }
            if holy:
                spans["hajj_season"] = ((dh1, dh1 + timedelta(days=max(cal.HAJJ_DAYS) - 1)), ((y, 12),))
            for kind, ((a, b), months) in spans.items():
                if b < start or a > end:
                    continue
                if status == "confirmed":
                    if not all(m in known for m in months):
                        continue  # a date it spans is still an estimate
                    anns = [known[m] for m in months]
                    sources = dict.fromkeys(x.source or "data/calendars/sa_overrides.csv" for x in anns)
                    published = max(x.announced_at for x in anns)
                    out.append(
                        _event(
                            country, kind, str(y), a, b, "confirmed", authority, "; ".join(sources), published,
                            today, version,
                        )
                    )  # fmt: skip
                else:
                    out.append(_event(country, kind, str(y), a, b, "expected", authority, table, None, today, version))
    confirmed = {(e["type"], e["event_id"].rsplit("-", 2)[1]): e["event_id"] for e in out if e["status"] == "confirmed"}
    for e in out:
        key = (e["type"], e["event_id"].rsplit("-", 2)[1])
        e["superseded_by"] = confirmed.get(key) if e["status"] == "expected" else None
    return out


def cal_version_note() -> str:
    from importlib import metadata

    return metadata.version("hijridate")


def saudi_fixed_events(start: date, end: date, today: date | None, version: str) -> list[dict[str, Any]]:
    """National Day (23 Sep) and Founding Day (22 Feb, from 2022): fixed dates, as in data/calendar.py."""
    out = []
    for year in range(start.year, end.year + 1):
        days = [("national_day", date(year, 9, 23))]
        if year >= cal.FOUNDING_DAY_FROM:
            days.append(("founding_day", date(year, 2, 22)))
        for kind, d in days:
            if start <= d <= end:
                out.append(
                    _event(
                        "SA",
                        kind,
                        str(year),
                        d,
                        d,
                        "confirmed",
                        "fixed_date",
                        "data/calendar.py (fixed-date national holidays)",
                        None,
                        today,
                        version,
                    )
                )
    return out


def payday_events(country: str, payday_day: int, start: date, end: date, today: date | None, version: str) -> list:
    """The payday rule (data/calendar.py: the day, moved to the previous workday off a weekend)."""
    out, d = [], start
    while d <= end:
        if cal._is_payday(d, payday_day, country):
            out.append(
                _event(
                    country,
                    "payday",
                    d.isoformat(),
                    d,
                    d,
                    "expected",
                    "payday_rule",
                    f"payday on the {payday_day}th, moved to the previous workday",
                    None,
                    today,
                    version,
                )
            )
        d += timedelta(days=1)
    return out


def custom_events_for(
    profile: BranchCalendarProfile,
    events: Sequence[CustomEvent],
    start: date,
    end: date,
    as_of: datetime,
    today: date | None,
    version: str,
) -> list[dict[str, Any]]:
    latest: dict[str, CustomEvent] = {}
    for e in events:
        if e.tenant_id != profile.tenant_id:
            raise ValueError(f"custom event {e.event_id} belongs to another tenant")
        if e.created_at > as_of or e.updated_at > as_of:
            continue  # not known yet at as_of (a later version is skipped, an earlier one is kept)
        if e.event_id not in latest or e.version > latest[e.event_id].version:
            latest[e.event_id] = e
    out = []
    for e in sorted(latest.values(), key=lambda e: (e.start_date, e.event_id)):
        if e.branch_ids is not None and profile.branch_id not in e.branch_ids:
            continue  # the latest known version decides where it applies: one that drops a branch removes it there
        if e.end_date < start or e.start_date > end:
            continue
        ev = _event(
            "tenant",
            "custom",
            e.event_id,
            e.start_date,
            e.end_date,
            e.status,
            "tenant",
            f"custom-events v{e.version}",
            e.updated_at,
            today,
            version,
        )
        ev.update(
            event_id=f"custom-{e.event_id}-v{e.version}",
            type=e.type,
            name_en=e.name_en or e.name,
            name_ar=e.name_ar,
            country=profile.country,
        )
        out.append(ev)
    return out


# ---------------------------------------------------------------- the service
def _zone(name: str | None) -> ZoneInfo | None:
    if not name:
        return None
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        return None


def business_date(moment: datetime, zone: ZoneInfo, cutoff: time | None) -> tuple[datetime, date]:
    """Local time, and its business date after the cutoff (a sale at 01:30 with a 04:00 cutoff: the day before)."""
    local = moment.astimezone(zone)
    shift = timedelta(hours=cutoff.hour, minutes=cutoff.minute) if cutoff else timedelta(0)
    return local, (local - shift).date()


def _schedule_on(profile: BranchCalendarProfile, d: date, as_of: datetime) -> OperatingSchedule | None:
    live = [
        s
        for s in profile.schedules
        if s.published_at <= as_of and s.effective_from <= d and (s.effective_to is None or d <= s.effective_to)
    ]
    return max(live, key=lambda s: s.published_at) if live else None


def _closure_on(profile: BranchCalendarProfile, d: date, as_of: datetime) -> DeclaredClosure | None:
    known = [
        c
        for c in profile.closures
        if c.day == d and (c.declared_on or datetime.combine(d, time(), as_of.tzinfo)) <= as_of
    ]
    return max(known, key=lambda c: c.declared_on or datetime.min.replace(tzinfo=as_of.tzinfo)) if known else None


def _coverage(profile: BranchCalendarProfile, zone: ZoneInfo | None) -> tuple[list[str], list[str]]:
    missing: list[str] = []
    warnings: list[str] = []
    country = (profile.country or "").upper() or None
    if country is None:
        missing.append("country")
    else:
        if country in FALLBACK:
            missing.append(f"hijri_authority:{country}")
        elif country not in OFFICIAL:
            missing.append(f"events:{country}")
        if country not in cal.WEEKENDS:
            missing.append(f"weekend:{country}")
    if (profile.jurisdiction or "").upper() in UNVERIFIED_WEEKEND:
        missing.append(f"weekend:{profile.jurisdiction.upper()}")  # type: ignore[union-attr]
    if zone is None:
        missing.append("timezone")
    if profile.business_day_cutoff is None:
        missing.append("business_day_cutoff")
    if not profile.schedules:
        missing.append("schedule")
    return missing, warnings


def calendar_context(
    branches: Sequence[BranchCalendarProfile],
    start: date,
    end: date,
    as_of: datetime,
    custom_events: Sequence[CustomEvent] = (),
) -> dict[str, Any]:
    """The contract's CalendarContext for every branch (docs/contracts/CALENDAR_CONTEXT.md)."""
    if as_of.tzinfo is None:
        raise ValueError("as_of must be timezone-aware")
    if end < start or (end - start).days > MAX_RANGE_DAYS:
        raise ValueError(f"invalid_range: {start}..{end} (end on or after start, at most {MAX_RANGE_DAYS} days)")
    tenants = {b.tenant_id for b in branches}
    if len(tenants) > 1:
        raise ValueError("one tenant per call")
    version = cal.calendar_version()
    out_branches = []
    for profile in branches:
        country = (profile.country or "").upper() or None
        zone = _zone(profile.timezone)
        local_now = today = None
        if zone is not None:
            local, today = business_date(as_of, zone, profile.business_day_cutoff)
            local_now = local.isoformat()
        missing, warnings = _coverage(profile, zone)
        if country in OFFICIAL:
            warnings += maintenance_warnings(country, as_of)
        payday = profile.payday_day or (cal.DEFAULT_PAYDAY if country in OFFICIAL else None)
        events: list[dict[str, Any]] = []
        if country in OFFICIAL or country in FALLBACK:
            events += hijri_events(country, profile.city, start, end, as_of, today, version)
        if country == "SA":
            events += saudi_fixed_events(start, end, today, version)
        if country and payday:
            events += payday_events(country, payday, start, end, today, version)
        events += custom_events_for(profile, custom_events, start, end, as_of, today, version)
        events.sort(key=lambda e: (e["start_date"], e["type"], e["status"]))
        known = known_overrides(as_of) if country in OFFICIAL else {}
        frame = cal.build_calendar(
            start,
            end,
            country,
            profile.city,
            payday or cal.DEFAULT_PAYDAY,
            overrides=None,
            announced={k: a.month_start for k, a in known.items()},
        )
        days = [_day(profile, country, ts.date(), row, events, as_of) for ts, row in frame.iterrows()]
        # schedule and cutoff are listed when missing but do not lower the CALENDAR coverage (contract §3)
        status = "none" if country is None else ("partial" if set(missing) - BRANCH_FIELDS else "full")
        out_branches.append(
            {
                "branch_id": profile.branch_id,
                "country": country,
                "jurisdiction": profile.jurisdiction,
                "city": profile.city,
                "timezone": profile.timezone if zone else None,
                "local_now": local_now,
                "business_date_now": today.isoformat() if today else None,
                "coverage": {"status": status, "missing": missing, "warnings": warnings},
                "days": days,
                "events": events,
            }
        )
    return {
        "contract_version": CONTRACT_VERSION,
        "calendar_version": version,
        "as_of": as_of.isoformat(),
        "branches": out_branches,
    }


def _day(
    profile: BranchCalendarProfile, country: str | None, d: date, row: pd.Series, events: list[dict], as_of: datetime
) -> dict[str, Any]:
    hijri = None
    if country in OFFICIAL or country in FALLBACK:
        m = int(row["hijri_month"])
        hijri = {
            "year": int(row["hijri_year"]),
            "month": m,
            "month_en": MONTHS[m][0],
            "month_ar": MONTHS[m][1],
            "day": int(row["hijri_day"]),
            "authority": OFFICIAL.get(country or "", "umm_al_qura_fallback"),
            "status": str(row["status"]) if country in OFFICIAL else "expected",
        }
    weekend = None if pd.isna(row["weekend"]) else bool(row["weekend"])
    if (profile.jurisdiction or "").upper() in UNVERIFIED_WEEKEND:
        weekend = None
    schedule, closure = _schedule_on(profile, d, as_of), _closure_on(profile, d, as_of)
    is_open: bool | None
    is_closed: bool | None
    if schedule is not None:
        open_day = d.weekday() in schedule.open_weekdays
        if closure is not None:
            open_day = closure.kind == "open"
        is_open, is_closed = open_day, not open_day
    else:  # no declared schedule: only a declared closure says anything
        is_open = True if closure is not None and closure.kind == "open" else None
        is_closed = True if closure is not None and closure.kind == "closed" else None
    iso = d.isocalendar()
    active = [  # a cancelled event stays listed in `events`, never active on a day
        e["event_id"]
        for e in events
        if e["status"] != "cancelled" and e["start_date"] <= d.isoformat() <= e["end_date"]
    ]
    return {
        "date": d.isoformat(),
        "weekday": d.weekday(),
        "weekday_en": WEEKDAYS[d.weekday()][0],
        "weekday_ar": WEEKDAYS[d.weekday()][1],
        "iso_year": iso.year,
        "iso_week": iso.week,
        "hijri": hijri,
        "is_weekend": weekend,
        "is_open": is_open,
        "is_closed": is_closed,
        "schedule_status": "declared" if schedule is not None else "unknown",
        "event_ids": active,
    }


def maintenance_warnings(country: str, as_of: datetime, months: int = MAINTENANCE_MONTHS) -> list[str]:
    """Contract §5 maintenance: every movable event in the next `months` months has an expected date (normal: no
    confirmation yet), and an expected start that has passed within the last `months` months without a recorded
    announcement is flagged, never silently kept."""
    today = as_of.date()
    known = known_overrides(as_of)
    out = []
    y_now = cal.Gregorian(today.year, today.month, today.day).to_hijri().year
    for y in range(y_now - 2, y_now + 3):
        for m, name in ((9, "Ramadan"), (10, "Shawwal"), (12, "Dhu al-Hijjah")):
            try:
                expected = cal.umm_al_qura_month_start(y, m)
            except Exception as exc:  # noqa: BLE001 (no expected date: reported, never an empty calendar)
                out.append(f"{country} {name} {y}: no expected date ({type(exc).__name__})")
                continue
            ahead = (expected - today).days
            if 0 <= ahead <= months * 31:
                continue  # an expected date in the window: fine, confirmation comes later
            if -months * 31 <= ahead < 0 and (y, m) not in known:
                out.append(
                    f"{country} {name} {y}: expected start {expected} has passed without a recorded "
                    "announcement (data/calendars/sa_overrides.csv)"
                )
    return out


# ---------------------------------------------------------------- the assistant tool (contract §4)
TOOL_NAME = "get_calendar_context"
TOOL_SCHEMA: dict[str, Any] = {
    "name": TOOL_NAME,
    "description": (
        "Official calendar context for the user's branches: business dates, Hijri dates, weekends, declared "
        "opening/closure, holidays, Ramadan and Eid (expected or confirmed), as known now. Use it for any question "
        "about dates or upcoming events. Never work out a date yourself."
    ),
    "input_schema": {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "branch_ids": {
                "type": "array",
                "items": {"type": "string"},
                "maxItems": 50,
                "description": "Branches to describe; omit for all of the user's branches.",
            },
            "start_date": {"type": "string", "format": "date", "description": "First business date (YYYY-MM-DD)."},
            "end_date": {
                "type": "string",
                "format": "date",
                "description": "Last business date, at most 92 days after start_date.",
            },
            "include_days": {"type": "boolean", "default": True, "description": "false: events and coverage only."},
        },
        "required": ["start_date", "end_date"],
    },
}


def run_tool(
    arguments: Mapping[str, Any],
    *,
    allowed: Sequence[BranchCalendarProfile],
    now: datetime,
    custom_events: Sequence[CustomEvent] = (),
) -> dict[str, Any]:
    """Validate, call calendar_context, return its output unchanged (minus `days` when include_days is false).
    `allowed`: the session's branches (one tenant). Errors come back as {"error": {"code", "message"}}, including a
    second tenant among the branches or custom events (`tenant_mismatch`, with no other tenant's id in the text)."""

    def error(code: str, message: str) -> dict[str, Any]:
        return {"error": {"code": code, "message": message}}

    props = TOOL_SCHEMA["input_schema"]["properties"]
    unknown = set(arguments) - set(props)
    if unknown:
        return error("invalid_arguments", f"unknown arguments: {sorted(unknown)}")
    try:
        start = date.fromisoformat(str(arguments["start_date"]))
        end = date.fromisoformat(str(arguments["end_date"]))
    except (KeyError, ValueError) as exc:
        return error("invalid_arguments", f"start_date and end_date must be YYYY-MM-DD dates ({exc})")
    if end < start or (end - start).days > MAX_RANGE_DAYS:
        return error(
            "invalid_range", f"end_date must be on or after start_date and at most {MAX_RANGE_DAYS} days later"
        )
    by_id = {b.branch_id: b for b in allowed}
    wanted = arguments.get("branch_ids")
    if wanted is not None:
        if not isinstance(wanted, list) or not all(isinstance(b, str) for b in wanted) or len(wanted) > 50:
            return error("invalid_arguments", "branch_ids must be a list of at most 50 branch ids")
        if missing := [b for b in wanted if b not in by_id]:
            return error("unknown_branch", f"not one of your branches: {missing}")
    selected = [by_id[b] for b in wanted] if wanted is not None else list(allowed)
    include_days = arguments.get("include_days", True)
    if not isinstance(include_days, bool):
        return error("invalid_arguments", "include_days must be true or false")
    try:
        result = calendar_context(selected, start, end, now, custom_events)
    except ValueError as exc:  # code review, 23 Dec 2026: it escaped the tool instead of coming back as an error
        if "tenant" in str(exc):
            return error("tenant_mismatch", "the session's branches or custom events belong to more than one tenant")
        return error("invalid_request", str(exc))
    if not include_days:
        for b in result["branches"]:
            b.pop("days")
    return result
