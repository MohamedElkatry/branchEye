# Handoff: branch calendar fields for the Calendar Context Service (.NET)

**Status: HANDOFF_PREPARED · BACKEND_NOT_IMPLEMENTED** (22 Dec 2026). Contract request **C-016** (extends C-008).
Nothing here is built in .NET; the AI side
reads these fields when they arrive and reports them as missing until then.
AI-side interface: `docs/contracts/CALENDAR_CONTEXT.md` (`calendar_context.v1`).

## 1. Problem and scope
The AI needs, per branch, where and when it trades: country, jurisdiction, timezone, business-day cutoff, operating
schedule and tenant-specific events. Today the branch contract (`contracts/data.py`, `Branch`) carries `country`,
`city`, `opens`, `closes` and `timezone`, but `timezone` **defaults to `"UTC"`**, so a branch whose timezone was never
entered cannot be told from a real UTC branch. There is no jurisdiction, cutoff, schedule version, weekly closed day
or custom event. Without them the AI cannot give
a correct business date, cannot tell a weekly closing day from missing POS data, and cannot label local events.

## 2. Ownership
.NET owns these facts (entered by the tenant or the onboarding team, stored, audited). The AI only reads them from the
snapshot and never infers them from sales. Official public holidays and Hijri dates stay on the AI side (calendar
tables with cited sources); tenant events come from .NET.

## 3. Contract fields (added to `GET /ai/data/branches`, additive)

| Field | Type | Required | Validation |
|---|---|---|---|
| `country` | ISO 3166-1 alpha-2 | yes (exists) | upper case, known code |
| `jurisdiction` | ISO 3166-2 | recommended | must start with `country` (e.g. `AE-DU`, `SA-02`) |
| `city` | string | exists | free text, as shown to the user |
| `timezone` | IANA tz name or null | yes (exists; change: no default) | must exist in the tz database (`Asia/Riyadh`, `Asia/Dubai`, `Africa/Cairo`); `null` when not entered, never the default `"UTC"` |
| `business_day_cutoff` | `HH:MM` local | yes | `00:00`..`11:59`; sales before it belong to the previous business date |
| `schedule` | object (Task 11 handoff `WEEKLY_CLOSURES.md`) | recommended | weekly open days/hours with effective dates |
| `schedule_version` | string | with `schedule` | changes on every edit |

New dataset `GET /ai/data/custom-events` (capability `custom_events`), one row per event:

| Field | Type | Notes |
|---|---|---|
| `event_id` | string | stable; an edit keeps it and raises `version` |
| `version` | int | starts at 1 |
| `tenant_id` | string | from the token, never from a parameter |
| `branch_ids` | string[] or null | null = every branch of the tenant |
| `type` | string | `branch_opening`, `local_festival`, `branch_event`, `other` |
| `name` | string | as entered; `name_ar` / `name_en` optional |
| `start_date`, `end_date` | date | business dates, inclusive |
| `status` | string | `planned`, `cancelled` |
| `created_at`, `updated_at` | datetime (UTC, ISO 8601 with offset) | point in time: the AI uses an event only from `created_at` |

## 4. Status semantics and errors
- A missing optional field is `null`, never an empty string or a default (`timezone: "UTC"` is not a default).
- A cancelled event keeps its row with `status: cancelled` and a new `updated_at`; it is never deleted.
- Invalid values (unknown timezone, jurisdiction of another country) are rejected at entry in .NET; if one reaches the
  snapshot the AI treats the field as missing and reports it in `coverage.missing`.

## 5. Idempotency and versioning
Branch fields are current values plus an audit log in .NET; the snapshot carries the values valid at snapshot time.
Custom events are versioned rows (`event_id`, `version`); the AI reads every version and applies point in time by
`created_at` / `updated_at`, so a historical backtest never sees an event created later.

## 6. Security and tenant isolation
Both endpoints return only the token's tenant. No personal data. Branch addresses are not needed (city is enough).

## 7. Acceptance tests (for .NET, with expected AI behaviour)
1. Branch in Jeddah, `timezone: Asia/Riyadh`, cutoff `04:00`: a sale at 01:30 local on 2 Feb belongs to 1 Feb.
2. Branch with `timezone: null`: the AI's calendar answer has `local_now: null` and `coverage.missing` has `timezone`.
3. Dubai branch `jurisdiction: AE-DU` and Sharjah branch `AE-SH`: the weekend comes from each emirate's rule.
4. A custom event created on 10 Jan for 20 Jan: a calendar query `as_of` 5 Jan does not list it; `as_of` 11 Jan does.
5. A cancelled event is listed with `status: cancelled`, not dropped.
6. A token for tenant A never returns tenant B's branches or events.

## 8. Dependencies and rollout
Additive fields: older AI builds ignore them. The AI uses each field as soon as it is present and reports the rest as
missing. Rollout: timezone + cutoff first (business dates), then schedule (Task 11), then custom events.
