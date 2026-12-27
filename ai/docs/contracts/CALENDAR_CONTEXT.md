# Calendar Context Service: interface contract `calendar_context.v1`

Status: **INTERFACE PUBLISHED, IMPLEMENTATION IN PROGRESS** (22 Dec 2026, branch `fix/pre-launch-hardening`, Task 16).
Owner: the forecast side. Consumers: the forecast engine, M3 insights, closure/promotion logic, the assistant
(`get_calendar_context` tool, branch `feat/assistant-agents`) and, through a handoff, .NET/frontend labels.
Fields may be **added** within `calendar_context.v1`; none is renamed or removed without a new version.

## 1. Rules
1. **One source.** Every date question (Hijri date, weekend, business date, holiday, Ramadan/Eid phase) is answered
   by this service. No consumer, and never the LLM, computes a date, a Hijri date or an event.
2. **Deterministic and point in time.** Same request (including `as_of`) + same `calendar_version` = same answer.
   Every event, announcement and schedule in the answer was published on or before `as_of`.
3. **Expected vs confirmed.** A movable event (Ramadan, Eid, Arafah, Islamic New Year) has an `expected` record
   (source + publication time) and, once every date it spans is announced, a separate `confirmed` record. Ramadan
   and its last ten nights end the day before 1 Shawwal, so they are confirmed only when 1 Shawwal is announced too;
   until then the days already show the announced 1 Ramadan as `confirmed`. The expected record is never
   overwritten. Before the announcement's `published_at`, a query sees only the expected one.
4. **Per-country authority.** Saudi Arabia: Umm al-Qura + Saudi announcements. Egypt: Dar al-Ifta. Other countries:
   their own authority. One country's announcement is never used for another (Saudi moon sightings move Saudi
   branches only: review finding F9). A country with no records gets `coverage.status = "none"`, never an empty
   "nothing happens" answer.
   **Temporary fallback (Egypt, the UAE, Kuwait, Qatar, Bahrain, Oman, Jordan):** until each country's own
   authority's records are entered, its Hijri dates, Ramadan and Eids come from the Umm al-Qura table as an
   **unverified estimate**: `status: "expected"` always (never `confirmed`), `authority: "umm_al_qura_fallback"`,
   and `coverage.status: "partial"` with `coverage.missing` holding `hijri_authority:<CC>`. These are the countries
   `data/calendar.py` already treats as Hijri-holiday countries (M3 insights use it), and since Mohamed's decision of
   22 Dec 2026 the forecast's calendar inputs too (`engines/forecast/calendar_features.py` takes the country list and
   the announcement rule from this service; F8 fixed, a numeric change for those five countries recorded in the
   CHANGELOG). The fallback ends per country when its authority's records exist.
5. **Three separate flags.** `is_weekend` = the official weekly rest days of the jurisdiction (effective-dated); it
   does not mean the branch is closed. `is_open` / `is_closed` come only from the branch's declared schedule or a
   declared closure; **missing POS data never sets `is_closed`**. Unknown is `null`, never `false`.
6. **Tenant isolation.** `tenant_id` comes from the authenticated session, never from tool arguments; `branch_ids`
   must be a subset of the session's branches (Tool Gateway rule).

## 2. Python interface (`data/calendar_context.py`)

```python
def calendar_context(
    branches: Sequence[BranchCalendarProfile],  # from the snapshot (.NET), already scoped to one tenant
    start: date,  # first business date, inclusive
    end: date,  # last business date, inclusive; at most 92 days after start
    as_of: datetime,  # timezone-aware; what was known at this moment
    custom_events: Sequence[CustomEvent] = (),  # tenant events from .NET (optional)
) -> CalendarContext: ...
```

`BranchCalendarProfile` (input, from .NET; handoff `docs/handoff/CALENDAR_FIELDS.md`):

