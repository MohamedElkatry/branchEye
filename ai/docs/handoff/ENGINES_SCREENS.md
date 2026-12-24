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
| Types "POS Sync" and "Reconciliation" | none in C-040 | POS vs ERP: engine 10 (C-049). POS sync gap: not built | .NET: sync logs (it owns POS sync) |
| Types "Inventory & Waste: stock below minimum" | none | missing | inventory engine (planned), .NET stock levels |

## 2-12

Sections for the other screens are added with each engine (see `docs/review/ENGINES_REPORT.md`).
