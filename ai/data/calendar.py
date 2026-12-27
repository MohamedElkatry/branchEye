"""The Saudi calendar layer (forecast plan step 3): one deterministic function used by marts, models, intervals,
alerts and the assistant. The LLM never works dates out.

    build_calendar(start, end, country, city=None, payday_day=27, overrides=..., as_of=None) -> DataFrame

One row per date (index), as known on `as_of` (point in time; None = everything known):
    hijri_year / hijri_month / hijri_day   Umm al-Qura (hijridate), month starts corrected by announced overrides
    weekend            per country with effective dates (SA Fri-Sat since 29 Jun 2013; AE Sat-Sun since 2022;
                       EG Fri-Sat); <NA> when the country is unknown: never a default
    ramadan_day        1..29/30, <NA> outside Ramadan; last_10_nights: Ramadan day 21 onwards
    eid_fitr_day       Eid al-Fitr window: 1 = 1 Shawwal, 0 = the eve, -2..7 (3 days before to 6 days after
                       Eid day 1); <NA> outside. Official holiday lengths need a cited source: not in this table
    eid_adha_day       same around 10 Dhu al-Hijjah; arafah: 9 Dhu al-Hijjah
    founding_day       22 Feb (from 2022); national_day: 23 Sep
    payday             the tenant's payday (default the 27th), moved to the previous workday off a weekend
    hajj_season        1-13 Dhu al-Hijjah, Makkah and Madinah branches only; umrah_peak: Ramadan, same cities
    school_holiday     from data/calendars/sa_school_holidays.csv; <NA> (unknown) until a cited source is entered;
                       national rows only for now (a regional row is refused, never applied to every region)
    riyadh_season      from data/calendars/sa_riyadh_season.csv, Riyadh only; <NA> until a cited source is entered
    status             "confirmed" when an announced override fixes the Hijri month around that date, else "expected"
    source             where the Hijri date came from

Moon sighting: Ramadan, Shawwal (Eid al-Fitr) and Dhu al-Hijjah (Eid al-Adha) can start a day off Umm al-Qura. An
operator adds a row to sa_overrides.csv with the announcement time; it counts only from then (as_of), and
changed_dates + forecasts_to_rerun list the published forecasts it affects (.NET triggers the re-run).
"""

from __future__ import annotations

import csv
import os
import sys
from collections.abc import Iterator
from datetime import date, datetime, timedelta
from functools import lru_cache
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
from hijridate import Gregorian, Hijri

TABLES = Path(__file__).resolve().parent / "calendars"
MONTH_STARTS = TABLES / "sa_month_starts.csv"
OVERRIDES = TABLES / "sa_overrides.csv"  # Saudi moon sightings: apply to Saudi branches only
# Moon-sighting overrides from config: a file the operator mounts (same columns as OVERRIDES), read after the bundled
# table, so an announcement counts without a new image (runbook: docs/runbooks/MOON_SIGHTING.md)
CONFIG_OVERRIDES_ENV = "BE_CALENDAR_OVERRIDES"
OVERRIDE_COLUMNS = ("event", "hijri_year", "month_start", "announced_at", "source")
MAX_SIGHTING_SHIFT = 2  # days a month start may differ from Umm al-Qura; more is a typo (wrong year or month)
SAUDI_TIME = ZoneInfo("Asia/Riyadh")  # an announcement written without a UTC offset is Saudi local time
# Countries whose Islamic holidays follow the Hijri calendar closely enough to use Umm al-Qura dates here (their own
# moon sightings are not in this module; only Saudi Arabia's are, in OVERRIDES)
HIJRI_HOLIDAY_COUNTRIES = frozenset({"SA", "AE", "EG", "KW", "QA", "BH", "OM", "JO"})
SCHOOL_HOLIDAYS = TABLES / "sa_school_holidays.csv"
RIYADH_SEASON = TABLES / "sa_riyadh_season.csv"

RAMADAN, SHAWWAL, DHU_AL_HIJJAH = 9, 10, 12
EVENT_MONTH = {"ramadan": RAMADAN, "shawwal": SHAWWAL, "dhu_al_hijjah": DHU_AL_HIJJAH}
EID_WINDOW = range(-3, 7)  # 3 days before the eve .. 6 days after Eid day 1
LAST_NIGHTS_FROM = 21
HAJJ_DAYS = range(1, 14)  # 1-13 Dhu al-Hijjah
HOLY_CITIES = {"makkah", "mecca", "madinah", "medina", "al madinah"}
# (weekday numbers, Monday = 0, effective from)
WEEKENDS: dict[str, list[tuple[frozenset[int], date]]] = {
    "SA": [(frozenset({3, 4}), date(1900, 1, 1)), (frozenset({4, 5}), date(2013, 6, 29))],
    "AE": [(frozenset({4, 5}), date(1900, 1, 1)), (frozenset({5, 6}), date(2022, 1, 1))],
    "EG": [(frozenset({4, 5}), date(1900, 1, 1))],
    # benchmark and demo countries (Maven coffee demo, Sandwich: US; Rossmann: DE)
    "US": [(frozenset({5, 6}), date(1900, 1, 1))],
    "DE": [(frozenset({5, 6}), date(1900, 1, 1))],
}
FOUNDING_DAY_FROM = 2022
DEFAULT_PAYDAY = 27
COLUMNS = (
    "hijri_year", "hijri_month", "hijri_day", "weekend", "ramadan_day", "last_10_nights", "eid_fitr_day",
    "eid_adha_day", "arafah", "founding_day", "national_day", "payday", "hajj_season", "umrah_peak",
    "school_holiday", "riyadh_season", "status", "source",
)  # fmt: skip


