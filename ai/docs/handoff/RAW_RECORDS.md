# Handoff: preserve raw POS source records (.NET), Task 6

**Status: HANDOFF_PREPARED · BACKEND_NOT_IMPLEMENTED** (22 Dec 2026).

## 1. Problem and scope
When a forecast or a reconciliation looks wrong, someone must be able to see exactly what the provider sent, before
any normalisation. Scope: every provider payload and every imported file (CSV/Excel, Task 8).

## 2. Ownership
.NET stores, secures and serves raw records to authorised staff. The AI never reads raw records; it reads canonical
snapshots only.

## 3. Fields stored with every raw record or file
| Field | Notes |
|---|---|
| `raw_id` | stable id |
| `tenant_id`, `branch_id` | branch null when the payload spans branches (then the list of branch ids) |
| `provider` | `foodics`, `square`, `csv`, ... |
| `source_record_id` / `file_id` | the provider's id, or the uploaded file's id |
| `extracted_at` | when BranchEye fetched or received it (UTC) |
| `source_event_at` | the provider's own timestamp, when present |
| `checksum` | sha256 of the exact bytes stored |
| `mapping_version` | version of the mapping used to normalise it |
| `schema_version` | provider API or file layout version |
| `sync_run_id` / `import_run_id` | links to the run (Task 4 / Task 8) |
| `supersedes_raw_id` | the earlier raw record this update or deletion replaces |
| `canonical_ids` | canonical lines produced from it (lineage) |

## 4. Retention, access, encryption
- Encrypted at rest with per-environment keys; in transit TLS.
- Access only for authorised roles, every read audited (who, when, which `raw_id`).
- Retention period agreed with the tenant and PDPL review (proposal: as long as the canonical data it produced,
  then deletion with a deletion record). Deletion requests remove raw and canonical data together.

## 5. Tenant isolation
Storage partitioned or keyed by tenant; queries always filtered by the caller's tenant; no cross-tenant listing.

## 6. Acceptance tests
1. Every canonical sales line can be traced to one raw record (`canonical_ids`), and its checksum verifies.
2. A provider update creates a new raw record with `supersedes_raw_id`; both remain readable.
3. A user of tenant A cannot list or read tenant B's raw records (API and storage level).
4. A re-import of the same file (same checksum) is detected and produces no duplicate canonical lines.

## 7. Rollout
Independent of the AI; enables Task 5 investigations and Task 7 level L6.
