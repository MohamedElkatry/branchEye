# Figma screens to AI results: what is built, what is missing, who owns it

Branch `feat/engines-launch` (from `fix/pre-launch-hardening` 9ddaa44). The Figma numbers are client-demo placeholders:
nothing here copies one. The field names are read from the frontend build of the Figma screens
(`frontend/src/components/*View.jsx`, read only). "AI" = built in this branch; ".NET" = the backend owns it (data,
storage, users, workflow, UI); "Mohamed" = a product decision.

## 1. Alert Details (`AlertsView.jsx`, drawer) -> `AlertsResult` (C-040, `POST /ai/results/alerts`)

| Screen field | Result field | Status | Owner of what is missing |
|---|---|---|---|
| `#ALT-101` (id) | `alert_id` (deterministic, upsert key) | built | .NET: the short display number, if wanted |
| Title | `title_key` (`alert.title.<type>`, ar/en in `connect/i18n.py`) | built | |
| Branch · Type | `branch_id` + `category` | built | .NET: branch name (C-014) |
| Severity pill (Critical / Warning) | `severity` high / medium, label keys `alert.severity.<code>` | built | |
| Bell | `notify` | built | .NET: serve the bell |
| "What changed" text | `reason_key` + `params` | built | |
| Estimated Variance Impact (SAR) + "Estimate only" | `impact_estimate`, `AlertsResult.currency`, `impact_label: estimate`, `impact_basis` | built, null where it cannot be counted (forecast drift) | |
| Detected Value | `value` + `unit` (+ `observed`) | built | |
| Approved Threshold | `threshold`, `comparison`, `provenance.threshold_source` | built | .NET: `GET /ai/data/alert-thresholds` and the settings screen that writes it |
| Evaluation Period | `period` (days) | built, days only | hourly periods (the POS Sync example "10:15 AM - 01:15 PM") need an hourly alert type: not built |
| Data Captured At | `run.created_at` (when the run read the data); `input_snapshot_id` | built | |
| Data Source | `provenance.data_sources` (the branch's source names) | built | |
| Last Updated | none | missing | .NET (storage time of the alert row) |
| "3 hours ago" | none | missing | .NET (from its own first-seen time) |
| Status (New / Assigned / In Progress / Needs Review / Closed), Assignee, SLA, Instructions, Resolve / Dismiss / Close / Reopen, resolution cause and summary, closure note | none | missing by design | .NET (workflow, users, audit) |
| Audit & Change Log | none | missing by design | .NET |
| AI Root-Cause Analysis + "Hypothesis to Verify" + "Possible contributing factors" | `RootCausesResult` (C-042), by `alert_id` | see engine 3 | |
| Recommended Action Plan (checklist) | `ActionPlansResult` (C-043), by `alert_id` | see engine 4 | .NET: the checked state of each step |
| Types "POS Sync" and "Reconciliation" | none in C-040 | POS vs ERP: engine 10 (C-048). POS sync gap: not built | .NET: sync logs (it owns POS sync) |
| Types "Inventory & Waste: stock below minimum" | none | missing | inventory engine (planned), .NET stock levels |

## 2. Forecast (`ForecastView.jsx`) -> `ForecastScreenResult` (C-041, `POST /ai/results/forecast-screen`)

| Screen field | Result field | Status | Owner of what is missing |
|---|---|---|---|
| Branch filter (All branches / one) | `scopes[]` (`network` and one per branch) | built | .NET: branch names, scoping |
| "Data up to 31 Oct 2026" | `as_of`; per scope `data_until` | built | |
| Tomorrow's Sales + "vs weekly avg" | `first_day`, `first_day_net_sales`, `vs_last_7_day_avg_pct` | built | |
| Tomorrow's Orders "Expected · all channels" | `first_day_orders` | built when the forecast publishes `orders` (BE_FORECAST_TARGETS), else `orders_status: hidden` | Mohamed: switch the orders target on |
| Next 7 Days + "vs prior 7d" | `next_7_net_sales`, `vs_prior_7_pct` | built | |
| Forecast Error (MAPE) "Last 28 days · high accuracy" | `accuracy` (WAPE, status, scored days) | built from live accuracy; `off` until BE_FORECAST_ACCURACY is on and .NET serves C-005/C-006 | Mohamed: the label (WAPE, not MAPE) and "high accuracy" wording; .NET: C-006 |
| Actual vs Forecast chart | forecast line: `days[].net_sales`; actual line: none | forecast built | .NET: the actual line from official sales |
| Planning Notes (title + text) | `notes[]` (`title_key`, `text_key`, `params`) | built: trend, busiest / quietest day, declared closures, suspected closures, payday | .NET: declared events and closures as data |
| Planning Notes "Prep & Kitchen: +22% Wagyu patty", "Peak Staffing: +2 line cooks 8:30-11:30 PM" | none | not built: needs product-level forecast and hourly staffing | Peak Hours engine (8) for staffing; product forecast: not built |
| Next 14 Days table: Day, Sales, Orders | `days[]` | built | |
| Occasion ("Payday Week", "Weekend Peak", "Mid-week Peak") | `days[].tags` | built: payday, weekend, peak, quiet, closures. No Ramadan / Eid (launch scope) | |

## 3-12

Sections for the other screens are added with each engine (see `docs/review/ENGINES_REPORT.md`).