def calendar_version(tables: Path | None = None) -> str:
    """Content hash of every calendar table (data/calendars/*.csv: month starts, moon-sighting overrides, school
    holidays, Riyadh Season), of the config overrides file (BE_CALENDAR_OVERRIDES) and of the hijridate release that
    computes Umm al-Qura: changes whenever a row or the library changes (F14), so a forecast or a calendar answer can
    say which calendar it used."""
    import hashlib
    from importlib import metadata

    digest = hashlib.sha256()
    for path in sorted(Path(tables or TABLES).glob("*.csv")):
        digest.update(path.name.encode() + b"\0" + path.read_bytes() + b"\0")
    if tables is None and (extra := config_overrides()) is not None:
        digest.update(b"config\0" + extra.read_bytes() + b"\0")
    digest.update(f"hijridate=={metadata.version('hijridate')}".encode())
    return f"cal-{digest.hexdigest()[:12]}"


def umm_al_qura_month_start(hijri_year: int, hijri_month: int) -> date:
    g = Hijri(hijri_year, hijri_month, 1).to_gregorian()
    return date(g.year, g.month, g.day)


def local_date(ts: pd.Timestamp, timezone: str) -> date:
    """The business date of a UTC timestamp in the branch's time zone (Asia/Riyadh for Saudi branches)."""
    return pd.Timestamp(ts).tz_convert(timezone).date()


def config_overrides() -> Path | None:
    """The operator's overrides file (BE_CALENDAR_OVERRIDES), or None when unset. Set but missing is an error: an
    announcement the operator entered is never dropped silently."""
    value = os.environ.get(CONFIG_OVERRIDES_ENV, "").strip()
    if not value:
        return None
    path = Path(value)
    if not path.is_file():
        raise FileNotFoundError(f"{CONFIG_OVERRIDES_ENV}={value}: no such file (moon-sighting overrides from config)")
    return path


def override_files(path: Path | None) -> list[Path]:
    """The override tables to read for `path`: the table itself, then the config file when `path` is the bundled
    Saudi table (Saudi announcements; never added to a table given for another purpose)."""
    if path is None or not Path(path).exists():
        return []
    extra = config_overrides() if Path(path) == Path(OVERRIDES) else None
    return [Path(path)] + ([extra] if extra is not None else [])


def override_rows(path: Path | None) -> Iterator[dict[str, str]]:
    """Every row of the override tables for `path`, checked (check_override_rows): an invalid row stops the run."""
    for file in override_files(path):
        stat = file.stat()  # read again whenever the file changes (an operator adds an announcement)
        yield from (dict(row) for row in _checked_rows(str(file), stat.st_mtime_ns, stat.st_size))


@lru_cache(maxsize=32)
def _checked_rows(file: str, mtime_ns: int, size: int) -> tuple[dict[str, str], ...]:
    rows = _read_rows(Path(file))
    if errors := check_override_rows(rows):
        raise ValueError(f"{file}: invalid moon-sighting override: " + "; ".join(errors))
    return tuple(rows)


def _read_rows(path: Path) -> list[dict[str, str]]:
    with open(path, newline="") as f:
        reader = csv.DictReader(f)
        if tuple(reader.fieldnames or ()) != OVERRIDE_COLUMNS:
            raise ValueError(f"{path}: columns must be {','.join(OVERRIDE_COLUMNS)}, found {reader.fieldnames}")
        return list(reader)


