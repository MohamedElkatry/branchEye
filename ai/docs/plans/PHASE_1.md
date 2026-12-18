# Phase 1 plan: correctness and Saudi context

Status: **approved by Mohamed on 16 Dec 2026**: D-P1 to D-P4 as recommended, logged for .NET where they touch the contract (C-009, C-010).
Prompt section 8, Phase 1 (January 2027). Closes F-04, F-06, F-07 (first part), F-08, F-09, F-10, F-16 (alignment), F-20 (done in Phase 0). F-05 stays on hold.
The forecast work you asked for on 16 Dec is planned in **`FORECAST_COMPLETE.md`**. Items that overlap are built there, once, and only listed here.

## 1. Items

| # | Item | Finding | Where it is built | Stop-and-ask? |
|---|---|---|---|---|
| 1 | Calendar table 2023 to 2028 (Hijri, Ramadan, Eid, paydays, school terms), weekend per country, overrides, point-in-time rules | F-06, F-07 | **FORECAST step 3** | payday and override ownership (D11 there) |
| 2 | Calendar regressors and day classes; Ramadan and Eid segments in the backtest report | F-07 | **FORECAST step 4** | |
| 3 | No back-fill in `regular_series` (forward-fill only) | rule 6; Phase 0 review | **FORECAST step 2** | |
| 4 | `get_forecast` schema aligned with the engine | F-16 | **FORECAST step 11** | tool schema only |
| 5 | **Unknown is never zero in marts:** `marts.py` lines 40 (`bfill` of prices), 50, 56 and 209 (unknown cost → 0) keep NaN. Coverage shares (`cost_coverage`, `price_coverage`) on daily and monthly marts. Margins are hidden (NaN, reason) below a coverage threshold | F-04 | Phase 1 branch | **threshold is yours** (D-P1) |
| 6 | Duplicate keys checked on all 13 tables: the 7 unchecked ones are expenses, labour-hours, waste, purchases, stock-counts, item-prices, bom. Time-aware opening hours so overnight branches stop flagging every line. Negative quantity: warning or block | F-09 | Phase 1 branch | negative qty policy (D-P2) |
| 7 | `is_final` on every period, from `data_until` and the period end. Open months: margins labelled partial; a month with no expense rows gets opex **unknown**, not 0 (marts lines 342, 344) | F-10 | Phase 1 branch | |
| 8 | **Contract v1.0.0 data fields:** `tax_amount`, `prices_include_tax`, void and refund flags on sales lines; `timezone`, `currency`, `country` required (no UTC/USD defaults); `data_origin`, `data_until`; closures endpoint (§3.6) | F-08 | Phase 1 branch, behind the .NET sign-off (1 Jan 2027) | **yes: .NET consumes it** |
| 9 | Reconciliation test on the multi-POS mock: AI working metrics vs the .NET official metrics, within a stated tolerance. The mock gets an "official metrics" fixture | prompt §4 | Phase 1 branch | tolerance (D-P3) |
| 10 | mypy strict on `data` and `engines` (+ `pandas-stubs`), no behaviour change | D6 of Phase 0 | Phase 1 branch, last | |
| 11 | Phase 0 review leftovers: `outcome` when every engine skipped; the refuse-runs flag checking only engines the tenant can run | Phase 0 review | Phase 1 branch | **yes: C-001 semantics** |
| — | F-05 (untracked waste in cost of sales) | F-05 | on hold until you confirm the definition with .NET | |

Each item: failing test first, then the fix; `/code-review high` and `/simplify` until clean; `/security-review` for `contracts/` changes; ruff, mypy, suite, coverage ≥ 90%; docs and CHANGELOG; push; short report.

## 2. Order and branches

Recommended (D13 in the forecast plan):
1. FORECAST steps 1 to 3 on `ai/forecast-complete`.
2. Items 5, 6, 7, 9, 11 and 10 on `ai/phase-1-correctness`, cut from `feat/ai-notebooks`. Kept apart because they touch marts and quality, not the forecast.
3. Item 8 once the .NET developer signs off the contract.
4. FORECAST steps 4 to 12 continue on their branch.

## 3. Done when (prompt §8, Phase 1)

- The multi-POS mock passes with the Riyadh weekend (Friday and Saturday) and the VAT fields.
- No margin is computed on unknown cost.
- The backtest report shows normal and Ramadan weeks separately. On public data Ramadan weeks don't exist, so this is shown on synthetic data and labelled.

## 4. Decisions needed

| # | Decision | Recommendation |
|---|---|---|
| D-P1 | Cost coverage below which margins are hidden | 95% of net sales with known cost |
| D-P2 | Negative quantity on a sales line: warning (today) or block | keep warning; count it in coverage |
| D-P3 | Reconciliation tolerance against .NET official metrics | 0.5% of net sales per branch-day, 0.01 pp on margins |
| D-P4 | Item 11: `outcome` when every engine skipped (`completed` today) | a new value `nothing_to_do`, so .NET can tell it apart |
