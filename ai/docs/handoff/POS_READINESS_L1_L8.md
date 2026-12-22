# Handoff: POS readiness levels L1–L8 (.NET certification checklist), Task 7

**Status: HANDOFF_PREPARED · BACKEND_NOT_IMPLEMENTED** (22 Dec 2026). No provider is certified at any level yet.
A provider is advertised as "supported" only at the highest level it passed in full; never "fully supported" below L8.

Each level records: provider, provider API/file version, BranchEye contract version (`DATA_CONTRACTS.md`), test tenant,
date, who certified, evidence links, known limitations. A level passes only when every test below passes.

| Level | Capability | Required fields / checks | Positive tests | Negative tests | Evidence |
|---|---|---|---|---|---|
| **L1** Authentication and connectivity | OAuth/API key flow, token refresh, rate limits | credentials in the secret store; per-tenant scope | connect, refresh after expiry, back off on 429 | wrong key → clear error, no partial sync; revoked token → sync `failed` | connection log, refresh trace |
| **L2** Historical extraction | full history for every branch, paginated | count per branch-day equals the provider's report | 24 months extracted; resume after a kill (Task 4) | expired cursor → restart with overlap, no duplicates | counts vs provider export |
| **L3** Canonical normalisation | provider → `sales-lines` and catalogue contracts | every required field; business date from the provider; amounts in reporting currency | sample orders map field by field | unknown status / missing field → row-level error, never a silent default | mapping table, golden files |
| **L4** Financial reconciliation | Task 5 definitions | daily totals per metric | 30 consecutive branch-days reconciled exactly | a planted 50 SAR gap is detected and marked `unreliable` | reconciliation report |
| **L5** Branch and product mapping | provider branch/product ids → BranchEye ids | every sales line maps; new items detected | rename and move keep history | unmapped branch → held, not dropped or merged | mapping audit |
| **L6** Late transactions, refunds, updates, deletions | Task 4 rules, Task 6 lineage | revisions and tombstones | late sale re-reconciles its day; refund on its own date | double delivery of one update → one version | revision log |
| **L7** Forecasting readiness | snapshot the AI accepts | `data_until` per source, timezone, cutoff, opening hours, (later) schedule and closures | AI quality gate passes; AI POS parity tests (Task 3) pass on fixtures from this provider | missing `data_until` → AI reports completeness unknown, never zero | AI run report, parity test output |
| **L8** Production reliability and monitoring | alerting, SLOs, runbooks | sync lag, failure rate, reconciliation gaps per tenant | 30 days in production without unexplained gaps; alerts fire in a drill | provider outage → stale data flagged within the SLO | dashboards, drill record |

## AI-side evidence available today
- L7 checks that exist in the AI repo: quality gate (`data/quality.py`), day classes and completeness
  (`engines/forecast/data_checks.py`), two-source completeness (F10), POS parity tests on canonical fixtures (Task 3,
  `tests/test_pos_parity.py`, contract fixtures only: **not end-to-end verified** against a live provider).
- Nothing here proves L1–L6 or L8; those need .NET evidence.

## Acceptance
Each certified level has a dated record with the evidence above, stored in .NET's docs and linked from
`DOTNET_INTEGRATION.md`. The product only advertises levels with a record.
