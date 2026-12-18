# Calendar tables (versioned; changelog in docs/CALENDAR.md)

| File | What | Source | Maintained by |
|---|---|---|---|
| `sa_month_starts.csv` | 1 Ramadan, 1 Shawwal, 1 Dhu al-Hijjah, Hijri 1444-1450 (2023-2029) | Umm al-Qura via `hijridate` 2.6.0 (MIT); a test checks the library still gives these dates | generated: `python -m data.calendar` |
| `sa_overrides.csv` | moon-sighting corrections: a month start that differs from Umm al-Qura, with when it was announced | official announcement (cite it in `source`) | operator; in the repo for now, from .NET later (D11) |
| `sa_school_holidays.csv` | school holiday periods per academic year | Ministry of Education calendar (cite it) | **empty: needs a cited source** (unknown until then) |
| `sa_riyadh_season.csv` | Riyadh Season dates per year | official announcement (cite it) | **empty: needs a cited source** (unknown until then) |
