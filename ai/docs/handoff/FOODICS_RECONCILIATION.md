# Handoff: Foodics financial reconciliation (.NET), Task 5

**Status: HANDOFF_PREPARED · BACKEND_NOT_IMPLEMENTED** (22 Dec 2026).

## 1. Problem and scope
BranchEye's stored financial facts must equal what the tenant sees in Foodics' own reports, per branch and business
date. A silent difference (a refund counted twice, VAT included once and excluded once) moves every forecast and
insight. Scope: gross sales, net sales, discounts, VAT, service charges, voids, refunds, business dates, branch totals,
late and corrected transactions.

## 2. Ownership
.NET calculates and owns every official figure and runs the reconciliation. The AI **never** recomputes or overwrites
an official metric; it reads the reconciliation status and refuses to forecast from a snapshot the policy marks
unreliable.

## 3. Metric definitions to fix in writing (one row each, agreed with the tenant's finance view)
For every metric .NET documents: definition, sign convention, inclusion and exclusion rules, currency, rounding
(per line or per total, half-up or banker's), timezone, business-day cutoff, report scope (branch, business date,
order channel). Starting proposal, to be confirmed against Foodics' report definitions:

| Metric | Proposal |
|---|---|
| gross_sales | sum of item prices before discounts, excluding VAT, including modifiers; voided lines excluded |
| discounts | positive amount; order- and item-level |
| net_sales | gross_sales − discounts, excluding VAT and service charge (the AI's forecast target) |
| vat | VAT collected, positive |
| service_charge | separate line, excluding VAT |
| voids | lines cancelled before payment: counted and reported, never in sales |
| refunds | after payment: negative lines on the refund's own business date (not the original sale's), linked to the original order id |
| business_date | from Foodics' business date, never from the UTC timestamp |

## 4. Reconciliation
- Daily, per branch and business date, compare BranchEye totals with Foodics' report API (or an exported report)
  for every metric above.
- Tolerance: exact after the agreed rounding (proposal: 0.01 SAR per branch-day); anything else is a discrepancy.
- Each discrepancy is stored with branch, business date, metric, both values, the difference and a cause category
  (`late_transaction`, `refund_date`, `rounding`, `unmapped_branch`, `unknown`).
- A branch-day with an unexplained discrepancy is marked `reconciliation_status: unreliable` until resolved.

## 5. What the AI needs in the snapshot (additive, contract request C-019)
Per branch and business date (or per source and range): `reconciliation_status` ∈ `reconciled`, `pending`,
`unreliable`, `not_applicable`, plus `reconciled_at`. AI behaviour (to build when the field exists, flag off until
then): `unreliable` days are not trained on or scored (like `partial`); a branch whose recent days are mostly
`unreliable` is excluded with the reason. The AI never reconciles itself.

## 6. Idempotency and corrections
A corrected transaction produces a new canonical version; reconciliation runs again for every affected business
date, and the affected forecasts' actuals are revised with a revision number (Task 9 persistence).

## 7. Observability and security
Discrepancy counts per tenant and day in .NET monitoring; per-tenant isolation; no customer personal data in reports.

## 8. Acceptance tests
1. A refund on 5 Feb of an order from 1 Feb: 1 Feb unchanged, 5 Feb net sales lower by the refund; matches Foodics.
2. A void before payment: not in gross or net sales, counted in voids.
3. A late transaction for 1 Feb arriving on 3 Feb: 1 Feb is re-reconciled and its revision number increases.
4. VAT-inclusive menu prices: net_sales excludes VAT exactly as Foodics' net sales report.
5. An unexplained 50 SAR gap on one branch-day: marked `unreliable`; the AI's snapshot carries it; the forecast does
   not train on that day.

## 9. Rollout
Definitions first (paper), then the daily job, then the snapshot field; the AI consumer follows behind a flag.
