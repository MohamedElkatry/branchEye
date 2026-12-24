# Handoff: shadow forecast storage (.NET), contract C-021 (proposed)

**Status: HANDOFF_PREPARED · BACKEND_NOT_IMPLEMENTED** (23 Dec 2026; copied to this branch on 24 Dec with the C-021
entry in `docs/dotnet/CONTRACTS_CHANGELOG.md`). Decided by Mohamed on 23 Dec 2026: .NET owns durable shadow forecast
storage, in a separate contract and table, isolated from customer-facing production forecasts. The AI computes the
shadow forecasts (`engines/forecast_shadow/` on branch `feat/chronos3-shadow`, off by default) and keeps them in the
run only until this exists. Nothing here claims the .NET side is built.

## 1. Problem and scope
Chronos-3 for all branches is evaluated in shadow before any client sees it (`docs/plans/CHRONOS3_SHADOW_PLAN.md`):
every nightly run computes the candidate's forecast beside the production one, and both are scored against the same
actuals later. An honest evaluation needs each shadow forecast kept exactly as issued, with what produced it, and
never mixed with production forecasts.

## 2. Ownership
AI: computes the shadow forecasts under the runtime budget (10 minutes per tenant, 15-minute hard timeout), records
per branch whether it was scored, timed out, failed or not eligible, and sends one result per tenant run; later reads
them back with the finalized actuals to score them. .NET: the endpoint, durable storage, tenant isolation, retention,
the link to finalized actuals, and keeping shadow results out of every customer-facing path.

## 3. Contract the AI sends (`forecast_shadow.v1`, one per tenant run)
| Field | Meaning |
|---|---|
| `tenant_id`, `run_id`, `snapshot_id` | the same ids as the run's production `ForecastResult` |
| `issued_at` | when the shadow forecast was issued (UTC) |
| `engine_version`, `config_hash` | the engine and configuration that produced it |
| `candidate` | `model` (`chronos3`), `model_version` (library version and pinned weights revision), `strategy` (`chronos3_all_eligible`), `cross_learning` |
| `incumbent` | `strategy` (`rule7`, the current production selection) and the production result it shadows (`run_id`) |
| `runtime` | `budget_s`, `hard_timeout_s`, `wall_s`, `outcome` (`completed`, `budget_exceeded`, `timeout`, `failed`), `reason` |
| `coverage` | counts of branches `eligible`, `scored`, `timed_out`, `failed`, `not_eligible` |
| `branches[]` | `branch_id`, `status` (`scored`, `timeout`, `failed`, `not_eligible`), `reason`, `training_cutoff`, and when scored `points[]`: `date`, `point`, `quantiles` (level -> value) |

Open-set values follow the contracts' rule (`_open`, `x-known-values`): a consumer accepts an unknown value.

## 4. Storage and isolation (.NET)
1. A separate table (or tables: runs and points), never the production forecast table; tenant isolation like every
   result (row-level security by tenant).
2. Never returned by a production forecast endpoint (`GET /ai/results/forecasts`), the dashboard, an export, a
   client notification or the assistant's tools. Read only through an internal endpoint with the AI service token:
   `GET /ai/results/forecast-shadow?branch_id=&issued_from=&issued_to=` (the payloads as stored).
3. Idempotent on (`tenant_id`, `run_id`): a resend replaces nothing silently; a second payload for the same run is
   refused or versioned, never merged.
4. Linked later to finalized actuals: by (`tenant_id`, `branch_id`, business date), once the day is final (after
   the reconciliation window, C-019), so the evaluation scores shadow and production forecasts on the same actuals.
5. Retention: at least 13 months (a full Ramadan-to-Ramadan cycle), like published forecasts.

## 5. Status semantics
`scored`: a forecast for every horizon day. `timeout`: the budget or the hard timeout ended the candidate before this
branch; `failed`: the candidate failed (reason kept); `not_eligible`: under 56 usable days or excluded by the
production data checks. A timeout or failure is a result, not an error: it is stored, and the nightly coverage
(scored share) is part of the evaluation, because timeouts that hit only large tenants would bias it.

## 6. Acceptance tests
1. A stored shadow result never appears in any customer-facing endpoint, export, notification or assistant tool.
2. Another tenant's service call cannot read or write a tenant's shadow results.
3. Resending the same (`tenant_id`, `run_id`) does not create a second copy.
4. A shadow failure or timeout never changes, delays or blocks the production forecast's publication.
5. Shadow points join finalized actuals by tenant, branch and business date.

## 7. Rollout
The AI publishes `forecast_shadow` only once this endpoint exists and C-021 is agreed; until then the results live in
the run (`EngineOutput.data["chronos3_shadow"]`) and the run's warnings carry the coverage line. Wanted before 1 Mar
2027, so the launch days (the last days of Ramadan 1448 and Eid al-Fitr) are kept as issued.
