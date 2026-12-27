# Calendar tables (versioned; changelog in docs/CALENDAR.md)

| File | What | Source | Maintained by |
|---|---|---|---|
| `sa_month_starts.csv` | 1 Ramadan, 1 Shawwal, 1 Dhu al-Hijjah, Hijri 1444-1450 (2023-2029) | Umm al-Qura via `hijridate` 2.6.0 (MIT); a test checks the library still gives these dates | generated: `python -m data.calendar` |
| `sa_overrides.csv` | **observed** Saudi month starts (Ramadan, Shawwal, Dhu al-Hijjah) as announced by the Supreme Court, with when they were announced, whether or not they differ from Umm al-Qura. A month with a row is `confirmed` (observed); a month without one is `expected` (calculated, Umm al-Qura) | official announcement (Supreme Court / Royal Court via SPA: cite the link in `source`) | operator; in the repo, plus a mounted config file between releases (`BE_CALENDAR_OVERRIDES`, `docs/runbooks/MOON_SIGHTING.md`); from .NET later (D11). 1447 entered on 23 Dec 2026 (all three equal Umm al-Qura) |
| `sa_school_holidays.csv` | school holiday periods per academic year | Ministry of Education calendar (cite it) | **empty: needs a cited source** (unknown until then) |
| `sa_riyadh_season.csv` | Riyadh Season dates per year | official announcement (cite it) | **empty: needs a cited source** (unknown until then) |
