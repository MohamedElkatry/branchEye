# Engines production-readiness audit (read-only, 26 Dec 2026)

Scope: `feat/engines-launch` at `2e68019` (worktree `brancheye-ai-engines`; it sits on `9ddaa44`, not on `fix/pre-launch-2`).
Method: code, contracts, tests and docs read; the 12 engine test files re-run (105 passed, 10.5 s); **one read-only run of
all 22 engines on the demo tenant** (`coffee_chain` through the mock .NET, no publishing, output only in the session
scratchpad) so every "the payload says" below is measured, not assumed. Nothing was edited, committed or pushed. File
paths are relative to `ai/`; `L` numbers are on `2e68019`.

Ownership kept: the AI service computes; .NET owns data, storage, auth, RBAC, UI. Everything .NET must do is in
section 8 as a handoff.

## 1. Executive verdict

The engines are better than the usual first release: unknown is almost never turned into zero (food cost, waste, menu
class, supplier saving, elasticity), action plans cannot be anything but drafts (the contract type is
`Literal["draft"]`), alert ids are deterministic, and every engine publishes through one envelope with a run id and a
snapshot id. **Do not ship all twelve as "full".** Two problems must be fixed first, because they make a screen say
something reassuring that the data does not support:

- **P0-1 "all clear" without evidence.** On the demo run `alerts.types_evaluated` leaves out `forecast_drift`, yet the
  weekly summary prints `no_alerts` for every branch and the strategic assessment headline is `steady` for every branch,
  with POS vs ERP missing entirely. Neither engine looks at `types_evaluated` or lists what is missing.
- **P0-2 Expected Impact (money) is not gated.** Price elasticity is on by default and its Expected Impact (147.17 on the
  demo) flows into the strategic assessment text (`assessment.price_suggestions`). It is an observational regression with
  no holdout validation.

Everything else is P1 or P2 and fits the existing orchestrator: no new infrastructure is proposed anywhere in this
document.

Launch matrix (details in section 9): **Full** alerts, forecast screen. **Limited** root cause and action plans (together),
menu engineering, occasion plans, peak hours (demand only), weekly summary after P0-1. **Experimental** price elasticity,
supplier prices, strategic assessment after P0-1/P0-2. **Hidden until .NET serves the data** POS vs ERP.

## 2. Dependency graph (from `engines/*/engine.py` and `connect/orchestrator.py`)

Run order is `graphlib.TopologicalSorter` over `depends_on` + `optional_deps` (`connect/orchestrator.py` L102-107, a
cycle would raise `CycleError` at plan time). An engine is **skipped** only when a `depends_on` engine did not complete or
a required capability is missing (L142-148); `optional_deps` only order the run. Demo run order:
`metrics, supplier_prices, patterns, forecast, menu_engineering, peak_hours, reconciliation, price_elasticity,
product_performance, forecast_screen, anomaly, recipe_bom, labour, occasion_plans, alerts, inventory, root_cause,
strategic_assessment, action_plans, insight_builder, weekly_summary, recommendations`.

```
metrics ─┬─> forecast ─> forecast_screen ─┬─> occasion_plans (soft)
         │       │                         ├─> weekly_summary (soft)
         │       │                         └─> strategic_assessment (soft)
         ├─> anomaly (soft: forecast) ─┐
         ├─> product_performance (soft: supplier_prices) ─┤
         ├─> menu_engineering ──────────────────────────┐ │
         ├─> peak_hours, reconciliation, price_elasticity ┼──> (soft) strategic_assessment
         └─> alerts (soft: anomaly, product_performance, forecast)
                  ├─> root_cause (HARD alerts; soft forecast) ─> action_plans (HARD alerts; soft root_cause)
                  ├─> weekly_summary (HARD alerts; soft root_cause, action_plans, forecast_screen, menu_engineering)
                  └─> strategic_assessment (HARD alerts; soft 7 more)
supplier_prices ─> (soft) product_performance, strategic_assessment
insight_builder (no hard deps; soft: anomaly, root_cause, supplier_prices, product_performance; reads the SIGNAL STORE)
planned only (skipped, "not implemented"): patterns, inventory, recipe_bom, labour, recommendations
```

### Dependency matrix (declared vs real)

| Engine | Declared hard | Declared soft | Real classification | Behaviour when the upstream is missing or stale |
|---|---|---|---|---|
| forecast | metrics | | **contextual** (no `ctx.upstream("metrics")` anywhere in `engines/`) | metrics failing skips forecast and everything under it although none reads its output (P1-6) |
| forecast_screen | forecast | | hard (reads `fc.data["daily"]`, `fc.result`) | skipped if no forecast (L96-98); excluded branches get no scope (P1-5) |
| anomaly | metrics | forecast | contextual / soft | without the forecast it uses the same-weekday median (`basis` says which) |
| product_performance | metrics | supplier_prices | contextual / soft | |
| alerts | metrics | anomaly, product_performance, forecast | **soft by type** | a missing source drops its types from `types_evaluated`, warning added (L175-179). Good, but per type, not per branch (P1-1) |
| root_cause | alerts | forecast | hard (`up.data["alerts"]`) / soft | forecast drift driver only with the forecast |
| action_plans | alerts | root_cause | hard / soft | root causes not delivered: plans only for the alert itself (L62-65) |
| weekly_summary | alerts | root_cause, action_plans, forecast_screen, menu_engineering | hard / soft | missing source: its lines are left out silently (**P0-1**) |
| strategic_assessment | alerts | 7 | hard / soft | same (**P0-1**) |
| occasion_plans | metrics | forecast_screen | contextual / soft | without the screen: `last_time` only |
| menu, peak_hours, price_elasticity, reconciliation | metrics | | contextual | reconciliation also needs capability `erp_sales` |
| insight_builder | | 6 | **none: reads signals from earlier runs** | see P1-2 |