| Field | Type | Notes |
|---|---|---|
| `tenant_id` | string | all profiles in one call share it |
| `branch_id` | string | |
| `country` | ISO 3166-1 alpha-2 or null | null: coverage `none` |
| `jurisdiction` | ISO 3166-2 or null | e.g. `AE-DU`, `SA-01`; weekend rules may differ by emirate |
| `city` | string or null | holy-city and city-season events (Makkah, Madinah, Riyadh) |
| `timezone` | IANA name or null | e.g. `Asia/Riyadh`; null: local time and business date `null` |
| `business_day_cutoff` | `HH:MM` or null | local time; a sale before it belongs to the previous business date |
| `schedule` | `OperatingSchedule` or null | Task 11: weekly open days/hours, effective dates, exceptions, version |
| `schedule_version` | string or null | |

## 3. Output (`CalendarContext`, JSON-serialisable, the tool returns it unchanged)

```json
{
  "contract_version": "calendar_context.v1",
  "calendar_version": "cal-2026.12.22-3f2a9c1e",
  "as_of": "2027-02-01T09:00:00+00:00",
  "branches": [
    {
      "branch_id": "JED-01",
      "country": "SA", "jurisdiction": "SA-02", "city": "Jeddah", "timezone": "Asia/Riyadh",
      "local_now": "2027-02-01T12:00:00+03:00",
      "business_date_now": "2027-02-01",
      "coverage": {"status": "full", "missing": [], "warnings": []},
      "days": [
        {
          "date": "2027-02-08",
          "weekday": 0, "weekday_en": "Monday", "weekday_ar": "الاثنين",
          "iso_year": 2027, "iso_week": 6,
          "hijri": {"year": 1448, "month": 9, "month_en": "Ramadan", "month_ar": "رمضان", "day": 1,
                    "authority": "umm_al_qura", "status": "expected"},
          "is_weekend": false,
          "is_open": null, "is_closed": null,
          "schedule_status": "unknown",
          "event_ids": ["SA-ramadan-1448-expected"]
        }
      ],
      "events": [
        {
          "event_id": "SA-ramadan-1448-expected",
          "type": "ramadan",
          "name_en": "Ramadan", "name_ar": "رمضان",
          "country": "SA", "jurisdiction": null,
          "start_date": "2027-02-08", "end_date": "2027-03-08",
          "status": "expected",
          "authority": "umm_al_qura", "source_ref": "data/calendars/sa_month_starts.csv",
          "published_at": "2026-12-17T00:00:00+00:00", "verified_at": "2026-12-22T00:00:00+00:00",
          "days_until_start": 7, "day_number": null, "days_since_end": null
        }
      ]
    }
  ]
}
```

