# Calendar layer (`data/calendar.py`)

Forecast plan step 3 (`docs/plans/FORECAST_COMPLETE.md`). One deterministic function, `build_calendar(start, end,
country, city=None, payday_day=27, overrides=..., as_of=None)`, gives one row per date for marts, models, intervals,
alerts and the assistant. The LLM never works dates out. The marts weekend uses it; step 4 (engine 0.8.0) wired it
into the forecast models behind `BE_FORECAST_CALENDAR` (off: failed the accuracy bar; see "In the models" below).

## What each column means

| Column | Rule |
|---|---|
| `hijri_year/month/day` | Umm al-Qura via `hijridate` (MIT, 1343-1500 AH), month starts corrected by announced overrides |
| `weekend` | per country with effective dates: SA Fri-Sat since 29 Jun 2013 (Thu-Fri before); AE Sat-Sun since 1 Jan 2022 (Fri-Sat before); EG Fri-Sat; US and DE Sat-Sun (demo and benchmark data). **Unknown country: `<NA>`, never a default** |
| `ramadan_day`, `last_10_nights` | 1..29/30 in Ramadan, else `<NA>`; last 10 nights from Ramadan 21 |
| `eid_fitr_day`, `eid_adha_day` | window index around Eid day 1 (1 Shawwal; 10 Dhu al-Hijjah): -2..7, 0 = the eve; else `<NA>` |
| `arafah` | 9 Dhu al-Hijjah |
| `founding_day`, `national_day` | 22 Feb (from 2022), 23 Sep |
| `payday` | the tenant's payday (default the 27th, government salary day; private sector varies, D11), moved to the previous workday when on a weekend, possibly into the previous month; not moved when the country is unknown |
| `hajj_season`, `umrah_peak` | 1-13 Dhu al-Hijjah and Ramadan, Makkah and Madinah branches only |
| `school_holiday` | `data/calendars/sa_school_holidays.csv`; `<NA>` until a Ministry of Education source is entered. National rows only: a regional row is refused, not applied to every region |
| `riyadh_season` | `data/calendars/sa_riyadh_season.csv`, Riyadh branches only; `<NA>` until a cited source is entered |
| `status` | `confirmed` when an announced override fixes that Hijri month (and the Eid al-Fitr window before a confirmed 1 Shawwal), else `expected` |
| `source` | `override` or `umm_al_qura (hijridate)` |

Official Eid holiday lengths are not in the table: they need a cited source first (plan step 3).

Business dates: `local_date(ts, "Asia/Riyadh")` turns a UTC timestamp into the branch's local day (23:30 UTC is the
next day in Riyadh).

## Point in time and moon sighting

Umm al-Qura dates count as known in advance but stay `expected`. A moon-sighting change (start of Ramadan, Shawwal or
Dhu al-Hijjah) is a row in `data/calendars/sa_overrides.csv` (`event, hijri_year, month_start, announced_at,
source`), or, without a new image, in the config file the operator mounts (`BE_CALENDAR_OVERRIDES`, same columns, read
after the bundled table; runbook `docs/runbooks/MOON_SIGHTING.md`). It counts only from `announced_at`, so
`build_calendar(..., as_of=day)` is what was known that day and an earlier view never changes; the latest
announcement of a month wins. Every row is checked (`python -m data.calendar check FILE`): an unknown event, a month
start more than 2 days from Umm al-Qura, an announcement far from it or an empty source is refused, the run fails
rather than use it, and `/internal/health` answers 503. `calendar_version` hashes the config file too. `changed_dates(old, new)` lists the dates whose event
features moved, and `forecasts_to_rerun(changed, horizons)` the branches whose published horizon contains one;
.NET triggers the re-run.

## Marts (closes F-06)

`branch_daily.is_weekend` is per branch, from the branch's `country` (`Marts.branch_countries`). A branch without a
known country gets `<NA>` and a logged warning. It was `dow >= 5` (Sat-Sun) for every branch.