Cycle test: **none exists** (`grep -rn "Topological\|CycleError" tests` finds nothing relevant). Graph itself is acyclic
today (the planner ran). `plan(only=[...])` follows only `depends_on` (L118), so asking for `weekly_summary` alone runs
`alerts` but not its soft sources: a valid but thinner summary with no marker (covered by P0-1's fix).

Engines whose result looks complete with an input missing: **weekly_summary, strategic_assessment** (P0-1); alerts (per
branch, P1-1); insight_builder (stale signals, P1-2); menu engineering (class shown at low cost coverage, P1-7).

## 3. Result consistency and lineage

### 3.1 Envelope: what every published result carries (measured on the 13 payloads of the demo run)

Common to all (`EngineRun`, `contracts/results.py` L89-98): `run_id`, `tenant_id`, `engine_name`, `engine_version`,
`input_snapshot_id`, `period`, `status`, `warnings`, `created_at`. Gaps:

| Field you asked for | State | Missing in |
|---|---|---|
| tenant_id, run_id, engine_version, input_snapshot_id, status, warnings | present | **insights**: the engines-branch `InsightBuilder` publishes `{"run_id","items"}` only (`connect/insight_builder.py` L283-285); the forecast branch's C-023 envelope fixes it, merge them |
| period_start/end | `run.period` is the **snapshot window** (2023-01-01..2023-06-30 on the demo) for every engine, which is not the period the result describes (weekly summary: last 7 days; menu: 28 days; forecast_screen: next 7) | `metrics` and `forecast` have `period = null` |
| data_as_of | only `alerts.as_of` and `forecast_screen.as_of`; `forecast` has per-branch `data_until`; **absent** in action_plans, root_cause, menu, weekly, strategic, occasion, peak, supplier, elasticity | 9 of 13 |
| snapshot_id | present on all (via `run`) | |
| contract/schema version | `contract_version` on 12 of 13; **`metrics` has none** (`metric_version` only) | metrics |
| branch scope | per scope/item `branch_id` in all; no top-level "branches covered / not covered" anywhere | all (P1-3) |
| status / warnings | `run.status` is always `completed` (a failed engine publishes nothing); partial states live in per-scope fields (`status: available / not_enough_data`, accuracy `collecting`, `cost_known`) | |

### 3.2 Downstream lineage

| Result | What it records of its inputs | Gap |
|---|---|---|
| root_causes | `alerts_run_id` | no alert snapshot/version |
| action_plans | `alerts_run_id`, `root_causes_run_id` | |
| forecast_screen | `forecast_run_id` | |
| weekly_summary, strategic_assessment | `sources: [{kind, run_id}]` (the **same** run id for all, measured) | not the source's `engine_version`, `as_of`, `contract_version`; missing sources are not listed; line `refs` are alert ids only |
| insights | nothing | P1-2 |

### 3.3 Can Weekly summary / Strategic assessment mix snapshots or periods?

Within a run: **no**. Both read only `ctx.upstream(engine).result` of the same `RunContext` (`engines/weekly_summary/engine.py` L48-52,
`engines/strategic_assessment/engine.py` L58-62), and a result whose publication failed is treated as absent (`ctx.unpublished`).
Same snapshot is therefore guaranteed by construction. What is **not** guaranteed:

- **Mixed periods inside one snapshot.** Alerts (last 7 final days per branch, different end days per branch), menu (28 d),
  peak hours (28 d + 28 d), elasticity (180 d), supplier (28 d), forecast screen (next 7 days) are put side by side under
  one `period` that is the whole snapshot window (strategic L74-75) or the last 7 days (weekly L65). The weekly summary's
  `period` is true only for the alert and forecast lines.
- **Cross-run mixing** exists in exactly one place: the **signal store** (`connect/orchestrator.py` L158-160 replaces an
  engine's signals only when it completes; `connect/insight_builder.py` L277-279 reads every stored signal overlapping the
  window). If anomaly fails this run, last run's anomaly signals still feed Insights.

**Proposed rule.** Same snapshot required (already true). Every composite result (weekly, strategic) gets
`sources_missing: [{kind, reason}]` and per source `{kind, run_id, as_of, period}`; a line shows its own window
(`window_days`/dates) in `params`. The best-available mode is therefore the only mode, but it is *labelled*: the UI shows
"based on 5 of 7 sources" from these fields. For Insights: `signal_store.query` gets `run_id` or `created_at >= snapshot
start` so only signals of engines that completed in **this** run are used (one filter).

### 3.4 Can an older result overwrite a newer one at .NET?

Yes, today, because nothing in the contract orders results. Documents say "replace the previous document" (C-040..C-051);
`run_id` is random (`run_<uuid4>`), `created_at` is the wall clock of the AI container, the idempotency key only stops an
identical repeat. Two containers can run the same tenant at once (`app/tenancy.py` L48-58: the lock is per process) and a
slow retry of an old run can land after a newer one. **What the contract must say (handoff H1):** a result is applied only
if `(run.input_snapshot_id's window end = as_of, run.created_at)` is newer than the stored document of the same
`(tenant_id, kind[, branch scope])`; otherwise 200 with `ignored: older`. The AI side adds one field to `EngineRun`:
`data_as_of` (the snapshot's last business day) so .NET compares data freshness first, creation time second.

## 4. Missing, partial and stale data (per engine, measured or from code)

| Engine | Missing | Partial / closed / delayed | Insufficient history | Never zero? |
|---|---|---|---|---|
| alerts | `types_evaluated` drops types whose source failed | last incomplete days excluded (`marts.complete_until`, L278, L324); declared closed days left out by anomaly | KPI alerts need `MIN_KPI_DAYS=5` days (L332); anomaly needs 28 history days, 4 same weekdays | yes (cost NaN gives no alert, L338) |
| forecast_screen | no forecast: skipped | excluded branch: only in the network's `branches_missing` | accuracy `collecting` until 28 scored branch-days | yes |
| root_cause | skipped without alerts | `data_gap` driver for days without sales | baseline `MIN_BASELINE_DAYS=14` for waste | yes |
| action_plans | root causes absent: alert-only actions | | | n/a |
| menu_engineering | unknown cost: **no class** (`menu_classes` returns None) | | **none**: an item sold 3 days in the window is a "dog" (P1-7) | yes |
| weekly / strategic | source absent: line omitted, **nothing said** | | | the omission reads as "fine" (P0-1) |
| occasion_plans | no forecast/no history: `no_history` hint | | `MIN_OCCASION_DAYS=2`, `MIN_BASELINE_DAYS=14` | yes |
| peak_hours | no labour data: `staffing.status = no_labour_data` | | `MIN_DAYS=14` trading days, scope `not_enough_data` | yes; staffing has **no minimum** of labour days (P1-8) |
| supplier_prices | no purchases: saving null | one supplier: `comparable=false` | | yes; **no staleness limit** on a price (P1-9) |
| reconciliation | dataset not served: skipped (`erp_sales`) | one side missing: `pos_only` / `erp_only` | `MIN_RATIO_DAYS=7` | yes; **no posting-delay grace** (P1-10) |
| price_elasticity | | | `MIN_DAYS=56`, two price levels held 7 days, 5% spread | yes, but see P0-2 |
| insight_builder | no signal store: skipped | | | stale signals (P1-2) |

POS outage: a day with no rows is `is_missing_day`, excluded from anomaly actuals (`engines/anomaly/engine.py` score_branch,
`trading` mask) and from KPI windows (alerts L330); never scored as zero. The gap: the alert that was open for that branch
then **disappears** and .NET resolves it (P1-1).

## 5. Engine-specific findings

**Alerts** (`engines/alerts/engine.py`). Dedup: stable `alert_id` (`alert_id()` L82-85: tenant, type, branch, product,
metric, plus first day only for sales events), so a sliding-window alert keeps its id while the condition lasts. Cooldown /
states: the AI keeps none; it publishes the *current list* and `.NET` must derive new / active / resolved (H2). Minimum
volume: only day counts and `sales > 0`; no absolute floor, so a tiny branch can raise a high alert (P2-1). Data
completeness before anomaly: yes (final days only). POS outage: see above (P1-1).

**Forecast screen** (`engines/forecast_screen/engine.py`). The accuracy card is **WAPE (sum of absolute errors / sum of
actuals, pooled)** of the *published* 1-7-day-ahead forecasts scored against actuals over the last `READ_DAYS=91` days
(`engines/forecast/accuracy.py` L36, L141, L150-158), **per branch and for the network ("all", pooled, i.e. weighted)**,
`available` only after `MIN_SCORED_DAYS=28` branch-days (L54), else `collecting` (with `scored_days`) or `off`. The
contract itself notes the design says MAPE and the engine measures WAPE (label waits on Mohamed): keep WAPE. A **new or
excluded branch has no scope at all** (L106: scopes only for branches that have forecast points), so the screen cannot say
"collecting history" (P1-5). On the demo the card is `off` (no live accuracy), correct.

**Root cause** (`engines/root_cause/engine.py`). Label `hypothesis` on item and result (contract `Literal`), no causal wording
in English templates (scan of all 191 templates: no "caused / because / due to"); `not_checked` lists what cannot be seen.
Gaps: (a) one driver has no evidence: `_season` (L138-139: `evidence=[]`, fixed `confidence="medium"`); (b) **`confidence` is
not statistical**: `confidence(share)` (L54-58) turns a share of a decomposition into high/medium/low, and ten driver calls pass a
hard-coded `conf="medium"/"low"` (e.g. L232, L256, L263, L364). Rule you set: confidence only with a statistical basis, so this
field must not be shown as confidence (P1-4); (c) Arabic `root_cause.driver.mix_shift` and `waste_reason` say "بسبب" (because
of) where the English says "from the mix" / "logged as" (P2-2).

**Action plans** (`engines/action_plans/engine.py`). Baseline is implicit (the check's `target` is the driver's earlier level,
L35-44), target, evaluation window (`check.window_days`, `check_after`) and status are explicit; `status` and `label` are
`Literal["draft"]` in the contract (L645-665), no code path creates a purchase request or any .NET call. Nothing can turn a
draft into a real action inside the AI. Gap: baseline value and baseline period are not their own fields (P2-3).

**Menu engineering** (`engines/menu_engineering/engine.py`, `engines/product_performance/engine.py` L50-66). Cost source:
recipe x item price in force that day, else the product's `unit_cost` (`data/marts.py` L60-80; the fallback is the *current*
master cost applied to past dates). Without a trusted cost: `menu_class = None`, `cost_known=false` (never a Dog). Thresholds:
popularity = share >= 0.7/n (`POPULARITY_FACTOR`), margin >= unit-weighted average of items with known cost. Gaps: no minimum
cost coverage (a scope with 10% of sales costed still classes those items against their own average) and no minimum sales days
per item (P1-7); `cost_coverage_pct` is published, so .NET can already show it.

**Weekly summary** (`engines/weekly_summary/engine.py`). The engine computes no number: every param is copied from a source
document (docstring L1-10). Sum/sum: the network forecast and menu figures are weighted at their source (network forecast = sum
of branch points only when every branch has a point; menu `plate_cost_pct` = cost / net sales of costed items; accuracy pooled).
**Coverage is not shown** ("8 of 10 branches"): branches are the union of branches with an alert or a screen/menu scope (L57,
L73-76), so a branch with none of them silently does not exist in the summary (P1-3). "No alerts" line: P0-1 (L87-88).

**Occasion plans** (`engines/occasion_plans/engine.py`, `data/occasions.py`). Calendar source: the calendar tables
(`data/calendar.py`, Umm al-Qura estimate); `status` `expected` until every day of the span follows an announced month start
(`confirmed`, `data/occasions.py` L9-10, L77); fixed-date occasions always confirmed. Data-based and general are separated by
structure: `forecast` (served forecast), `last_time` (history), `hints` (only from those numbers; `no_history` otherwise);
there is no free "seasonal note". Admin override: none on this branch; the moon-sighting overrides (C-028) live on
`fix/pre-launch-2`, so after merging, `occasion_plans`, `forecast_screen` tags, `anomaly` and `alerts` must read the same
calendar source or two screens disagree on the day of Eid (P1-11).

**Peak hours** (`engines/peak_hours/engine.py`). Demand analytics are sound (28 days, `MIN_DAYS=14`, `not_enough_data`).
"Add N staff" is a structured field (`staffing.status = suggested | no_labour_data | no_orders`, L154-171) so .NET **can hide it**
until labour data exists; recommendation: ship demand only and hide staffing (the text is generated even for one day of labour
data, P1-8).

**Supplier prices** (`engines/supplier_prices/engine.py`). One `unit_cost` per item and supplier from the price list, one `unit` per
item; **no pack size/unit-of-measure normalisation per price row, no VAT flag, no currency per row, no minimum order, lead time or
payment terms**, and `is_cheapest` / `cheapest_supplier_id` (L116, L127) name a winner on price alone. The saving multiplies the
window's purchased quantity by the gap to the cheapest, i.e. assumes all of it could move (P1-9).

**POS vs ERP** (`engines/reconciliation/engine.py`). Same definition is *assumed* in a docstring (`contracts/data.py` L221-223: net =
after discounts, before tax); no per-row definition field. Fixed tolerance 0.5% (L40); statuses `matched | discrepancy | pos_only |
erp_only`; hypotheses carry evidence; "nothing is resolved by the AI". Gaps: refunds/cancellations/posting delay are not modelled
beyond a `day_shift` hypothesis, and the most recent days (ERP not posted yet) are judged like old ones (P1-10); the word
"discrepancy" should be shown as a difference to review, not an error (UI copy).

**Price elasticity** (`engines/price_elasticity/engine.py`). Weekday-adjusted log-log OLS on each product's own price history, 95%
range, `MIN_T=2.5`, a suggestion only when the impact is positive at both ends of the range, margin vs revenue never summed
together (L58-60, summary L1085-1094). It is still observational: promotions, season and cost-driven price changes are confounders,
no holdout validation exists, and with hundreds of products a t of 2.5 produces false positives (demo: 239 items, 3 estimated, 2
suggestions, Expected Impact 147.17 per 28 days). Experimental; P0-2.

**Strategic assessment** (`engines/strategic_assessment/engine.py`). There is **no scorecard**: no weights, no score, only a
categorical `headline` (`attention_needed | steady | limited_information`, L112-113). So "no final score when key inputs are
missing" is satisfied trivially, but the headline is not: `steady` is printed whenever two or more sources exist and no critical
alert / open reconciliation difference is found (P0-1). An unavailable engine is not counted as bad (good) but is also not
shown as unavailable (the same fix). Money lines: supplier saving and price-suggestion impact (L122-149); the second must be
gated (P0-2).

## 6. Money and definitions

- **Float, not Decimal.** All money is float64 rounded at the output with `round(x, 2)` (76 `round(` calls under `engines/`;
  `engines/metrics/engine.py` L1-4 documents it and the Decimal switch). Per-unit costs keep 4 decimals (supplier). Acceptable for
  analytics, not for accounting; no result is a ledger figure (`metric_source: ai_working`, `impact_label: estimate`).
- **Rounding policy**: 2 dp money, 1 dp percentages, 4 dp unit costs, scattered per engine (`_r` helpers duplicated in 6 engines); no
  shared constant (P2-4).
- **Weighted ratios**: network WAPE, plate cost %, food-cost % are sum/sum. Good.
- **Currency**: one per tenant, `money_currency(caps)` = reporting currency else currency (`contracts/data.py` L264-266); mixed
  currencies without a reporting currency block the run (data quality gate).
- **Assumed financial definitions** (not taken from a contract field): (1) POS net sales = after discounts, before tax, stated only
  in the ERP dataset's docstring (`contracts/data.py` L222); (2) the ERP's net sales has the same definition (same line);
  (3) COGS and plate cost use the product master `unit_cost` for any date without a recipe (`data/marts.py` L64-79), the current
  cost applied to the past; (4) supplier `unit_cost` is per the item's one unit, VAT status unknown; (5) alerts' `impact_estimate`
  is observed minus expected net sales (a sales difference, not profit), the product decline impact is lost units times net
  price, food cost impact is `(value - threshold)% x net sales`; (6) elasticity impact is margin only when the unit cost is
  known, else revenue (labelled `impact_basis`); (7) "waste cost" is the POS's own waste cost where the POS tracks waste.

## 7. Templates and text

- Hypotheses: no certain wording in English (scan: none of "because / caused / due to / led to / proven / guarantee / will
  increase" in 191 templates). Arabic: 2 root-cause lines use "بسبب" (P2-2); `occasion.status.confirmed` "مؤكد (معلن)" is correct
  because it means announced.
- Confidence: statistical basis only for **elasticity** (t-statistic and range width). Root-cause `confidence` has none (P1-4).
- Arabic/English parity: every key has both languages and the same placeholders (scripted check over all 191: 0 mismatches).
- **Untrusted text**: product names, categories, supplier names, item names, waste reasons and waste item keys are copied
  straight from tenant data into results (`menu_engineering/engine.py` L92 and L112, `supplier_prices/engine.py` L60, L113, L129,
  root-cause `waste_*` `key`) with no length limit, control-character stripping or markup handling. `render()` (`connect/i18n.py`
  L684-692) fills `str.format` values as given; `.format` does not re-interpret values, so there is no template injection, but a
  name like `<img onerror=...>` or "ignore previous instructions" reaches whoever renders it (.NET/UI) and the assistant's tool
  results (P1-12). The assistant keeps tenant text out of its system prompt, which protects the prompt but not the screen.

## 8. Figma states per engine screen (AI side = fields the result carries; .NET side = what the host must supply)

Legend: **Y** supported by the result, **p** partly, **N** not supported, **(.NET)** owner is .NET.

| Screen | success | partial | insufficient data | stale | no data | failed | permission denied |
|---|---|---|---|---|---|---|---|
| Alerts | Y | p `types_evaluated` (type, not branch) | N per branch (P1-1) | p `as_of` | p empty list ≠ "not evaluated" | (.NET) no doc, run outcome | (.NET) |
| Forecast | Y | Y `branches_missing`, `day_status` | **N** new/excluded branch has no scope (P1-5) | p `as_of`, `data_until` | N (skipped = no doc) | (.NET) | (.NET) |
| Root cause | Y | p `not_checked` | Y empty `drivers` | N | N | (.NET) | (.NET) |
| Action plans | Y | p alert-only actions | Y none | N | N | (.NET) | (.NET) |
| Menu engineering | Y | Y `cost_known`, `unclassified`, `cost_coverage_pct` | p (no min days) | N no `as_of` | N | (.NET) | (.NET) |
| Weekly summary | Y | **N** (P0-1) | N | N | N | (.NET) | (.NET) |
| Occasion plans | Y | Y `forecast`/`last_time` null, `no_history` | Y | N | Y empty items | (.NET) | (.NET) |
| Peak hours | Y | Y staffing status | Y `not_enough_data` | N | N | (.NET) | (.NET) |
| Supplier prices | Y | Y `comparable=false`, saving null | p | **N** price age (P1-9) | N | (.NET) | (.NET) |
| POS vs ERP | Y | Y `pos_only/erp_only` | p | N | Y skipped | (.NET) | (.NET) |
| Price elasticity | Y | Y `not_enough_data` + reason | Y | N | N | (.NET) | (.NET) |
| Strategic assessment | Y | **N** (P0-1) | `limited_information` only | N | N | (.NET) | (.NET) |

Generic gaps: the AI publishes **nothing** when an engine is skipped or fails, so "no data", "failed" and "stale" are all
the same silence. Minimum fix without new infrastructure: .NET reads the run report (`/internal/runs/{id}` result: per-engine
`status` and `warnings`) and shows "last result N days ago, latest run failed / data not available"; the AI adds
`data_as_of` to the envelope (P1-3). Permission denied is entirely .NET (RBAC); the AI must only never put another branch's
data into a document meant for a branch-limited user (documents are tenant-wide, so .NET filters scopes by branch: H4).

## 9. Findings list (severity, evidence, smallest fix)

### P0

| # | Finding | Evidence | Smallest fix | Tests |
|---|---|---|---|---|
| P0-1 | Weekly summary and Strategic assessment give an all-clear when sources are missing or types were not evaluated | weekly `engines/weekly_summary/engine.py` L87-88 (`no_alerts` whenever the list is empty), L53-54; strategic L112-113 (`steady` if >= 2 docs), L63; demo run: `types_evaluated` lacks `forecast_drift`, yet every branch has `no_alerts` and `steady`, reconciliation absent | pass `types_evaluated` into `_alert_lines`: an empty list is `no_alerts` only if all 6 types were evaluated, else `alerts_unknown` (new text key); add `sources_missing` and `coverage` to both results; headline `steady` only when alerts evaluated all types and forecast_screen present, else `limited_information` | see 10.1 |
| P0-2 | Expected Impact (money) of the elasticity engine is on by default and feeds the strategic assessment | `engines/price_elasticity/engine.py` L41 (default "1"); `engines/strategic_assessment/engine.py` L132-149 (`assessment.price_suggestions` with `impact`); demo: 2 suggestions, 147.17 | default `BE_PRICE_ELASTICITY=0` for customers (or per-tenant flag from .NET); strategic drops the money line and keeps the count (the `_count` variant exists) unless the engine is flagged validated | 10.2 |

### P1

| # | Finding | Evidence | Smallest fix |
|---|---|---|---|
| P1-1 | An alert disappears (and .NET resolves it) when its branch has too little data (POS outage); `types_evaluated` is per type | `alerts` L332 (`len(d) < MIN_KPI_DAYS: continue`), L175 (per-type evaluation), contract L439-453 | add `branches_not_evaluated: {type: [branch_id]}` to `AlertsResult`; branch skipped for insufficient data goes there; .NET keeps those alerts |
| P1-2 | Insights read signals of earlier runs when an engine did not complete this run; its result has no envelope | `connect/orchestrator.py` L158-160, `connect/insight_builder.py` L277-285 | filter signals by this run's completed engines; merge C-023 (`InsightsResult` envelope) from `fix/pre-launch-2` |
| P1-3 | No coverage or freshness fields on composite or per-branch results (8 of 10 branches; `data_as_of`) | section 3.1; `weekly_summary` L57, L73-76 | `EngineRun.data_as_of`; `branches_included/missing` on weekly, strategic, menu, peak, elasticity, occasion |
| P1-4 | Root-cause `confidence` has no statistical basis; one driver has no evidence | `root_cause` L54-58, L138-139, L232, L256, L263, L364 | rename to `strength` (share-based, derived) or null `confidence`; give `calendar_season` evidence (the alert's `calendar_context` dates) |
| P1-5 | New or excluded branch has no forecast-screen scope | `forecast_screen` L106 | scope per forecast branch including excluded ones, with `status` and the forecast's `reasons` |
| P1-6 | `depends_on = ("metrics",)` is a hard gate with no data dependency | no `upstream("metrics")` use in `engines/`; `connect/orchestrator.py` L143 | move `metrics` to `optional_deps` in forecast, anomaly, product_performance, menu, peak, elasticity, occasion, reconciliation (marts are built per run) |
| P1-7 | Menu classes at low cost coverage / for new items | `menu_engineering` `_scope` L96-125; `menu_classes` L50-66 | no class when `cost_coverage_pct < 80` or the item sold on fewer than 14 days of the window (`unclassified` already counts them) |
| P1-8 | Staffing suggestion without a labour-data minimum | `peak_hours` L154-171 | `staffing` only when labour hours exist on >= `MIN_DAYS` days; otherwise `no_labour_data` |
| P1-9 | Supplier: "cheapest" and saving without terms, no price age, no pack size/VAT | `supplier_prices` L116, L127, saving block | rename to `lowest_unit_price`; add `price_age_days` and `stale` (older than 90 d), `basis: unit_price_only`; no saving when pack sizes differ |
| P1-10 | POS vs ERP judges not-yet-posted days | `reconciliation` L40, L122-131 | `GRACE_DAYS` setting (default 2): newest days are `pending`, not `discrepancy` |
| P1-11 | Calendar source differs after merging with the forecast branch (moon-sighting overrides) | `data/occasions.py` L77, `anomaly` L87-90, forecast branch C-028 | one function `calendar_for(country, as_of)` that applies the overrides, used by occasions, anomaly, alerts and forecast screen |
| P1-12 | Tenant-written names are published unsanitised | section 7 | one `clean_label(text, 80)` (strip control characters and markup characters, cap length) in the three readers |
| P1-13 | Older result can overwrite newer at .NET | section 3.4 | contract sentence + `data_as_of` (handoff H1) |

### P2
P2-1 no absolute volume floor for sales alerts (`anomaly`, expected near zero). P2-2 Arabic "بسبب" in two root-cause texts
(`connect/i18n.py` L332-347). P2-3 action plan baseline value/period not separate fields. P2-4 rounding helper `_r` duplicated in
6 engines (one shared constant). P2-5 elasticity: no multiple-testing control. P2-6 `plan(only=)` ignores `optional_deps`. P2-7
master `unit_cost` applied to past dates.

## 10. Exact tests to add

1. **P0-1** `tests/test_weekly_summary.py::test_no_alerts_line_needs_every_type_evaluated`: alerts result with `types_evaluated`
   missing `sales_drop` and no items -> the branch line is `alerts_unknown`, never `no_alerts`;
   `::test_missing_sources_are_listed` (menu absent -> `sources_missing == [menu-engineering]`);
   `tests/test_strategic_assessment.py::test_headline_is_steady_only_with_full_alerts_and_forecast` and
   `::test_unavailable_engine_is_listed_not_counted`.
2. **P0-2** `tests/test_strategic_assessment.py::test_no_money_line_from_an_unvalidated_elasticity` (flag off -> `price_suggestions_count`
   only); `tests/test_price_elasticity.py::test_default_is_off_for_customers`.
3. `tests/test_orchestrator.py::test_the_dependency_graph_has_no_cycle_and_hard_deps_exist` (plan() over `all_engines()`, every
   `depends_on` name is a registered engine) and `::test_metrics_failure_does_not_skip_independent_engines` (P1-6).
4. `tests/test_alerts.py::test_a_branch_with_too_little_data_is_listed_not_resolved` (P1-1).
5. `tests/test_insight_builder.py::test_signals_of_an_engine_that_did_not_run_are_not_used` (P1-2).
6. `tests/test_forecast_screen.py::test_an_excluded_branch_has_a_scope_with_a_reason` (P1-5).
7. `tests/test_root_cause.py::test_every_driver_has_evidence_and_no_unfounded_confidence` (P1-4); `tests/test_i18n.py::test_no_causal_arabic`.
8. `tests/test_menu_engineering.py::test_low_cost_coverage_gives_no_class`, `::test_new_item_gets_no_class` (P1-7).
9. `tests/test_peak_hours.py::test_staffing_needs_labour_days`; `tests/test_supplier_prices.py::test_stale_price_is_flagged_and_no_best_without_terms`;
   `tests/test_reconciliation.py::test_newest_days_are_pending`.
10. `tests/test_contracts_envelope.py::test_every_result_has_data_as_of_and_contract_version` (all 13 result kinds, runs the real
    engines on the demo snapshot like the audit script did).
11. `tests/test_text_safety.py::test_hostile_names_are_cleaned` (name with control characters, 5,000 characters, markup, an
    instruction sentence -> published label is short and plain).
12. `tests/test_results_order.py` (AI side): `data_as_of` equals the snapshot's last business day on every result.

## 11. Proposed fixes, ranked by value for the effort

1. P0-1 (weekly + strategic honesty): small, removes the only "false reassurance" in the set.
2. P0-2 (gate Expected Impact): one default and one conditional.
3. `data_as_of` + coverage fields (P1-3, P1-13): one envelope field, makes stale/ordering decidable by .NET.
4. P1-1 (per-branch evaluation): protects open alerts during outages.
5. P1-5, P1-7, P1-8, P1-9, P1-10: each is a gate or a status on data the engine already has.
6. P1-2 + C-023 merge, P1-6, P1-11: do with the merge of the forecast branch.
7. P1-4, P1-12: wording/sanitising, no model change.

## 12. .NET handoffs (not code)

- **H1 Ordering.** Apply a result only if `data_as_of` (then `run.created_at`) is newer than the stored document of the same
  `(tenant_id, kind, scope)`; else ignore with 200 `ignored: older`. Use the idempotency scope of `docs/dotnet/IDEMPOTENCY_SCOPE.md`
  (`tenant_id, result_kind, key`; 409 for another payload).
- **H2 Alert states.** `new / active / resolved` are .NET's: new = first time an `alert_id` appears; resolved = absent from a run that
  lists the alert's type in `types_evaluated` **and** the branch is not in `branches_not_evaluated` (after P1-1). `notify` fires
  once per `alert_id`. No cooldown exists in the AI.
- **H3 Failed / no data / stale.** No document is published for a skipped or failed engine: show the last document with its
  `created_at`/`as_of` age and the run report's per-engine status.
- **H4 Permissions.** Every document is tenant-wide: filter scopes and items by the user's branches (and hide network scopes
  when the user cannot see all branches, because network totals leak other branches' sums).
- **H5 Data to serve.** `erp-daily-sales` (with a stated definition), `labour-hours`, supplier prices with pack size, unit, VAT flag,
  currency, minimum order and lead time, `alert-thresholds` (C-040), a tenant flag `price_elasticity_validated`.
- **H6 Rendering.** Treat every `name`, `category`, `key` and supplier name as text, never HTML; the AI also cleans it (P1-12).
- **H7 Language.** Show `confidence` only for price elasticity; root-cause strength is a share, not a probability.

## 13. Launch matrix

| Engine | Ship as | Conditions |
|---|---|---|
| Alerts | **Full** | P1-1 and H2 for outage safety; thresholds default is documented |
| Forecast screen | **Full** | P1-5; accuracy labelled WAPE |
| Root cause | **Limited** | hypothesis label kept; hide `confidence` (P1-4) |
| Action plans | **Limited** | draft badge; ships with root cause |
| Menu engineering | **Limited** | show cost coverage; P1-7 |
| Occasion plans | **Limited** | after the calendar source is shared (P1-11); "expected" badge |
| Peak hours | **Limited (demand analytics only)** | hide staffing until labour data and P1-8 |
| Weekly summary | **Limited after P0-1** | until then hidden |
| Strategic assessment | **Experimental after P0-1 and P0-2** | until then hidden |
| Supplier prices | **Experimental** | no "cheapest/best" wording; needs terms (P1-9, H5) |
| Price elasticity | **Experimental, read-only** | Expected Impact hidden from customers (P0-2) |
| POS vs ERP | **Hidden until .NET serves `erp-daily-sales`** | then Limited with grace days (P1-10) |
| Insights (builder) | **Limited** | after merging C-023 and P1-2 |
| patterns, inventory, recipe_bom, labour, recommendations | **Hidden** | planned engines, skipped by design |

## 14. What this audit did not do

No code or test was changed; the demo tenant has no alerts or ERP data, so root-cause and action-plan outputs were audited from
code and their tests (all passing), not from a live payload; nothing was checked against a real .NET; the real-model assistant
evaluation is outside this scope.

---

# Fixes applied (26 Dec 2026, branch `fix/engines-blockers`, from `feat/engines-launch` 2e68019; local commits, nothing pushed or merged)

The sections above are the audit as written; they are not rewritten. This section says what was fixed, how it was checked and
what is left. Owner decisions of 26 Dec override the audit's recommendations where they differ (listed under each item).

## 1. What was done, per item (one commit per item, then small follow-ups)

| Item | Commit | What changed | Contract | Owner decision applied |
|---|---|---|---|---|
| P0-1 false all-clear | 1bee4cb (+70b3fb1 format) | Alerts publish `types_not_evaluated` (with reason) and a `branch_coverage` row per branch: `no_alerts` only when every applicable type was evaluated for the branch, else `alerts_found`, `partial`, `not_evaluated`, `insufficient_data`. A type is evaluated for a branch only when its source ran and the branch has 5 trading days in its last 7 and its last complete day is at most 3 days old (stale/short data is `insufficient_data`, an unknown cost is `cost_unknown`); alerts are raised only for evaluated pairs. Weekly summary and strategic assessment read the coverage: no `no_alerts` line and no `steady` headline unless fully evaluated; they print `alerts_partial` / `alerts_unknown`, list `sources_missing` and say `completeness: partial`. New strategic headline `partial` (key inputs: alerts for the scope, forecast screen, menu engineering, POS vs ERP; there is no score). A document without coverage counts as not evaluated. | C-052 | the four branch statuses; "partial with what is missing" |
| P0-2 ungated Expected Impact | ba5a140 | Flag `BE_EXPECTED_IMPACT`, default off: no suggestion and no money figure leaves the engine, `summary.expected_impact` is null, the strategic assessment shows no price line unless the document says `expected_impact.status = on`. When on: `experimental` label; published only after three explicit checks (>= 90 trading days; two price levels each held >= 10 days and >= 10% apart; 95% range of the elasticity entirely below zero and no wider than 1.0); each figure states `measure` (gross profit or revenue), currency, period (the 28 days it is based on) and four assumptions; failed estimates list `impact_checks_failed`. | C-053 | flag off by default; conditions defined |
| P0-3 missing data never resolves an alert | a6d69c3 (+b99b2c3) | Alert lifecycle `new / active / monitoring_unavailable / resolved / reopened` with `state_history`, `first_seen`, `last_seen`, `resolved_at`; the previous published alerts result is the memory. An open alert whose branch/type was not evaluated stays in `items` as `monitoring_unavailable` (`monitoring_status` `insufficient_data` or `monitoring_unavailable`, reason kept) with `resolved_at` null; it is re-evaluated by the next run (`monitoring_restored`). Resolved alerts (evaluated run, condition gone) go to `resolved_items` for 30 days so a return is `reopened`. Unknown branch or type is never resolved. Without a readable history `lifecycle_basis` is `none`. | C-054 | states; handoff below |
| P1-1 envelope | 1f573de, dc6a045 (+ea3bf5f, 8aba55d line lengths) | One envelope stamped by the orchestrator on every result and on Insights (which had none): `data_as_of`, `period` (never null), `contract_version`, `result_version`, `input_result_ids`, `inputs[...]`, `coverage`. `RunContext.upstream` refuses an output built from another snapshot or another data day (`rejected`); weekly/strategic list it as `other_snapshot` / `other_period`; root cause and action plans skip instead of crashing; each composite source carries its own date and versions. Insights use only signals of this snapshot written by engines that completed in this run. The mock .NET refuses an older result (409 `older_result`) by `(data_as_of, result_version)` per `(tenant, kind, target)`. | C-055 | version field; monotonic rule documented |
| P1-2 engine-specific | 589134c, 37bb165 | Forecast screen: a row for every branch (`available`, `short_history`, `excluded`, `not_forecast`, with reasons). Root cause: `confidence` replaced by `evidence_strength` (defined in code, every driver has evidence; two Arabic "because" texts reworded). Supplier prices: lowest price per the item's unit among fresh prices (90-day limit), stale prices listed and never compared, no cheapest/saving without unit or two fresh prices, `price_basis`, `not_compared`. Tenant-written text cleaned to plain text (`connect/text.py`). `metrics` demoted from a hard dependency to an ordering one in the eight engines that never read it. | C-056 to C-059 | as asked |

Small follow-up commits (formatting, line lengths, mypy, the skip-not-crash fix) are separate because the item commits were already
made; they change no behaviour beyond what is listed.

## 2. Every changed file and why

Source (`ai/`): `contracts/results.py` (new fields and types for C-052 to C-059); `connect/coverage.py` (new: missing-source and
branch-coverage helpers, source references); `connect/envelope.py` (new: the envelope stamp); `connect/text.py` (new: plain-text
cleaning); `connect/orchestrator.py` (calls the stamp); `connect/insight_builder.py` (this run's signals only, `insights.v1`);
`connect/i18n.py` (new texts in English and Arabic, "experimental" wording, no causal Arabic); `engines/base.py` (`upstream`
refuses another snapshot or day, `rejected`); `engines/alerts/engine.py` (coverage, checks, lifecycle hook, cost types read the
marts); `engines/alerts/lifecycle.py` (new); `engines/weekly_summary/engine.py` and `engines/strategic_assessment/engine.py`
(coverage, sources missing, headline `partial`, no money line unless on); `engines/price_elasticity/engine.py` (flag, validation,
labels); `engines/forecast_screen/engine.py` (rows for every branch); `engines/root_cause/engine.py` and
`engines/action_plans/engine.py` (evidence strength; skip when the alerts input is refused); `engines/supplier_prices/engine.py`
(fresh prices, labels, cleaning); `engines/menu_engineering/engine.py` (cleaning); `engines/anomaly`, `product_performance`,
`reconciliation`, `peak_hours`, `occasion_plans`, `menu_engineering` (`metrics` is an ordering dependency only);
`mock_dotnet/main.py` (refuses older results, trims resolved items and coverage per branch).

Docs: `docs/dotnet/CONTRACTS_CHANGELOG.md` (C-052 to C-059, with the .NET actions), `docs/dotnet/contracts.schema.json` and
`DATA_CONTRACTS.md` (regenerated), `docs/review/RESUME_ENGINES_BLOCKERS.md` (new resume note).

Tests (new): `test_engine_blockers_coverage.py` (9), `_impact.py` (11), `_lifecycle.py` (9), `_envelope.py` (13), `_rows.py` (4),
`_p12.py` (17). Updated for the new behaviour: `test_alerts.py`, `test_weekly_summary.py`, `test_strategic_assessment.py`,
`test_price_elasticity.py`, `test_supplier_prices.py` (prices older than 90 days made fresh), `test_root_cause.py`.

Not touched (forecast- or assistant-owned): `engines/forecast/*`, `agent/*`, and the C-022/C-033 entries.

## 3. Scenarios added (all in the fake .NET or the engines, no real service)

| Scenario | Test | Result |
|---|---|---|
| POS outage (six days without data) | `test_engine_blockers_lifecycle::test_a_pos_outage_keeps_the_alert_open_and_never_resolves_it`, `test_engine_blockers_coverage::test_a_branch_with_a_pos_outage_is_stale_not_clear` | alert stays open as `monitoring_unavailable`, branch `insufficient_data`, weekly line `alerts_unknown` |
| Partial data (2 tail days missing vs 4) | `test_a_partial_day_is_evaluated_but_four_missing_days_are_not`, `test_a_partial_day_does_not_make_the_window_look_complete` | 2 missing days: still evaluated; 4: not evaluated, never `no_alerts` |
| Data restored | `test_data_restored_re_evaluates_and_the_alert_is_active_again` | `monitoring_unavailable -> active` (`monitoring_restored`) |
| Duplicate result | `test_engine_blockers_envelope::test_a_duplicate_result_is_answered_and_stored_once` | answered, stored once |
| Out-of-order result | `test_an_older_result_never_replaces_a_newer_one` | 409 `older_result`; an earlier data day loses even with a later version |
| Two tenants, same branch id and alert id | `test_two_tenants_with_the_same_branch_id_never_cross`, `test_the_lifecycle_never_reads_another_tenants_history` | separate documents, orders and idempotency keys; another tenant's history is not read |
| forecast_drift not evaluated / POS vs ERP missing / an input engine failed | `test_engine_blockers_coverage` (7 tests) | never `no_alerts`, never `steady` |

## 4. Before / after: the audit's demo run of all engines (same script, same mock tenant, same window 2023-01-01..2023-06-30)

| Check | Before (2e68019) | After (dc6a045) |
|---|---|---|
| Engine statuses (22 engines) | 15 completed, 7 skipped | identical |
| Alerts `types_evaluated` / not evaluated | 5 listed, `forecast_drift` silently absent | 5 listed + `types_not_evaluated: forecast_drift (not_scored)`; every branch `partial` |
| Weekly summary lines, every branch and network | `no_alerts` | `alerts_partial` (alerts_status `partial`), `completeness: partial` |
| Strategic assessment headline, every scope | `steady` (POS vs ERP missing, drift not checked) | `partial`; `inputs_missing: [alerts, reconciliation]`; `sources_missing: reconciliation (skipped)` |
| Price elasticity | 2 suggestions, Expected Impact 147.17 | 0 suggestions, `expected_impact: off`; the 3 estimates are still published |
| Strategic price-suggestion line | present (both scopes' lines) | none |
| Forecast screen rows | 3 branches + network, no status | same rows, each with `status: available` (an excluded branch would show its own row) |
| Envelope | `data_as_of` on 2 results, no `contract_version` on metrics, `period` null on metrics/forecast, insights without envelope | every result: `data_as_of`, `contract_version`, `result_version`, `period`, `inputs`, `coverage` |
| Supplier summary | 63 items, 0 comparable | same, plus `stale_prices: 48` (the demo's prices are older than 90 days) |

## 5. Verification

Run on the final code commit `0736ef1` (Python 3.12, Darwin arm64, venv of the main worktree, `datasets/coffee_chain` present):

| Check | Command | Result |
|---|---|---|
| Full suite with coverage | `pytest -o addopts="" -rs -p no:cacheprovider --cov=app --cov=contracts --cov=clients --cov=data --cov=engines --cov=connect --cov=agent --cov-fail-under=90` | **1085 passed, 0 failed, 22 skipped** (Rossmann/Kaggle files absent), 0 errors, 879.9 s; coverage **96.53%** (gate 90%) |
| Ruff | `ruff check .` and `ruff format --check .` | clean; 290 files formatted |
| Mypy | `mypy` (project config) | no issues in 140 source files |
| Contract export | `python -m scripts.export_contracts` | no diff after the run |
| Demo run of all 22 engines | audit script, same tenant and window | section 4 |

History of the gate, for honesty: an earlier full run on the same code (before the last commit) reported 1071 passed, 0 failed, 22 skipped and
**14 errors**, all in `tests/test_forecast_screen.py` setup: my new rows test imported that module's fixture, so two modules popped the same
cached table (`multi_pos.load_tables` is `lru_cache`d). Fixed by copying the dict (commit after P1-2); the run above is the corrected one.
An intermediate run on an earlier commit (P0-1 to P1-1 only) had 4 failures that are not code failures: three need a git checkout and one
reads `.github/workflows/ai.yml`, which that scratch copy did not have; they pass in the worktree.

## 6. .NET handoffs (not code in this repository)

1. **Monotonic publishing (C-055, MUST).** Store a result for `(tenant_id, kind, target)` only if `(run.data_as_of, run.result_version)`
   is not older than the stored one; refuse otherwise with 409 `{"error": "older_result"}`. Keep the C-022 scope for idempotency.
2. **Alerts (C-052, C-054, MUST).** Never resolve an alert because it is absent from a run. Resolve only what is in
   `resolved_items` (or `state = resolved`). Show `monitoring_unavailable` as "open, not checked since <last_seen>". Use `branch_coverage`
   to show "not checked" instead of "no alerts". `notify` fires once per `alert_id`.
3. **Weekly summary and strategic assessment (C-052).** Show `completeness`, `sources_missing`, `alerts_status`, `inputs_missing`; a
   `partial` headline is "not enough information for a conclusion", never green.
4. **Expected Impact (C-053).** Hide it unless the document says `expected_impact.status = on`; a per-tenant switch that sets
   `BE_EXPECTED_IMPACT` for that tenant is .NET's; when shown, show the label, currency, period and assumptions beside it.
5. **Forecast screen (C-056).** Render `excluded`, `not_forecast` and `short_history` rows with their reasons; never total a network from them.
6. **Root cause (C-057).** Label `evidence_strength` as such, not as likelihood.
7. **Supplier prices (C-058).** Serve pack size, VAT flag, currency, minimum order, lead time and payment terms per price; until then
   show "lowest unit price", not "best supplier"; show stale prices as stale.
8. **Text (C-059).** Render every `name`, `category`, `key` and `data_sources` value as text, never HTML.
9. **Unchanged from the audit:** filter every document by the user's branches (network totals leak other branches' sums), hide staffing
   suggestions until labour data exists, show the last result's age and the run report for failed / no-data / stale states.
10. **For the forecast owner (files not touched here):** `engines/forecast/engine.py` still declares `depends_on = ("metrics",)`, the one
    edge nothing reads (move it to `optional_deps`); the benchmark engine key fingerprints `engines/base.py` and `contracts/`, which this
    branch changed, so cached benchmark keys change after a merge.

## 7. Merge notes

Expect additive conflicts in `docs/dotnet/CONTRACTS_CHANGELOG.md` and `contracts.schema.json` (regenerate). The forecast branch's
Insights envelope (C-023) and this branch's stamp both touch `connect/insight_builder.py` and `contracts/results.py`: keep C-023's
`InsightsResult` and drop the stamp's fallback `run` block for insights (the stamp only fills a missing `run`). The assistant branch's
fake .NET (`mock_dotnet/main.py`) has a different idempotency implementation; its 409 on a different payload and this branch's 409 on an
older result are separate checks and both belong in the merged mock.

## 8. Not done in this task (still open from the audit)

P1-7 menu classes without a cost-coverage or minimum-days gate; P1-8 staffing needs a labour-days minimum (the owner's matrix hides
staffing, which is a .NET switch on `staffing.status`); P1-10 POS vs ERP grace days for not-yet-posted days; P1-11 one calendar source
after the moon-sighting overrides merge; all P2 items. Without them menu engineering stays "limited by cost quality" and peak hours
"demand analytics only", as in the owner's matrix.

## 9. Revised launch matrix (owner's target, with what this branch changed)

| Engine | Ships as | Status after these fixes |
|---|---|---|
| Alerts | **Full** | P0-3 and coverage done; .NET must follow handoff 2 |
| Forecast screen | **Full** | a row for every branch done; freshness is `as_of` / `data_until` on every scope |
| Root cause | **Limited (hypotheses only)** | evidence strength, evidence on every driver |
| Action plans | **Limited (draft only)** | unchanged: `status` and `label` are `draft` in the type |
| Menu engineering | **Limited (by cost quality)** | `cost_known` / `cost_coverage_pct` published; P1-7 gate still open |
| Weekly summary | **Limited** | P0-1 done |
| Occasion plans | **Limited** | unchanged; calendar-source item (P1-11) open |
| Peak hours | **Demand analytics only (staffing hidden)** | .NET hides `staffing`; P1-8 open |
| Supplier prices | **Experimental (price comparison only)** | lowest unit price, fresh prices, no "best supplier" |
| POS vs ERP | **Hidden until `erp-daily-sales` exists** | skipped, nothing published, without the dataset |
| Price elasticity | **Experimental (Expected Impact hidden)** | flag off by default |
| Strategic assessment | **Limited (no overall score when key inputs are missing)** | headline `partial`; there is no score |

---

# Fixes applied, round 2 (26 Dec 2026, same branch `fix/engines-blockers`): the remaining P1 and P2 items

One commit per item, each with tests that fail without the change (they use a field, function or status that did not exist).

| Item | Commit subject | What changed | Contract | Tests |
|---|---|---|---|---|
| P1-7 menu classes | "P1-7: no menu class at low cost coverage or for a new item" | A scope with under 80% of net sales costed shows no class at all (`classes_withheld`); an item that sold on fewer than 14 days of the window has none (`new_item`); `class_reason` and `days_sold` say why. Demo: branch 3 went from 26 "puzzles" to 2 (24 items sold on fewer than 14 days are unclassified). | C-060 | `test_menu_engineering::test_low_cost_coverage_gives_no_class`, `::test_new_item_gets_no_class` |
| P1-8 staffing | "P1-8: no staffing suggestion on fewer than 14 days of labour data" | `staffing.status` is `no_labour_data` unless labour exists on at least 14 trading days of the window; `labour_days` / `min_labour_days` published. | C-061 | `test_peak_hours::test_too_few_labour_days_give_no_staffing_suggestion` |
| P1-10 POS vs ERP | "P1-10: POS vs ERP gives the newest days grace" | A differing or missing day within `GRACE_DAYS` (2, `BE_RECON_GRACE_DAYS`) of the last day is `pending`: no hypotheses, not open, not compared. | C-062 | `test_reconciliation::test_the_newest_days_the_erp_has_not_posted_are_pending_not_discrepancies` |
| P1-11 calendar source | "P1-11: one calendar function for occasions and anomaly" | `data/occasions.calendar_for` is the one place the engines build the calendar; occasions and anomaly read it; a guard test fails if another engine module calls `build_calendar`. | C-063 (no schema change) | `tests/test_engine_calendar_source.py` (3 tests) |
| P2-1 volume floor | "P2-1: no sales signal for a branch under 10 orders" | A branch with a median trading day under 10 orders gets no sales signal and the alerts say `insufficient_data` for its sales types (never "no alerts"). | none | `test_anomaly::test_a_tiny_branch_gets_no_sales_signal_and_the_alerts_say_unchecked` |
| P2-2 Arabic wording | done in P1-2 (589134c) | "بسبب" removed from the root-cause texts; a test scans every root-cause and action text for causal or certain wording in both languages. | C-057 | `test_engine_blockers_p12` |
| P2-3 action baseline | "P2-3: action plan checks carry their baseline value and period" | `ActionCheck.baseline_value` / `baseline_period`, separate from `target`. | C-064 | `test_action_plans::test_the_baseline_value_and_period_are_their_own_fields` |
| P2-4 rounding | "P2-4: one rounding function" | `engines/rounding.py` (`r`, `MONEY_DP`, `PCT_DP`, `UNIT_COST_DP`); the six private copies are gone; infinity is published as null. | none | `tests/test_engine_rounding.py` |
| P2-5 multiple testing | "P2-5: price elasticity controls the false discovery rate" | Benjamini-Hochberg across every product tested; an estimate is kept only when `q_value <= 0.05`, else `reason = multiple_testing`. | C-065 | `test_price_elasticity` (3 new tests) |
| P2-6 `plan(only=)` | "P2-6: running one engine alone also runs its optional inputs" | `plan(only=["alerts"])` includes anomaly, product performance, forecast and metrics, never consumers. | none | `test_orchestrator::test_running_one_engine_also_runs_its_optional_inputs` |
| P2-7 master cost | "P2-7: menu items say whether their cost is a recipe or today's master cost" | `MenuItem.cost_basis` (`recipe`, `current_master_cost`, `mixed`) and `MenuScope.master_cost_sales_pct`; the master cost itself stays undated (needs .NET, below). | C-066 | `test_menu_engineering::test_the_cost_basis_says_recipe_or_todays_master_cost` |

P1-4, P1-5, P1-6, P1-9, P1-12 and P2-2 were fixed in round 1; P1-1, P1-2, P1-3, P1-13 and P0-1 to P0-3 as listed above.

## Deferred, needs owner / .NET (not built, by rule)

| Item | Why it is not done here | What is needed |
|---|---|---|
| Dated product costs (rest of P2-7) | The product list's `unit_cost` has no date; the AI can only label it (`current_master_cost`). | .NET serves a `product-costs` dataset with `effective_from` (C-066 handoff); then the marts cost past days at that day's cost. |
| Calendar in the forecast package | `engines/forecast/calendar_features.py` builds its own calendar (forecast-owned). | After the merge, make it call `data.occasions.calendar_for` and apply the configurable overrides (C-028) in that one function. |
| `metrics` edge of the forecast engine | `engines/forecast/engine.py` is forecast-owned. | Move `depends_on = ("metrics",)` to `optional_deps` (one line). |
| Supplier terms (rest of P1-9) | Pack size, VAT, minimum order, lead time and payment terms are not in `item-prices`. | .NET serves them (C-058 handoff). |
| Staffing visibility, POS vs ERP dataset, per-tenant Expected Impact switch | UI / data decisions. | See handoffs 4, 7 and the launch matrix. |

## Revised launch matrix after round 2

| Engine | Ships as | Change in round 2 |
|---|---|---|
| Alerts | Full | tiny branches are `insufficient_data`, never "no alerts" |
| Forecast screen | Full | unchanged |
| Root cause | Limited (hypotheses only) | unchanged |
| Action plans | Limited (draft only) | baseline value and period |
| Menu engineering | Limited (by cost quality) | gates in the engine now: no class below 80% cost coverage or 14 days; cost basis labelled |
| Weekly summary | Limited | unchanged |
| Occasion plans | Limited | one calendar source with anomaly |
| Peak hours | Demand analytics; staffing now also gated by 14 labour days in the engine | `staffing.status` |
| Supplier prices | Experimental (price comparison only) | unchanged |
| POS vs ERP | Hidden until `erp-daily-sales` exists | then Limited, with 2 grace days |
| Price elasticity | Experimental (Expected Impact hidden) | multiple-testing control |
| Strategic assessment | Limited | unchanged |

## Verification, round 2

Run on code commit `4f5a077` (Python 3.12, Darwin arm64): full suite with coverage (same command as the CI workflow) **1115 passed, 0 failed, 22 skipped** (Rossmann/Kaggle files absent), 0 errors, 847.7 s, coverage **96.57%** (gate 90%); `ruff check` and `ruff format --check` clean (293 files); `mypy` no issues in 141 files; contract export: no diff. Demo run of all 22 engines (same script and tenant): same engine statuses as after round 1 (15 completed, 7 skipped); menu engineering branch 3: 26 items unclassified (`new_item`) instead of 0, classes 21 star / 26 plowhorse / 2 puzzle / 4 dog instead of 21 / 27 / 26 / 5; staffing `suggested` for the three branches (28 labour days) and `no_labour_data` for the network; price elasticity 3 estimated, 3 tested, 0 demoted by the false-discovery control; alerts, weekly summary and strategic assessment unchanged (`partial`).
