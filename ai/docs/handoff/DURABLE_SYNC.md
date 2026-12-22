# Handoff: durable incremental POS synchronisation (.NET), Task 4

**Status: HANDOFF_PREPARED · BACKEND_NOT_IMPLEMENTED** (22 Dec 2026). The AI never syncs a POS; it reads the canonical
snapshot .NET serves. This document says what the AI needs that sync to guarantee, and how the AI checks it.

## 1. Problem and scope
A sync that advances its checkpoint before the data is durably stored loses transactions on a crash; one that
retries without idempotency duplicates them. Either silently changes the sales the forecast learns from. Scope: every
POS provider and the CSV/Excel import (Task 8), per tenant and branch.

## 2. Ownership
.NET: provider calls, raw storage (Task 6), normalisation, canonical storage, checkpoints, official metrics.
AI: validates the snapshot contract it receives (`data_until`, `observed_until`, quality gate) and never fills gaps.

## 3. Required sequence (per tenant, source and branch)
1. Read the saved checkpoint (provider cursor or last `updated_at`).
2. Fetch the next provider batch.
3. Persist the original records durably (raw store, Task 6), with run id and checksum.
4. Normalise into the canonical contract (`docs/dotnet/DATA_CONTRACTS.md`, `sales-lines`).
5. Validate canonical records (types, required fields, sign conventions, business date).
6. Persist canonical records durably, upserting by (`source_id`, source record id).
7. Commit the batch transaction.
8. Advance the checkpoint **only after step 7 succeeded**, in the same transaction or after it.

## 4. Required behaviour
| Case | Rule |
|---|---|
| Interruption at any step | resume from the last committed checkpoint; no record lost |
| Retry of the same batch | idempotent: upsert by source record id, never a duplicate canonical line |
| Late transaction (business date in the past) | stored with its real business date; `data_until` does not move backwards, but the affected business dates are marked `revised` with a revision number |
| Update of a transaction | new version of the canonical line; previous version kept for audit |
| Deletion / void at the provider | tombstone (`status: deleted`, `deleted_at`), never a hard delete |
| Provider pagination, expired cursor | restart from the last committed `updated_at` with an overlap window; idempotency removes duplicates |
| Partial sync of a branch | `data_until` for that source stays at the last fully synced business date |
| Sync state | observable per tenant/source/branch: `running`, `failed` (with error), `partial`, `completed`, last success time |

`data_until` (already in the contract, `DataSource.data_until`) means: every transaction of this source with a business
date on or before it is stored. The AI treats a day as complete only on or before it (and, since F10, only when every
sales source of the branch has reached it).

## 5. Interruption tests (.NET)
Kill the sync: before raw persistence; during raw persistence; after raw, before canonical; after canonical, before
commit; after commit, before the checkpoint; after the checkpoint. After each restart: no missing and no duplicate
canonical line (compare with a provider export), `data_until` never ahead of the stored data.

## 6. AI-side checks (exist or added in this branch)
- Days after `data_until` are `partial` or `missing`, never zero (`engines/forecast/data_checks.py`).
- A branch with two sources: complete only up to the earlier `data_until` (F10, `tests/test_forecast_day_states.py`).
- `data_until` must never move backwards for a source: **.NET checks this** (it owns the sync state and the run
  history; the AI sees one snapshot at a time). The AI records every source's `data_until` in each forecast's
  `provenance.sources`, so the check can be audited from the stored results (Task 9, `FORECAST_PERSISTENCE.md`).

## 7. Security and isolation
Checkpoints, raw records and canonical rows are keyed by tenant; a sync worker for tenant A never reads B's
credentials or rows. Provider credentials stay in .NET's secret store.

## 8. Rollout
No AI change is needed to adopt it; the AI benefits as soon as `data_until` is trustworthy.