def check_override_rows(rows: list[dict[str, str]]) -> list[str]:
    """What is wrong with override rows (empty: valid). A month start more than MAX_SIGHTING_SHIFT days from Umm
    al-Qura, an announcement long before or after it, or a row without a source is refused."""
    errors = []
    for n, row in enumerate(rows, start=2):  # line numbers as in the file (line 1 is the header)
        try:
            if row["event"] not in EVENT_MONTH:
                raise ValueError(f"unknown event {row['event']!r}; expected one of {sorted(EVENT_MONTH)}")
            year, month = int(row["hijri_year"]), EVENT_MONTH[row["event"]]
            start = date.fromisoformat(row["month_start"])
            expected = umm_al_qura_month_start(year, month)
            if abs(shift := (start - expected).days) > MAX_SIGHTING_SHIFT:
                raise ValueError(f"month_start {start} is {shift:+d} days from Umm al-Qura {expected}")
            announced = announced_at(row)
            if not -3 <= (announced.date() - start).days <= 1:
                raise ValueError(f"announced_at {announced.date()} is not within 3 days before to 1 day after {start}")
            if not (row.get("source") or "").strip():
                raise ValueError("source is empty: say who announced it and where")
        except (ValueError, TypeError, OverflowError) as exc:
            errors.append(f"line {n}: {exc}")
    return errors


def announced_at(row: dict[str, str]) -> datetime:
    """The row's announcement time; one written without a UTC offset is read as Riyadh time (the table holds Saudi
    announcements), so such a row never stops a forecast."""
    moment = datetime.fromisoformat(row["announced_at"])
    return moment if moment.tzinfo is not None else moment.replace(tzinfo=SAUDI_TIME)


def announced_overrides(path: Path | None, as_of: date | None) -> dict[tuple[int, int], date]:
    """(hijri_year, month) -> corrected month start, for overrides announced on or before as_of (the latest
    announcement of a month wins; the bundled table and the config file together)."""
    out = {}
    for row in sorted(override_rows(path), key=announced_at):
        announced = date.fromisoformat(row["announced_at"][:10])
        if as_of is None or announced <= as_of:
            out[(int(row["hijri_year"]), EVENT_MONTH[row["event"]])] = date.fromisoformat(row["month_start"])
    return out


def _periods(path: Path) -> list[tuple[date, date]] | None:
    """Date ranges from a sourced table; None when the table has no rows (unknown). A row for one region is refused:
    applying it to every branch would be wrong, and regions are not matched yet."""
    if not path.exists():
        return None
    with open(path, newline="") as f:
        rows = [r for r in csv.DictReader(f) if r.get("source")]
    if not rows:
        return None
    regional = [r for r in rows if (r.get("region") or "").strip().lower() not in ("", "all", "national")]
    if regional:
        raise ValueError(f"{path}: region-specific rows are not supported yet ({regional[0]['region']!r})")
    return [(date.fromisoformat(r["start"]), date.fromisoformat(r["end"])) for r in rows]


def _weekend(country: str | None, d: date) -> bool | None:
    rules = WEEKENDS.get((country or "").upper())
    if not rules:
        return None
    days = [w for w, since in rules if since <= d][-1]
    return d.weekday() in days


def weekend_flags(dates: pd.Series, countries: pd.Series) -> pd.Series:
    """Weekend per row for (date, country) pairs, e.g. a branch x day mart; <NA> where the country is unknown."""
    out = pd.Series(pd.NA, index=dates.index, dtype="boolean")
    for country in countries.dropna().unique():
        rows = countries == country
        out[rows] = [_weekend(country, d) for d in pd.to_datetime(dates[rows]).dt.date]
    return out


def _payday(year: int, month: int, payday_day: int, country: str | None) -> date:
    """The tenant's payday for a month, moved back to the previous workday when it falls on a weekend (this can
    move it into the previous month). An unknown country has no weekend, so the day is not moved."""
    last = (date(year + (month == 12), month % 12 + 1, 1) - timedelta(days=1)).day
    p = date(year, month, min(payday_day, last))
    while _weekend(country, p):
        p -= timedelta(days=1)
    return p


def _is_payday(d: date, payday_day: int, country: str | None) -> bool:
    nxt = (d.year + (d.month == 12), d.month % 12 + 1)
    return d in (_payday(d.year, d.month, payday_day, country), _payday(*nxt, payday_day, country))


