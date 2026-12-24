# Capability inventory: anomaly, explanation, recommendations (23 Dec 2026)

Read-only. Code: `ai/main` at `b14d8d3` (MohamedElkatry/branchEye; `origin`'s copy is 22 commits behind), PR #2
(forecast hardening, `b303152`) where noted, `docs/MILESTONES.md` on `develop` (`3a48cb2`). Sizes: **S** = contained
change with tests; **M** = new engine or contract + engine; **L** = several engines or new data plus contract and .NET.

## Read this first

1. **None of this reaches users today.** On `develop` the Insights, Alerts and Menu Engineering pages run on mock data
   and the backend never calls the AI service. `DOTNET_INTEGRATION.md` dates the data endpoints 26 Feb and the results
   endpoints **12 Mar, after the 1–2 Mar launch**.
2. **The two plans disagree.** `MILESTONES.md` puts the AI assistant in v1.0 (M8, 26–31 Jan) with an **outside** LLM
   provider, and Insights (M3) due **29 Dec**; our .NET doc has the chat gateway on **23 Apr** and the assistant is
   self-hosted. Someone must decide whether .NET computes its own insights (and forecast) or consumes ours.
3. **Built:** unusual days, product decline, menu class, insight texts (ar/en). **Not built:** root cause,
   recommendations engine, patterns, supplier prices, inventory, staffing, waste.
4. All test evidence is **synthetic** (mechanics, not product accuracy).

## 1. Anomaly and pattern detection

| Capability | Where (`ai/`) | Status | Tests / evidence | Milestone (due) | Blocked by |
|---|---|---|---|---|---|
| Unusual sales days | `engines/anomaly` | built, signals → insights | 11 tests; planted events recall 8/8, precision 8/8 | M3 Insights (29 Dec) | .NET endpoints |
| Product decline, menu-class change | `engines/product_performance` | built, signals → insights | 8 tests; a planted decline is the only one found | M3 (29 Dec) | .NET endpoints |
| Alerts | `get_alerts` / `/ai/results/alerts` | **missing**: no alert model, nothing publishes it (the .NET doc promises it) | — | M6 (14–18 Jan): .NET threshold alerts | alerts contract |
| Silent branch / POS outage | `data/quality.py` freshness; anomaly on holidays | **partial**: a run warning when a branch lags >1 day behind the others; a silent normal day is skipped as "missing" | no direct test of the warning | none | a detector |
| Void / refund / discount spikes | — | **missing** (no void or refund fields; discount only used to clean forecast data) | — | none | data contract (M9 POS) |
| Waste spikes | — (rule waiting for them) | **missing**: `waste_spike` is never emitted | — | M4 Waste page (3 Jan) is logging only | engine |
| Supplier price jumps | `engines/supplier_prices` | **planned only** | — | M4 Suppliers & Prices (6 Jan) | engine |
| Trends, peak patterns | `engines/patterns` | **planned only** | — | M3 Peak Hours (24 Dec), likely .NET | engine |
| Forecast drift | `engines/forecast` (live accuracy) | **switch off** (`BE_FORECAST_ACCURACY`); no insight rule | tests | before launch per C-005/C-006 | .NET |

## 2. Explanation and root cause

| Capability | Where | Status | Tests / evidence | Milestone | Blocked by |
|---|---|---|---|---|---|
| Root cause (price, volume, mix, cost, waste, labour) | `engines/root_cause` | **planned only** | — | none (M5 reconciliation causes are .NET) | engine, supplier-price signals |
| `investigate` workflow | `/ai/workflows/investigate` | **missing** on both sides; tool hidden | — | none | endpoint |
| Why an insight fired | insight `params` (observed, expected, basis, period), `signal_ids`, snapshot id | built; `Signal.evidence_refs` never filled | insight tests (10 + 15 review) | M3 | .NET endpoints |
| Forecast provenance | `ForecastResult` (model, selection reason, backtest error, intervals, hashes) | built and published (calendar version added in PR #2) | forecast suite | M3 Forecast (28 Dec) | .NET endpoints |
| Forecast explanations (drivers) | `engines/forecast/explain.py` | **switch off** (`BE_FORECAST_EXPLAIN`), not published | 7 tests | none | C-007 contract |
| Assistant answers traced to data | `agent/evidence.py`, `verify.py` (`feat/assistant-agents`, unmerged) | built | 103 tests, fuzzed | M8 (26–31 Jan) | model, gateway |

## 3. Actionable insights and recommendations

| Capability | Where | Status | Tests / evidence | Milestone | Blocked by |
|---|---|---|---|---|---|
| Insight builder | `connect/insight_builder.py` | **built and publishing `insights`** (unusual day, decline, class change). Waste-from-over-ordering and cost-rise rules **can never fire** (their engines don't exist) | 10 + 15 tests | M3 (29 Dec) | .NET endpoints |
| Under budget | same | **switch off** (`BE_INSIGHTS_BUDGET`) | tests | M5 Budgets (12 Jan) | `budgets` dataset (C-013) |
| Recommendation texts (12, ar/en) | `connect/i18n.py` | built (templates, no quantities or ranking) | tests | M3 | C-014 display rules |
| Recommendations engine (impact-ranked actions) | `engines/recommendations` | **planned only** | — | none | engine, inventory quantities |
| Product matrix | `product_performance.menu_classes` | built, **not published** (`products` never written; tool hidden) | tests | M3 Menu Engineering (27 Dec), likely .NET | contract if .NET wants it |
| Purchase request drafts | assistant tool | tool only; no .NET draft endpoint, no AI quantities | gateway tests | M4 (4 Jan) manual; AI drafts 2 Apr per .NET doc | .NET |
| Alert-rule drafts | — | **missing** (no tool, no contract) | — | none | design + contract |
| Inventory (reorder, stock-out) | `engines/inventory`, `recipe_bom` | **planned only** | — | M4 Inventory (31 Dec) is .NET stock levels | engines |
| Staffing | `engines/labour` | **planned only** | — | not in MILESTONES | engine, roster data |

## Launch 1 March: needed vs not

- **Needed (MILESTONES v1.0):** Insights on screen (M3), alerts (M6, .NET thresholds), menu engineering (M3), the
  assistant (M8), budgets for the under-budget insight (M5). Of these, only the insight logic exists on our side, and
  nothing connects it to the product yet.
- **Not in v1.0:** root cause, supplier price detection, patterns, waste and void detection, recommendations engine,
  inventory and staffing engines, forecast explanations.

## Gaps, most important first

| # | Gap | Size |
|---|---|---|
| 1 | Connect AI results to the product before launch (or decide .NET computes them): endpoints are dated after launch | L (mostly .NET) |
| 2 | Settle the plan conflicts: who computes insights and forecast, assistant date and LLM hosting | S (decision) |
| 3 | Alerts contract + publisher from anomaly signals, and a silent-branch detector | M |
| 4 | Budgets dataset, then switch on under-budget | S once data exists |
| 5 | Supplier-price detection (data already in the contract; unlocks the cost-rise insight) | S |
| 6 | Waste-spike detection (data exists) | M |
| 7 | Root cause (the "why" behind a change) | L |
| 8 | Recommendations with quantities and impact ranking (needs inventory) | L |
| 9 | Publish forecast explanations (built; needs C-007) | S |
| 10 | Void/refund/discount spikes (needs POS fields) | M + .NET |
