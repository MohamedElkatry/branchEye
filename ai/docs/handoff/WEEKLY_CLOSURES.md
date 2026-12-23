# Handoff: weekly operating schedule and closures (.NET), Task 11

**Status: HANDOFF_PREPARED · BACKEND_NOT_IMPLEMENTED** (22 Dec 2026). Contract request **C-017**. Replaces the proposal in
`docs/dotnet/DOTNET_INTEGRATION.md` §3.6 with exact fields. The AI consumer is behind `BE_FORECAST_WEEKLY_CLOSURES=0`.

## 1. Problem and scope
A branch that closes every Sunday but whose closing day nobody declared gets a full Sunday forecast: on 32 public
shops that close on Sundays, Chronos-3 forecast a normal day, which raised the weekly total by about 17% (review of
22 Dec 2026, public data, to be reproduced on controlled data in Task 11). Today the AI only flags such a weekday
(`day_status: suspected_closure`, C-015) because an empty POS day can also be a sync gap. Only .NET can say "closed".

## 2. Ownership
.NET owns the schedule (entered by the tenant, versioned, audited). The AI never infers a closure from missing sales.

## 3. Contract (in `GET /ai/data/branches`, field `schedule`, and `GET /ai/data/closures`)

`schedule` (one per branch, current and past versions):

| Field | Type | Notes |
|---|---|---|
| `schedule_version` | string | changes on every edit |
| `effective_from` | date | business date the version starts |
| `effective_to` | date or null | null = open-ended |
| `published_at` | datetime (UTC offset) | when it was entered: the AI uses it only from then |
| `timezone` | IANA | same as the branch's |
| `business_day_cutoff` | `HH:MM` | same as the branch's |
| `week` | 7 entries, `weekday` 0 = Monday | each `{weekday, open: bool, opens: "HH:MM"|null, closes: "HH:MM"|null}`; `closes` earlier than `opens` = past midnight |

`closures` (one-off exceptions; new dataset, capability `closures`):

| Field | Type | Notes |
|---|---|---|
| `closure_id`, `version` | string, int | stable id; an edit raises the version |
| `branch_id` | string | |
| `date` | date | business date |
| `kind` | `closed` or `open` | `open` = a temporary opening on a normally closed day |
| `reason` | string or null | e.g. `refurbishment`, `holiday`, `power_cut` |
| `declared_on` | datetime (UTC offset) | when it became known; null only for after-the-fact records (then known from `date`) |
| `status` | `active` or `cancelled` | a cancelled exception keeps its row |

## 4. Semantics
- `open: false` on a weekday = **scheduled closed**: the AI forecasts 0 with `day_status: declared_closed`, leaves the
  day out of training and scoring and out of weekly demand.
- No schedule at all = **unknown**: the AI keeps today's behaviour (suspected closures are flagged, never assumed).
- A schedule says nothing about whether the branch actually traded: a scheduled open day without sales is still
  `missing` until the source's `data_until` confirms it (then a genuine zero).
- Point in time: a backtest at origin T uses the schedule version whose `published_at` is on or before T, and the
  exceptions whose `declared_on` is on or before T.

## 5. Idempotency, versioning, errors
Every edit is a new version; nothing is overwritten or deleted. Overlapping versions for one branch are rejected in
.NET. A schedule with all 7 days closed is rejected (use closures). Invalid rows reaching the AI are ignored with a
warning and listed in the run's warnings.

## 6. Security and isolation
Per tenant token; no personal data.

## 7. Acceptance tests
1. Closed every Sunday from 1 Jan: Sunday forecasts are 0 with `declared_closed`; the weekly total does not include
   a Sunday forecast.
2. Schedule changes on 1 Mar from "closed Sunday" to "open every day": a backtest at 15 Feb uses the old version, one
   at 5 Mar the new one.
3. A temporary opening on a normally closed Sunday (`kind: open`): that Sunday is forecast normally.
4. A closure declared on 10 Jan for 20 Jan: a backtest at 5 Jan forecasts 20 Jan normally; the live run at 11 Jan
   forecasts 0.
5. A branch with missing POS data on a scheduled open day: never `declared_closed`.
6. With `BE_FORECAST_WEEKLY_CLOSURES=0` the AI output is numerically unchanged.

## 8. Rollout
Additive. The AI switch stays off until the .NET endpoint exists and the acceptance tests pass end to end.