def build_calendar(
    start: date,
    end: date,
    country: str | None,
    city: str | None = None,
    payday_day: int = DEFAULT_PAYDAY,
    overrides: Path | None = OVERRIDES,
    as_of: date | None = None,
    announced: dict[tuple[int, int], date] | None = None,
) -> pd.DataFrame:
    """`announced`: overrides already read for as_of (announced_overrides), used instead of reading the file."""
    corrected = announced_overrides(overrides, as_of) if announced is None else announced
    days = pd.date_range(start, end, freq="D")
    holy = (city or "").strip().lower() in HOLY_CITIES
    school = _periods(SCHOOL_HOLIDAYS)
    season = _periods(RIYADH_SEASON) if (city or "").strip().lower() == "riyadh" else []
    # the Hijri month of each day, from (corrected) month starts around the range
    gy0, gy1 = Gregorian(start.year, 1, 1).to_hijri().year - 1, Gregorian(end.year, 12, 31).to_hijri().year + 1
    starts = sorted(
        (corrected.get((y, m), umm_al_qura_month_start(y, m)), y, m, (y, m) in corrected)
        for y in range(gy0, gy1 + 1)
        for m in range(1, 13)
    )
    rows = []
    for ts in days:
        d = ts.date()
        ms, hy, hm, confirmed = [s for s in starts if s[0] <= d][-1]
        hd = (d - ms).days + 1
        # an Eid window can start in the month before it
        fitr_idx = _window_index(d, [s[0] for s in starts if s[2] == SHAWWAL])
        adha_idx = _window_index(d, [s[0] + timedelta(days=9) for s in starts if s[2] == DHU_AL_HIJJAH])
        rows.append(
            {
                "hijri_year": hy,
                "hijri_month": hm,
                "hijri_day": hd,
                "weekend": _weekend(country, d),
                "ramadan_day": hd if hm == RAMADAN else None,
                "last_10_nights": hm == RAMADAN and hd >= LAST_NIGHTS_FROM,
                "eid_fitr_day": fitr_idx,
                "eid_adha_day": adha_idx,
                "arafah": hm == DHU_AL_HIJJAH and hd == 9,
                "founding_day": d.month == 2 and d.day == 22 and d.year >= FOUNDING_DAY_FROM,
                "national_day": d.month == 9 and d.day == 23,
                "payday": _is_payday(d, payday_day, country),
                "hajj_season": holy and hm == DHU_AL_HIJJAH and hd in HAJJ_DAYS,
                "umrah_peak": holy and hm == RAMADAN,
                "school_holiday": None if school is None else any(a <= d <= b for a, b in school),
                "riyadh_season": None if season is None else any(a <= d <= b for a, b in season),
                "status": "confirmed" if confirmed or _near_confirmed(d, starts) else "expected",
                "source": "override" if confirmed else "umm_al_qura (hijridate)",
            }
        )
    df = pd.DataFrame(rows, index=days)
    for c in ("weekend", "school_holiday", "riyadh_season"):
        df[c] = df[c].astype("boolean")
    for c in ("ramadan_day", "eid_fitr_day", "eid_adha_day"):
        df[c] = df[c].astype("Int64")
    return df[list(COLUMNS)]


def _window_index(d: date, day_ones: list[date]) -> int | None:
    """Index of d in the window around an Eid (1 = Eid day 1, 0 = the eve), or None outside every window."""
    for one in day_ones:
        k = (d - one).days + 1
        if k - 1 in EID_WINDOW:
            return k
    return None


def _near_confirmed(d: date, starts: list[tuple[date, int, int, bool]]) -> bool:
    """A day in the Eid al-Fitr window before a confirmed 1 Shawwal counts as confirmed too. (The Eid al-Adha
    window, 8-17 Dhu al-Hijjah, lies inside its month, so the month's own status covers it.)"""
    return any(confirmed and m == SHAWWAL and (d - s).days in EID_WINDOW for s, _, m, confirmed in starts)


def changed_dates(old: pd.DataFrame, new: pd.DataFrame) -> list[date]:
    """Dates whose forecast-relevant event features differ between two views (e.g. before and after an override).
    The raw Hijri day number shifts for weeks after a moved month start, but no forecast uses it directly."""
    cols = [c for c in COLUMNS if c not in ("status", "source", "hijri_year", "hijri_month", "hijri_day")]
    a, b = old.reindex(new.index)[cols], new[cols]
    diff = ~((a == b) | (a.isna() & b.isna())).fillna(False).all(axis=1)
    return [d.date() for d in new.index[diff.to_numpy()]]


def forecasts_to_rerun(changed: list[date], horizons: dict[str, tuple[date, date]]) -> list[str]:
    """Branches whose published horizon (first, last forecast day) contains a changed date."""
    return sorted(b for b, (first, last) in horizons.items() if any(first <= d <= last for d in changed))


def write_month_starts(path: Path = MONTH_STARTS, years: range = range(1444, 1451)) -> None:
    """Regenerate the committed table from Umm al-Qura (run: python -m data.calendar)."""
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["hijri_year", "hijri_month", "month_start"])
        for y in years:
            for m in (RAMADAN, SHAWWAL, DHU_AL_HIJJAH):
                w.writerow([y, m, umm_al_qura_month_start(y, m).isoformat()])


def main(argv: list[str]) -> int:
    """`python -m data.calendar`: regenerate the month starts; `python -m data.calendar check FILE`: check an
    overrides file before it is mounted (exit 1 with the reasons when invalid)."""
    if argv[:1] == ["check"] and len(argv) == 2:
        try:
            errors = check_override_rows(_read_rows(Path(argv[1])))
        except (OSError, ValueError) as exc:
            errors = [str(exc)]
        print("\n".join(errors) if errors else f"{argv[1]}: valid")
        return 1 if errors else 0
    write_month_starts()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
