# Handoff: planned promotions (.NET), Task 10

**Status: HANDOFF_PREPARED · BACKEND_NOT_IMPLEMENTED** (22 Dec 2026). The AI consumer is behind
`BE_FORECAST_PROMOTIONS=0` and stays off until this endpoint exists, point-in-time validation passes and end-to-end
evidence is supplied. Logged as a new contract request (next free id in `docs/dotnet/CONTRACTS_CHANGELOG.md`).

## 1. Problem and scope
A promotion known in advance changes demand on known future days. The review of 22 Dec 2026
(`FORECAST_ANY_POS_PLAN.md` §1) reports, on 45 Rossmann stores (licence: competition use only, so research evidence
only), WAPE 12.31% for the tenant-wide Chronos-3 rule and 8.19% with known promotions added, replayed on saved
forecasts, not a full engine run. Its artifacts were not found in the repo, so the number is **UNVERIFIED**
**PUBLIC_BENCHMARK** retail evidence and says nothing yet about restaurants. The gain exists only if the promotion was
entered **before** it started; a promotion entered or edited afterwards must never reach a historical backtest.

## 2. Ownership
.NET stores promotions (entered by the tenant or synced from the POS), versioned, with publication times. The AI
validates, maps them to branch-days, turns them into known-future inputs, and measures whether they help each tenant.

## 3. Contract: `GET /ai/data/promotions` (capability `promotions`), one row per promotion version
| Field | Type | Notes |
|---|---|---|
| `promotion_id` | string | stable across versions |
| `version` | int | +1 on every edit, cancellation included |
| `tenant_id` | string | from the token |
| `branch_ids` | string[] or null | null = every branch |
| `scope` | `all`, `category`, `product` | |
| `category_ids` / `product_ids` | string[] or null | with `scope` |
| `type` | `percent_discount`, `amount_discount`, `bundle`, `bogo`, `free_item`, `price_change`, `other` (open set) | |
| `discount_value` | number or null | percent (0–100) or amount |
| `discount_unit` | `percent`, `money` or null | money in the reporting currency |
| `currency` | ISO 4217 or null | with `money` |
| `starts_at`, `ends_at` | datetime with offset | local branch time semantics; inclusive start, exclusive end |
| `business_date_from`, `business_date_to` | date | after the branch cutoff; what the AI uses |
| `status` | `planned`, `active`, `ended`, `cancelled` | |
| `published_at` | datetime (UTC offset) | when this version first became visible in BranchEye |
| `created_at`, `updated_at` | datetime (UTC offset) | |
| `source` | `manual`, `pos_sync`, `import` | with `source_ref` (provider id) |

## 4. Point-in-time rule
A backtest at origin T uses, for each `promotion_id`, the latest version with `published_at` ≤ T. A promotion
whose first version was published after its own start (backfilled) is **never** used to forecast its days in a
backtest, only recorded as an explanation afterwards. A version with `status: cancelled` published ≤ T removes the
promotion from T onwards.

## 5. Missing data is not "no promotion"
A tenant that has never sent promotions has `promotions` absent from its capabilities: the AI then has no promotion
input (unknown), and does not encode "0 promotions". A tenant with the capability but no rows for a period sends an
explicit empty list with `complete_until`, so the AI knows the absence is real.

## 6. Errors and observability
Overlapping versions with the same number, `ends_at` before `starts_at`, unknown branch ids: rejected in .NET. Invalid
rows reaching the AI are skipped and reported in the run's warnings with their ids.

## 7. Security and isolation
Per tenant token; no customer data.

## 8. Acceptance tests (AI behaviour in brackets)
1. Promotion published 1 Feb for 10–12 Feb: a backtest at origin 5 Feb has it as a known-future input [used].
2. Same promotion first published 11 Feb: the 5 Feb backtest does not see it [not used].
3. Edited on 8 Feb from 20% to 30%: origin 5 Feb sees 20%, origin 9 Feb sees 30%.
4. Cancelled on 9 Feb: origin 9 Feb onwards does not see it.
5. Tenant without the capability: forecasts identical to `BE_FORECAST_PROMOTIONS=0`.
6. With the switch off, output numerically identical to today whatever .NET sends.

## 9. Rollout
Endpoint first; the AI consumer stays off; a per-tenant backtest decides whether promotions help that tenant before
anyone turns them on (Mohamed's approval).
