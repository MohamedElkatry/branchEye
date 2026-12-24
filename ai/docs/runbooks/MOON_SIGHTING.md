# Runbook: entering a moon-sighting announcement

**When:** Saudi Arabia's Supreme Court or Royal Court announces the start of Ramadan, Shawwal (Eid al-Fitr) or
Dhu al-Hijjah (Eid al-Adha), in any year. Until a month is announced, its dates come from Umm al-Qura and every
forecast point on those days says `calendar_status: "expected"`. Once it is announced, they say `"confirmed"`.
The last ten nights and the Eid al-Fitr eve are confirmed only when 1 Shawwal is announced (`docs/CALENDAR.md`).

**Who:** the AI operator on duty. Nothing here needs a code change or a new image.

## 1. Write the row
Add the row to the config file the containers mount (`BE_CALENDAR_OVERRIDES`, for example
`/etc/brancheye/sa_overrides.csv`). It has the same columns as `data/calendars/sa_overrides.csv`:

```csv
event,hijri_year,month_start,announced_at,source
shawwal,1448,2027-03-10,2027-03-08T20:15:00+03:00,"Supreme Court via SPA https://www.spa.gov.sa/... (crescent sighted)"
```

| Column | What to write |
|---|---|
| `event` | `ramadan`, `shawwal` or `dhu_al_hijjah` (the month that starts) |
| `hijri_year` | the Hijri year of that month (1448 for Shawwal 1448) |
| `month_start` | the Gregorian date of day 1 of the month **as announced** (`YYYY-MM-DD`) |
| `announced_at` | when it was announced, with its offset (`+03:00`). Without one it is read as Riyadh time. If the time is not stated, use the end of the announcement day (`T23:59:59+03:00`) |
| `source` | who announced it and where (SPA link). Never empty |

Write an announcement even when it equals Umm al-Qura: that turns `expected` into `confirmed`. A correction is a new
row with a later `announced_at`: the latest announcement of a month wins. Never edit or delete a past row: backtests
read what was known on each day.

## 2. Check it before mounting
```
python -m data.calendar check /etc/brancheye/sa_overrides.csv      # prints "valid", or each wrong line; exit 1
```

A row is refused when:
- the event is unknown;
- the month start is more than 2 days from Umm al-Qura (usually a wrong year or month);
- the announcement is not between 3 days before and 1 day after the month start;
- the date is not `YYYY-MM-DD`;
- the source is empty.

## 3. Deploy and confirm
- Mount the file and set `BE_CALENDAR_OVERRIDES` on every AI container. A running container picks up a changed file
  at its next read, so no restart is needed.
- `GET /internal/health` must answer `200`. When the file is missing or invalid it answers `503` with
  `errors.calendar_overrides` naming the reason. A run in the meantime never forecasts with a wrong calendar: the
  forecasts that need it fail with the reason.
- The run's `provenance.calendar_version` changes (it hashes the bundled tables and the config file).

## 4. Re-run the forecasts it moves
If the announcement moved a date, i.e. it differs from Umm al-Qura, `data.calendar.changed_dates(old, new)` lists
the dates whose events moved and `forecasts_to_rerun(changed, horizons)` lists the branches whose published horizon
holds one. .NET triggers those runs (`POST /internal/runs`). If it equals Umm al-Qura, only the status changes
(`expected` to `confirmed`), from the next run on.

## 5. Keep the record
At the next release, copy the row into `data/calendars/sa_overrides.csv` (reviewed in a PR) and add a line to the
changelog of `docs/CALENDAR.md`. The config file can then drop it, or keep it: reading the same row twice changes
nothing.

Only Saudi announcements go here. They apply to Saudi branches only. The UAE, Egypt, Kuwait, Qatar, Bahrain, Oman
and Jordan stay on Umm al-Qura until their own authorities are sourced (`data/calendar_context.py`).
