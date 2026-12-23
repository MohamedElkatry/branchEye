# Handoff: forecast persistence, revision lineage and accuracy matching (.NET), Task 9

**Status: HANDOFF_PREPARED · BACKEND_NOT_IMPLEMENTED** (22 Dec 2026). The AI emits complete provenance with every
`ForecastResult` (engine 0.15.0, contract C-020 adds `provenance.calendar_version`). Storing, versioning and matching
are .NET's; nothing here claims they exist.

## 1. Problem and scope
A forecast is only auditable, and its accuracy only honest, if every issued forecast is kept exactly as issued and
actuals are matched to the forecast that was issued for that date and horizon, never to a later replacement.

## 2. Ownership
AI: produces each result with truthful provenance; scores live accuracy (C-005) from the results .NET serves back
(C-006), using the forecast **originally issued** for each branch and cutoff. .NET: durable storage, history, lineage,
finalised actuals and their revisions.

## 3. Where each provenance item is (no duplicate fields)
| Item | Field in `ForecastResult` | Semantics |
|---|---|---|
| run_id | `run.run_id` | the AI run; also on `ForecastAccuracyResult` |
| tenant_id | `run.tenant_id` = `provenance.tenant_id` | |
| branch_id | `branches[].branch_id`, `points[].branch_id` | |
| snapshot_id | `run.input_snapshot_id` = `provenance.input_snapshot_id` | content fingerprint of the input snapshot |
| forecast_issued_at | `run.created_at` | UTC, ISO 8601 with offset; when the result was produced |
| data_watermark | `provenance.sources[].data_until` (per source), `branches[].data_until` (per branch: the earliest of its sales sources, F10), `branches[].training_cutoff` (last day learnt from), `provenance.data_window` (snapshot range) | business dates (local, no time zone) |
| business_date | `points[].date` | the branch's local business date |
| forecast_horizon | `points[].horizon_days` (1 = the day after `training_cutoff`), `horizon_days` | `date = training_cutoff + horizon_days` |
| model_name | `branches[].model` | |
| model_version | `branches[].model_version` | `<model>@<engine_version>`; foundation weights are pinned by revision in the config |
| engine_version | `run.engine_version` | |
| config_hash | `provenance.config_hash` | every rule and threshold, the calendar tables' version and the foundation settings |
| libraries | `provenance.libraries` | numeric and foundation library versions (F13) |
| selection_reason | `branches[].selection.reason` (`decision`, `served`) | |
| quality_status | `branches[].checks.quality_status`; per day `points[].day_status` (C-015) | |
| calendar_version | `provenance.calendar_version` (C-020) | hash of every calendar table + hijridate release |
| contract_schema_version | `contract_version` | `forecast.v1` |
| output hash | `output_hash` | sha256 of branches + points: same snapshot + config + libraries = same hash |

## 4. What .NET stores and how
- Store every `ForecastResult` payload **as received**, immutable, keyed by (`tenant_id`, `run.run_id`, `target`).
  Never update an issued forecast in place.
- When a later run forecasts the same tenant, target and branch from the same or a later `training_cutoff`, record
  lineage on the .NET side: `supersedes_run_id` on the new record (the run it replaces for display), and
  `superseded_by_run_id` on the old one. The old record stays readable.
- `GET /ai/results/forecasts` (C-006) returns stored payloads unchanged, each with its `run.created_at`.

## 5. Accuracy matching
- Live accuracy pairs each finalised actual (branch, business date) with the point from the forecast **originally
  issued** for that branch and `training_cutoff`: the result with the earliest `run.created_at`. A re-issued forecast
  for the same cutoff (a retry, a calendar re-run) never replaces it for scoring. The AI implements this on its side
  (`engines/forecast/accuracy.py`, ordered by `run.created_at`, not by the order the store returns).
- Only finalised actuals count: a business date on or before the source's `data_until`, and (once C-019 exists) not
  `unreliable`.
- A late correction to an actual creates a new **actual revision** (business date, branch, value, `revision`,
  `revised_at`). Accuracy reports say which revision they used; a re-score after a correction is a new accuracy result,
  the earlier one is kept.

## 6. Security and isolation
Results and actuals are keyed by tenant; C-006 reads are filtered by the token's tenant (already the AI-side test).

## 7. Acceptance tests
1. Publish run A (cutoff 1 Feb), then run B for the same branch and cutoff with different numbers: both are stored;
   B has `supersedes_run_id = A`; accuracy for 2–15 Feb is scored against A.
2. A stored payload read back via C-006 is byte-for-byte the published one (same `output_hash`).
3. An actual for 3 Feb corrected on 10 Feb: revision 2 stored; the accuracy result computed before keeps revision 1.
4. A forecast for a date after the source's `data_until` is not scored.
5. Tenant A's token never reads tenant B's results.

## 8. Rollout
No AI change is needed; the AI's scoring already takes the original issue. C-020 (`calendar_version`) is additive.