## In the models (step 4, `engines/forecast/calendar_features.py`)

`features_for(meta, start, end, as_of)` turns the table into 0/1 model features per date, as known on `as_of`:
`holiday` (Founding and National Day for SA, plus the branch's declared public holidays), `pre_holiday`,
`post_holiday`, `payday` (SA: the 27th; other countries only when declared), `ramadan`, `last_10_nights`, `eid_eve`
(Arafah is the al-Adha eve), `eid_1_3`, `eid_4_7`. Hijri events apply in SA, AE and EG only. A branch with no country
and no declared holidays gets no features. `segment` labels each date eid / ramadan / holiday_week / normal for
scoring. How each model uses them: `docs/FORECAST_ENGINE.md` (F2, Calendar). Off by default; `BE_FORECAST_CALENDAR=1` turns it on.

## Policy: Eid and the last ten nights of Ramadan in the forecast (any year)

Nothing here is tied to a year or a launch date: the days come from Umm al-Qura (`hijridate`, 1343-1500 AH) and the
announced overrides, recomputed for every run.

| Days | Adjusted (the number) | Flagged (C-027, on every forecast point) |
|---|---|---|
| Ramadan, its last ten nights (Ramadan 21 to its end) | only with `BE_FORECAST_CALENDAR=1` (off by default; the one gate for every model since 0.16.0, 26 Dec 2026: until 0.15.1 the pooled model took these inputs whatever the flag said): the pooled model takes `ramadan` and `last_10_nights` as inputs, the per-branch models (ETS, Theta, AutoARIMA) as day-class factors learned from the branch's own past Ramadan days (none with fewer than 3 such days); seasonal naive and the foundation models never; the hourly split uses the branch's own past Ramadan hours only | `calendar_events`: `ramadan`, `last_10_nights` |
| Eid al-Fitr and Eid al-Adha: the eve (the last day of Ramadan; Arafah), days 1-7 | as above, with the inputs `eid_eve`, `eid_1_3`, `eid_4_7`; a closure on Eid is never guessed: only a closure .NET declares sets the point to 0 | `eid_al_fitr_eve`, `eid_al_fitr`, `eid_al_adha_eve`, `eid_al_adha` |
| any of these | intervals: with `BE_FORECAST_CALENDAR=1` a Ramadan or Eid day gets its own interval width, from past days of that segment (pooled over weekdays), else the normal width; scoring and live accuracy report the `ramadan` and `eid` segments separately | `calendar_status`: `expected` (Umm al-Qura, nothing announced) or `confirmed` (the country's authority announced the month start; the last ten nights and the Eid al-Fitr eve only once 1 Shawwal is announced) |

- Countries: Saudi Arabia (official: Umm al-Qura and Saudi announcements), and on the Umm al-Qura fallback the UAE,
  Egypt, Kuwait, Qatar, Bahrain, Oman and Jordan. A Saudi announcement moves Saudi branches only. A branch with no
  country gets no Hijri days, never a guess.
- A flag says what the day is, whether or not the served model adjusted for it: .NET and the reader see that a
  number falls on Eid or in the last ten nights, and whether that date is still `expected`.
- When an announcement moves a date, `changed_dates` and `forecasts_to_rerun` list the published forecasts whose
  horizon holds it; .NET re-runs them (runbook: `docs/runbooks/MOON_SIGHTING.md`).
- `BE_FORECAST_CALENDAR` stays off until Mohamed decides (recommendation and evidence:
  `docs/review/CALENDAR_DEFAULT.md`).

## Tables and versions

`data/calendars/README.md` lists each table, its source and who maintains it. `sa_month_starts.csv` is generated
(`python -m data.calendar`) and a test checks `hijridate` still gives the same dates, so a library update cannot
silently move Ramadan or Eid.

### Changelog
- 2026-12-17, v1: month starts 1444-1450 from `hijridate` 2.6.0; no overrides; school holidays and Riyadh Season
  empty (unknown) until a cited source is entered.
