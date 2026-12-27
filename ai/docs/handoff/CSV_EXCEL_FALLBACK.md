# Handoff: CSV/Excel sales import as a fallback (.NET + AI contract), Task 8

**Status: HANDOFF_PREPARED · BACKEND_NOT_IMPLEMENTED** (22 Dec 2026). Goal: launch must not depend on Foodics API
permissions. A tenant can upload its sales history as a file, and the AI receives exactly the same canonical contract
as from an API sync. The AI builds no upload or import platform.

## 1. Ownership
.NET: upload, tenant authorisation, file storage (raw, Task 6), parsing, mapping, validation, preview, confirmation,
canonical persistence, audit, official metrics. AI: validates the canonical snapshot (quality gate, day classes) and
proves with fixtures that a CSV-sourced snapshot forecasts like an API-sourced one (Task 3 parity tests).

## 2. Import pipeline (.NET)
1. Upload (xlsx, xls, csv; UTF-8 and Windows-1256 for Arabic) → raw file stored with checksum (Task 6).
2. Detect worksheet and header row; show the detected columns.
3. Column mapping to canonical fields (`business_date`, `time`, `branch`, `order_id`, `product`, `qty`, `unit_price`,
   `discount`, `net_amount`, `vat`, `service_charge`, `status`), saved per tenant as a mapping template with a version.
4. Ambiguous mappings (two date-like columns, a branch name matching two branches, amounts with or without VAT) need
   explicit user confirmation; never guessed.
5. Validation with row-level errors (row number, column, value, reason); the import cannot be confirmed while blocking
   errors remain.
6. Normalisation: dates and times in the branch's timezone, business date by the branch's cutoff (Task 16 fields),
   currency (one reporting currency per tenant; other currencies rejected unless a rate rule is agreed).
7. Branch and product mapping to existing ids; new names held for confirmation.
8. Duplicate detection: same file checksum → refused; overlapping rows with an earlier import → shown, user chooses
   replace or skip; idempotent re-import.
9. Missing and partial data: days without rows inside the file's range are listed; the import sets `data_until` for
   the file source to the last business date the user confirms is complete, never automatically to the file's last row.
10. Preview (totals per branch and month, first rows, errors), then confirmation; the import becomes a versioned
    `DataSource` (`kind: file`, `vendor: csv`) with `data_until`.

## 3. Contract the AI receives
Identical to the API path: `sales-lines` and catalogue datasets in `DATA_CONTRACTS.md`, the file listed in
`Capabilities.sources` with `kind: "file"`, its `branch_ids` and `data_until`. No CSV-specific fields reach the
forecast. A branch with both an API source and a file source is complete only up to the earlier `data_until`
while both are live, that is within 14 days of each other (F10).

A history import's `data_until` is its last confirmed day; once a live POS source covers the branch, the AI treats a
file source more than 14 days behind the live one as ended (it owes no later day), so importing history never holds
back the live data's completeness. Only a `kind: "file"` source ends that way: a live source (any other kind) that
lags, for example a delivery aggregator during an outage, still holds completeness back, so the days it owes are
never trained on as complete; 14 or more days behind the tenant's other branches, the branch is excluded with that
reason until the source catches up (code review, 23 Dec 2026). .NET should still mark an ended source explicitly when
it can (proposal: a `coverage_until` or `active: false` on `DataSource`).

## 4. Status semantics
Import states: `uploaded`, `mapping`, `validating`, `blocked` (errors), `preview`, `confirmed`, `rejected`, `replaced`.
Only `confirmed` imports are in snapshots.

## 5. Security and isolation
Uploads scoped to the tenant; virus scan; size limits; no formulas executed (xlsx read as values only); raw files never
served to other tenants.

## 6. Acceptance tests
1. The same 3 months of sales as a Foodics sync and as a CSV import produce identical canonical lines (after mapping)
   and identical AI forecasts (AI parity test on fixtures: `tests/test_pos_parity.py`).
2. A file with a row at 01:30 for a branch with cutoff 04:00 lands on the previous business date.
3. Re-uploading the same file is refused; an overlapping file asks replace or skip.
4. A column of amounts including VAT without confirmation blocks the import.
5. A gap of 5 days inside the file is listed; `data_until` is the date the user confirmed.
6. Arabic branch and product names in Windows-1256 are read correctly.

## 7. Rollout
Can ship before any API integration. The AI side needs no change: it already reads `kind: file` sources.