| Field | Meaning |
|---|---|
| `calendar_version` | content hash of every calendar table used; changes whenever a row changes (goes into forecast provenance) |
| `local_now`, `business_date_now` | `as_of` in the branch's timezone, and its business date after the cutoff; null without a timezone |
| `coverage.status` | `full` (country, timezone, weekend rule and an authority's Hijri events known), `partial` (some of those missing, listed in `missing`), `none` (no country). A missing `schedule` or `business_day_cutoff` is listed in `missing` but does not lower the status |
| `coverage.missing` | e.g. `["timezone", "events:KW", "schedule"]` |
| `coverage.warnings` | e.g. an expected event whose date has passed without confirmation, no expected date in the next 18 months |
| `days[].date` | the business date |
| `days[].hijri.status` | `expected` (table or astronomical estimate) or `confirmed` (an announcement known by `as_of`) |
| `days[].is_weekend` | official rest day of the jurisdiction on that date; null when the country is unknown |
| `days[].is_open` / `is_closed` | from the declared schedule and declared closures only; null when no schedule is declared |
| `days[].schedule_status` | `declared` or `unknown` |
| `days[].event_ids` | events active that day (see `events`) |
| `events[]` | every event active or starting in `start..end`, as known by `as_of` |
| `events[].status` | `expected`, `confirmed`, or `cancelled` |
| `events[].type` | `ramadan`, `last_ten_nights`, `eid_al_fitr`, `eid_al_adha`, `arafah`, `hajj_season`, `islamic_new_year`, `national_day`, `founding_day`, `public_holiday`, `holiday_bridge`, `school_holiday`, `payday`, `major_event`, `custom` (open set) |
| `days_until_start`, `day_number`, `days_since_end` | phases relative to `as_of`'s business date (or to each day, in `days[]` consumers compute nothing) |

## 4. Assistant tool `get_calendar_context`

A thin wrapper: validates arguments, calls `calendar_context`, returns its output **unchanged**. No date logic.

```json
{
  "name": "get_calendar_context",
  "description": "Official calendar context for the user's branches: business dates, Hijri dates, weekends, declared opening/closure, holidays, Ramadan and Eid (expected or confirmed), as known now. Use it for any question about dates or upcoming events. Never work out a date yourself.",
  "input_schema": {
    "type": "object",
    "additionalProperties": false,
    "properties": {
      "branch_ids": {"type": "array", "items": {"type": "string"}, "maxItems": 50,
                     "description": "Branches to describe; omit for all of the user's branches."},
      "start_date": {"type": "string", "format": "date", "description": "First business date (YYYY-MM-DD)."},
      "end_date": {"type": "string", "format": "date", "description": "Last business date, at most 92 days after start_date."},
      "include_days": {"type": "boolean", "default": true, "description": "false: events and coverage only."}
    },
    "required": ["start_date", "end_date"]
  }
}
```

Server side (never from arguments): `tenant_id` and the allowed branches from the session; `as_of` = the server's
current time (UTC). Errors: `invalid_arguments` (an unknown argument or a bad value), `invalid_range` (end before
start, more than 92 days), `unknown_branch` (not in the session's branches), `tenant_mismatch` (the session's
branches or custom events span more than one tenant; the message names no other tenant's id), `invalid_request`
(anything else the service refuses). A question like "what is coming next week for my Jeddah branches?" is answered by calling the
tool with the branches whose `city` is Jeddah and next week's dates, then explaining `events` and `coverage`.

## 5. Coverage in the first release
Saudi Arabia: Hijri dates (Umm al-Qura + announced overrides), weekend (Fri-Sat since 29 Jun 2013), Ramadan, last ten
nights, Eid al-Fitr, Eid al-Adha, Arafah, Hajj season (Makkah/Madinah), Islamic New Year, National Day (23 Sep),
Founding Day (22 Feb, from 2022), payday (27th, moved off weekends), school holidays and Riyadh Season only where a
cited source is entered. `data/calendars/sa_overrides.csv` holds the **observed 1447 starts** (1 Ramadan 18 Feb, 1 Shawwal 20 Mar,
1 Dhu al-Hijjah 18 May 2026; Supreme Court via SPA, cited per row; entered 23 Dec 2026): those months are
`confirmed` (observed). Every other Saudi Hijri date is `expected` (calculated, Umm al-Qura) until an operator enters
a cited announcement.
Egypt, the UAE, Kuwait, Qatar, Bahrain, Oman, Jordan: Hijri events from the temporary Umm al-Qura fallback (rule 4),
always `expected`, coverage `partial`. Weekend rules exist in the repo for SA, AE (one federal rule) and EG only:
other countries list `weekend:<CC>` as missing, and Sharjah (`AE-SH`, whose government rest days differ) gets
`is_weekend: null` with `weekend:AE-SH` missing until its rule is verified from an official source.

## 6. Compatibility with what exists
Built on `data/calendar.py` (`build_calendar`) and `data/calendars/*.csv`; the forecast features
(`engines/forecast/calendar_features.py`) follow this service's country policy and announcement rule (parity test:
the forecast's Ramadan and Eid days equal the service's events in all eight countries); M3 insights use the same
`data/calendar.py` tables and the same eight countries.
**`BE_FORECAST_CALENDAR=0` does not keep the calendar out of the forecast:** the switch only covers the per-branch
models' calendar features. The pooled LightGBM (on by default) always takes the calendar as inputs
(`engines/forecast/pooled.py`, `features_for(..., force=True)`), so a new or changed calendar row (for example a
moon-sighting override) changes default forecasts. That is why `calendar_version` (a hash of every calendar table)
is in the forecast's config hash and provenance. What Task 16 guarantees is narrower: moving the forecast onto this
service, with the calendar tables unchanged, changes no forecast number.
