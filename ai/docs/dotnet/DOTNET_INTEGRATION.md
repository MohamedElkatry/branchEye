# Branch Eye AI — .NET backend integration guide

**For:** the .NET backend developer
**Contract version:** `1.0.0` (see `DATA_CONTRACTS.md` and `contracts.schema.json` in this folder)
**Status:** draft for sign-off. Please review it, reply with changes, and we freeze it as v1.0.0.

---

## 0. Summary

The AI service is a **Python (FastAPI) service that sits behind .NET**. It never touches the database, never handles
login, and is never called by the frontend. Everything goes through you:

| You (.NET) own | The AI service owns |
|---|---|
| Database, POS sync, login (JWT), roles, branch permissions | Engines (forecast, anomaly, root cause, inventory...) |
| **Every approved financial metric** (revenue, COGS, profit, food cost %, labour %) | Internal working numbers for the engines only (baselines, deltas, mixes) |
| **Serving data** to the AI service (`/ai/data/*`) | Data quality checks, snapshots |
| **Storing AI results** and serving them to screens (`/ai/results/*`) | Insights and recommendations |
| **Tool endpoints** for the assistant (`/ai/tools/*`), checked with the *user's* token | The assistant agent (LLM tool calling) |
| Chat gateway for the frontend (`/assistant/chat`), approvals, audit log | |
| The scheduler that triggers nightly runs | |

**Metric ownership:** .NET is the only source of every official financial figure. The AI reads them from
`GET /ai/data/metrics` (§3.5, proposed) and never recalculates them. Full rules: **`METRIC_OWNERSHIP.md`**.

What we need from you, in order of priority:

| # | Part | Needed by | Section |
|---|---|---|---|
| 1 | Sign off the data contracts, incl. tenants and data sources | **1 Jan 2027** | §1, §3, `DATA_CONTRACTS.md` |
| 2 | Data endpoints `/ai/data/*` on staging, tenant-scoped, incl. official metrics `/ai/data/metrics` | 26 Feb 2027 | §3, `METRIC_OWNERSHIP.md` |
| 3 | Results endpoints `/ai/results/*` | 12 Mar 2027 | §4 |
| 4 | Tool endpoints `/ai/tools/*` + draft purchase requests | 2 Apr 2027 | §5 |
| 5 | Chat gateway `/assistant/chat` | 23 Apr 2027 | §6 |
| 6 | Scheduler (per tenant), onboarding of sources, staging end-to-end | 14 May 2027 | §1, §7 |

Until your endpoints exist we develop against a **mock** (`mock_dotnet/`) that implements §3 and §4 exactly as written
here, for two demo tenants. Running the mock is the fastest way to see what we expect (see §9).

---

## 1. Multi-tenant SaaS and several POS systems per client

Branch Eye is a SaaS product: many clients (**tenants**) share one deployment, and one client can run
**several POS systems in different places** (e.g. Foodics in Riyadh and Jeddah, Square in Dubai) plus an ERP
for expenses. The AI side is built for this; these are the rules for .NET:

| Rule | What .NET does |
|---|---|
| **One tenant per request** | Every service token belongs to exactly one tenant. Every request from the AI service carries `X-Tenant-Id`; **reject with 403** if it doesn't match the token's tenant. |
| **Per-run tenant token** | The scheduler sends `tenant_id` and a short-lived `service_token` for that tenant with each run (§7). Never a global "all tenants" token. |
| **Data sources** | Describe every system that feeds a tenant in `capabilities.sources` (`DataSource`: `source_id`, `kind` pos/erp/…, `vendor`, `branch_ids`, `capabilities`, `last_synced_at`, `data_until`). Every branch has a `source_id` (its POS). |
| **Capabilities per source** | A source lists only what IT provides for ITS branches. If Square in Dubai has no waste tracking, Dubai's waste shows as *unknown*, not zero. `available` = the union of all sources. |
| **IDs unique per tenant** | POS systems reuse ids (order `1001` exists in both). **Prefix every id with its source** (`fdx:1001`, `sq:1001`) for orders, lines, products, items. A collision blocks the run. |
| **Same product in two POS** | Send `master_product_id` (and `master_item_id` for items) so "Latte" in Foodics and "Caffe Latte" in Square are compared as one product. Leave empty if it has no counterpart. |
| **Several countries / currencies** | Set `capabilities.reporting_currency` and send **every money field converted to it** (rate of the business day). `branch.currency` stays the local currency, for display. Mixed currencies without a reporting currency block the run. |
| **Local time per branch** | `branch.timezone` and `branch.country` per branch; `business_date` and `time` are local to the branch. |
| **Late syncs** | Fill `DataSource.data_until` (last complete business day). A branch whose data stops early is flagged as late, not shown as a sales drop. |
| **Isolation is tested** | Our test suite proves a token of tenant A cannot read or write tenant B (`tests/test_multitenancy.py`). Please add the same tests on your side. |

Example tenant with three sources (also served by our mock as `demo-multi-pos`, token `multi-pos-token`):

```json
"reporting_currency": "SAR",
"sources": [
  {"source_id": "foodics-ksa", "kind": "pos", "vendor": "foodics", "branch_ids": ["fdx:RUH-01", "fdx:JED-02"],
   "capabilities": ["sales", "orders", "waste", "inventory"], "data_until": "2024-03-28"},
  {"source_id": "square-uae", "kind": "pos", "vendor": "square", "branch_ids": ["sq:DXB-07"],
   "capabilities": ["sales", "orders"], "data_until": "2024-03-26"},
  {"source_id": "odoo-erp", "kind": "erp", "vendor": "odoo", "branch_ids": ["fdx:RUH-01", "fdx:JED-02"],
   "capabilities": ["expenses"]}
]
```

**Onboarding a new client** (for the admin/onboarding flow on your side): create the tenant → connect each
POS/ERP (one `DataSource` each, with a POS adapter or CSV upload) → map branches to sources → map products
to master products where the same product exists in two systems → set reporting currency → first sync →
trigger the first run (§7) and show its `quality_checks` to the client admin.

---

## 2. Security: three credentials

| Credential | Who sends it | To | Used for |
|---|---|---|---|
| **Service token** (`Authorization: Bearer <token>`) | AI service | .NET `/ai/data/*`, `/ai/results/*` | Nightly batch runs. Read all data of one tenant, write results. No user involved. |
| **User JWT** (`Authorization: Bearer <user jwt>`) | AI service, forwarding the user's token | .NET `/ai/tools/*`, `/ai/workflows/*`, `/purchase-requests/drafts` | Assistant tool calls. **You re-check permission and branch scope on every call.** |
| **Internal key** (`X-Internal-Key: <key>`) | .NET | AI service `/internal/*` | Only .NET may call the AI service. Keep the AI service off the public internet. |
| **Tenant header** (`X-Tenant-Id: <tenant>`) | AI service | every .NET call | Must match the tenant of the token, else 403. |

Rules:
- One service token **per tenant**, ideally short-lived and sent with each run. The AI service must never be able
  to read another tenant's data.
- The `UserContext` you send in chat requests (§6) is built **from the JWT on your side**, never from the request body
  the frontend sent. The AI service trusts it for branch scope and permissions.
- Tool endpoints must enforce the branch scope even if the AI service asks for a branch the user cannot see.
  We check too, but you are the final gate.

---

## 3. Part A — data endpoints (priority 1)

### 3.1 Capabilities

`GET /ai/data/capabilities` (service token) tells the AI what this tenant has. Engines whose data is missing are skipped
cleanly instead of producing wrong numbers.

```json
{
  "tenant_id": "demo-coffee-chain",
  "industry": "food_beverage",
  "currency": "USD",
  "reporting_currency": "USD",
  "timezone": "America/New_York",
  "available": ["sales", "orders", "expenses", "labour_hours", "inventory", "suppliers", "purchases", "waste", "bom"],
  "labour_account_codes": ["6100", "6110"],
  "vocabulary": {"product": "menu item", "item": "ingredient"},
  "sources": [
    {"source_id": "maven-pos", "kind": "pos", "vendor": "csv", "branch_ids": ["3", "5", "8"],
     "capabilities": ["sales", "orders", "inventory", "suppliers", "purchases", "waste", "bom"]},
    {"source_id": "coffee-erp", "kind": "erp", "vendor": "csv", "branch_ids": ["3", "5", "8"],
     "capabilities": ["expenses", "labour_hours"]}
  ]
}
```

- `available` lists the capabilities. A client without recipes simply omits `bom`.
- `labour_account_codes` are the expense accounts that count as labour (payroll, payroll taxes).
- `vocabulary` lets the assistant say "menu item" for a café and "SKU" for a pharmacy.
- `sources` and `reporting_currency`: see §1.

### 3.2 Datasets

`GET /ai/data/{dataset}?page=1&page_size=10000&branch_id=&date_from=&date_to=` (service token)

There are 13 datasets: `branches, products, sales-lines, orders, expenses, labour-hours, items, suppliers, item-prices,
purchases, stock-counts, waste, bom`. Every field, its type and whether it is required are listed in **`DATA_CONTRACTS.md`**.

Response (every dataset, same envelope):

```json
{ "items": [ { ...one record... } ], "page": 1, "page_size": 10000, "total": 149116, "next_page": 2 }
```

| Parameter | Rule |
|---|---|
| `page`, `page_size` | 1-based. Accept `page_size` up to 20000. `next_page` is `null` on the last page. |
| Ordering | **Stable** (e.g. by primary key), so paging never skips or repeats rows. |
| `total` | Row count of the whole filtered query. The AI service checks it: if the rows it received do not add up to `total`, or `next_page` does not move forward, the run fails with a 502 instead of computing on partial data. |
| `branch_id` | Optional filter for datasets that have `branch_id`. |
| `date_from`, `date_to` | Optional, inclusive, `YYYY-MM-DD`, applied to the dataset's date column (table below). |

| Dataset | Date column for `date_from` / `date_to` |
|---|---|
| `sales-lines`, `orders`, `labour-hours` | `business_date` |
| `purchases` | `order_date` |
| `stock-counts` | `count_date` |
| `waste` | `waste_date` |
| `item-prices` | `effective_from` |

### 3.3 Data rules (please read; most integration bugs come from these)

1. **IDs are strings** everywhere (`"8"`, not `8`), stable across syncs, and **unique across the whole tenant**
   (prefix them with the source when a tenant has several POS systems, §1).
2. **`business_date` is the branch's trading day in local time.** Decide the cut-off once (e.g. sales until 03:00
   belong to the previous day) and apply it everywhere. `time` is local `HH:MM:SS`. Send dates as `YYYY-MM-DD`; midnight
   with a zone (`2024-03-01T00:00:00Z`) is read as the day as written, and any other time of day in a date **blocks the
   run** (nobody can tell which day was meant). Sales, orders, stock counts, waste and ERP rows dated after tomorrow are
   left out with a warning: a device with a wrong clock.
3. **`net_amount = qty × unit_price − discount`**, per line, in the tenant's `reporting_currency`. Our quality gate **blocks the run**
   if this does not hold for more than 0.5% of lines.
4. **Returns and voids:** send returns as lines with negative `qty` and negative `net_amount` that reference the
   original `order_id` if known. Do not send voided lines. *(Please confirm.)*
5. **A day with no data must be absent, never sent as zeros.** "No sales because the branch was closed" and "the POS
   did not sync" look the same as zero; we flag missing days instead of guessing.
6. **`unit_cost` on products** is required when the client has no recipes (no `bom` capability). The official COGS
   comes from you (§3.5); the engines need `unit_cost` to explain margin per product and to forecast cost.
7. **Recipe (`bom`) units must equal the item's unit** (`kg`, `L`, `pc`). A mismatch blocks the run.
8. **`item-prices`** is the price-list history: one row each time an item's cost changes, with `effective_from`.
   The first row per item is the opening price. Do not send only the current price.
9. **Unknown fields are rejected.** If you need to add a field, tell us first and we bump the contract version.
10. Money: plain decimals in the `reporting_currency`, no currency symbols, at least 2 decimal places of precision.
    A number is a JSON number: text (`"12.50"`) blocks the run.

### 3.4 Data issue to fix at the source

The supplier master for **SUP03 (Five Boroughs Bakehouse)** says `lead_time_days = 0`, but 89% of its scheduled
deliveries arrive the **next day**. Please check how lead time is entered in the supplier master. Wrong lead times
lead to wrong reorder points. (Our quality gate reports this as a warning.)

### 3.5 Official metrics (proposed)

`GET /ai/data/metrics?grain=day|month&date_from=&date_to=&branch_id=&metrics=` returns **your** computed values
for net sales, orders, AOV, COGS, waste cost, food cost %, labour cost, labour %, opex, operating profit and margin.
The AI uses these as the official figures everywhere (engines, insights, assistant) and does not recompute them.
Service token for batch runs, user JWT (branch-scoped) for assistant tools. Fields, example and reference formulas:
**`METRIC_OWNERSHIP.md` §2 and §4**. Status: proposed, added to `DATA_CONTRACTS.md` once signed off.

### 3.6 Branch closures and weekly schedule (contract request, proposed)

The Forecast engine never treats a day without POS data as a closure: that would hide sync gaps. So only what
you **declare** counts as closed. Today nothing is declared, so every day without sales is "missing": not used
for training and not scored. Please add:

**1. Closure dates:** `GET /ai/data/branch-closures?date_from=&date_to=&branch_id=` (service token), one row
per branch and date:

| Field | Type | Notes |
|---|---|---|
| `branch_id` | string | |
| `date` | date (YYYY-MM-DD) | local business day |
| `kind` | `holiday` \| `planned` \| `unplanned` | |
| `reason` | string \| null | free text, e.g. "Eid al-Fitr" |
| `declared_on` | date \| null | when the closure was recorded. Lets backtests use only what was known at the time; null = known from its own date |

Future dates are welcome: the forecast predicts 0 for a declared closure (`method: declared_closure`).

**2. Weekly schedule:** on `Branch`, add `closed_weekdays: list[int]` (0 = Monday), e.g. `[4]` for a branch
closed on Fridays. Keep `opens`/`closes`: declared hours are required before a day with no sales can count as a
genuine zero, or a short trading day as partial.

**3. `DataSource.data_until`:** please fill it for every POS source: the last business day whose data is
complete for **every branch of that source**. Only then can a day with no sales be confirmed as a real zero, and
a silent branch be excluded as stale. Without it the engine only flags the branch (`quality_status: stale`).
Sales after it are treated as a partial day. If one branch can lag behind the others, set `data_until` to the
oldest branch's day (or tell us, and we will request it per branch).

**Compatibility of `ForecastResult`** (`contract_version: forecast.v1`):
- New optional fields and new enum values may be added within v1, so ignore unknown fields and accept unknown
  enum values (for example a new `method`).
- Enum-like fields are typed `string` in `contracts.schema.json`, with the current values in
  `x-known-values`. Map them to `string` (or to an enum with an "unknown" fallback), not to a closed C# enum.
- Removing or renaming a field, or changing a type or unit, comes as `forecast.v2`.
- All money is in `ForecastResult.currency`.

Status: proposed. The engine already accepts closures (`BranchMeta.closures`, `closed_weekdays`).

### 3.7 Data origin and forecast labels (contract request, proposed)

Please add `data_origin` to `GET /ai/data/capabilities`: `"production"`, `"demo"` or `"synthetic"`. The
Forecast engine copies it into `ForecastResult.data_origin` and sets `validation_label`:

| `data_origin` | `validation_label` |
|---|---|
| `demo`, `synthetic` | `DEMO DATA — NOT PRODUCTION VALIDATED` |
| missing or unknown | `DATA ORIGIN UNKNOWN — NOT PRODUCTION VALIDATED` |
| `production` | `NOT PRODUCTION VALIDATED` |

`production_validated` is always `false`: validation needs live forecasts compared with real sales over time,
which the engine cannot do by itself. **Show `validation_label` next to any forecast number on screen.**

Reproducibility fields in `ForecastResult` (store them with the result):
- `provenance.config_hash`: every rule and threshold used. Same hash means same rules.
- `provenance.libraries`: numeric library versions.
- `output_hash`: sha256 of `branches` + `points`. The same snapshot, `config_hash` and libraries give the same
  `output_hash`.
- Per branch: `model`, `model_version`, `training_cutoff`, `training_data_hash`, `backtests`, `selection`,
  `intervals`.

The engine publishes with `POST /ai/results/forecasts` (service token). The forecast is deterministic and
involves no LLM. With `BE_FORECAST_TARGETS=net_sales,orders,aov` (C-002) one run posts one `ForecastResult` per
target (same `run.run_id`, told apart by `target`); with `BE_FORECAST_ACCURACY=1` it reads its past forecasts back
through `GET /ai/results/forecasts?target=&branch_id=&issued_from=&issued_to=` (C-006) and posts a
`ForecastAccuracyResult` to `POST /ai/results/forecast-accuracy` (C-005). Exact changes: CONTRACTS_CHANGELOG.md.

---

## 4. Part B — results endpoints (priority 2)

The AI service writes its outputs here after each run. Screens and the assistant read them from you, so dashboards stay
fast and you keep control of who sees what.

`POST /ai/results/{kind}` (service token): body is a JSON document. `GET /ai/results/{kind}` (user token for screens
and the assistant, service token for internal use).

| `kind` | Produced by | Shown on |
|---|---|---|
| `metrics` | Metrics engine | **Not shown on dashboards.** Engine working numbers only (baselines, deltas, mixes). Official KPIs come from you (§3.5). Open question: remove it, or rename to `engine-features` (`METRIC_OWNERSHIP.md` §7). |
| `forecasts` | Forecast engine | Forecast screen, labour and inventory screens (one result per `target`, C-002) |
| `forecast-accuracy` | Forecast engine (C-005) | Forecast screen: accuracy to date, drift alerts |
| `forecast-screen` | Forecast screen engine (`ForecastScreenResult`, C-041) | Forecast screen: cards, 14-day table, Planning Notes, error card |
| `alerts` | Alerts engine (`AlertsResult`, C-040) | Overview, Alerts list, Alert details, notification bell |
| `root-causes` | Root cause engine (`RootCausesResult`, C-042) | Alert details: AI Root-Cause Analysis (hypotheses with evidence) |
| `action-plans` | Action plan engine (`ActionPlansResult`, C-043) | Alert details: Recommended Action Plan (drafts with checks) |
| `menu-engineering` | Menu engineering engine (`MenuEngineeringResult`, C-044) | Menu Engineering: KPI cards, matrix, item table |
| `weekly-summaries` | Weekly summary engine (`WeeklySummaryResult`, C-045) | Weekly digest per branch and tenant (email, push, Overview) |
| `occasion-plans` | Occasion plan engine (C-046) | Ramadan, Eid and Saudi occasion planning notes per branch |
| `peak-hours` | Peak hours engine (C-047) | Peak Hours: KPIs, heatmap, hourly bars, branch comparison, staffing suggestion |
| `supplier-prices` | Supplier price engine (C-048) | Suppliers & Prices: same item across suppliers and over time |
| `reconciliation` | Reconciliation engine (C-049, needs `erp-daily-sales`) | Reconciliation: POS vs ERP per day with probable causes |
| `price-elasticity` | Price elasticity engine (C-050) | Insights Expected Impact, Menu Engineering price suggestions |
| `strategic-assessments` | Strategic assessment engine (C-051) | AI Strategic Assessment per branch |
| `products` | Product performance | Menu / product matrix |
| `patterns` | Patterns engine (`PatternsResult`, C-067, **off by default**) | Sales patterns: weekdays, day parts, channels, product mix, past Ramadan/Eid |
| `inventory` | Inventory engine (`InventoryResult`, C-068, **off by default**) | Stock, days of cover, reorder suggestions |
| `item-demand` | Recipe/BOM engine (`RecipeBomResult`, C-069, **off by default**) | Ingredient demand for the next 7 days, waste risk |
| `waste` | Inventory / anomaly | Waste screen |
| `labour` | Labour engine (`LabourResult`, C-070, **off by default**) | Staff needed per hour vs usual staffing (a suggestion, not a roster) |
| `recommendations` | Recommendations engine (`RecommendationsResult`, C-071, **off by default**) | Ranked action cards (drafts) |
| `insights` | Insight builder | Insights screen |

### 4.1 Data the five newly built engines need (C-067 to C-071)

The engines are built and tested against the contracts with synthetic data, and **off by default** (`BE_PATTERNS`,
`BE_INVENTORY`, `BE_RECIPE_BOM`, `BE_LABOUR`, `BE_RECOMMENDATIONS`, each `"1"` to turn on). Before one is turned on
for a tenant, .NET must store its result kind (table above) and send the data below. Field lists: `DATA_CONTRACTS.md`.

| Engine | Needs from .NET today | Needs that .NET does not send yet |
|---|---|---|
| patterns | `sales-lines`, `branches` (with `country` for the Ramadan/Eid reading), `orders.channel` (optional) | nothing |
| recommendations | nothing new: it reads this run's results | the `recommendations` result kind |
| inventory | `sales-lines` | `items` (`unit`, `shelf_life_days`, `supplier_id`), `suppliers.lead_time_days`, `stock-counts` (`count_date`, `counted_qty`, at least one count per branch-item), `purchases` (`order_date`, `delivery_date`, `qty`: open orders count as on order), `waste` (`waste_date`, `qty`), `bom` (`product_id`, `item_id`, `qty_per_unit`); capabilities `inventory`, `bom` |
| recipe_bom | `sales-lines`, the forecast | `bom`, `items`, `item-prices` (or `items.base_unit_cost`), `stock-counts` (for the waste risk); capability `bom` |
| labour | `sales-lines`, the forecast (the `orders` target when published) | `labour-hours` (`business_date`, `hour`, `staff_on_shift`, `labour_hours`) for at least 14 of the last 56 final days per branch; capability `labour_hours` |

Rules the engines keep: a branch-item never counted is `no_count` (stock unknown, never zero), and so is one whose sales
are missing for too many days since the count; a supplier without a lead time gets 2 days and the item says
`lead_time_assumed`; fewer than 14 labour days is `no_labour_data`. Nothing is ordered or rostered by the AI: every
quantity is a suggestion a person confirms in .NET.

Every document carries a **run envelope** (`EngineRun` in `DATA_CONTRACTS.md`):
`run_id, tenant_id, engine_name, engine_version, input_snapshot_id, status, warnings, created_at`.
Keep it: it is how any number on a screen is traced back to the data and code that produced it.

Storage rules:
- **Store the latest completed run per `kind` per tenant as "current"**, and keep older runs for history/audit.
- Insights and signals have **deterministic ids** (`insight_id`, `signal_id`): re-running on new data produces the
  same id for the same finding. **Upsert by (`tenant_id`, id)**; do not create duplicates. The tenant is part of
  both ids, and every insight carries its `tenant_id`; the `insights` document is `InsightsResult`
  (`{"run": EngineRun, "items": [...]}`, C-023).
- Insight text is not stored. An insight has a `title_key` (an i18n key) and `params` (numbers). The frontend renders
  Arabic or English from the key, so numbers are never re-typed by hand or by the LLM.
  - **Ids in params are shown as names:** `branch_id` and `product_id` in `params` are ids; the screen shows the
    branch's and the product's name in their place (from your branch and product lists), never the raw id.
  - **Codes in params are shown as labels:** a menu class (`menu_class`, `from_class`, `to_class`: `star`,
    `plowhorse`, `puzzle`, `dog`) is shown with the label key `menu_class.<code>` in the user's language. The Arabic
    and English texts of every key are in `ai/connect/i18n.py`.
- `GET` must support `branch_id` and period filters, and **must only return branches the caller may see**.
- Users will be able to *apply* or *dismiss* an insight. Please store that feedback (`insight_id, user_id, action,
  reason, timestamp`) and expose it at `GET /ai/data/insight-feedback` (we will add it to the contract in Phase 3).

Response to POST: `{"stored": true, "kind": "<kind>", "count": <n>}`.

---

## 5. Part C — assistant tools (priority 3)

The assistant answers questions by calling **your** endpoints with the **user's JWT**. You check permissions and branch
scope on every call. This is the main protection against one branch manager seeing another branch's data.

| Tool | Method + endpoint | Permission | Arguments |
|---|---|---|---|
| `get_kpis` | `GET /ai/tools/kpis` | `analytics.read` | `period`*, `branch_id` |
| `compare_periods` | `GET /ai/tools/kpis/compare` | `analytics.read` | `period`*, `compare_to`*, `branch_id` |
| `get_branch_ranking` | `GET /ai/tools/branches/ranking` | `analytics.read` | `metric`*, `period`* |
| `get_sales_breakdown` | `GET /ai/tools/sales/breakdown` | `analytics.read` | `by`* (product, category, hour, weekday, channel), `period`*, `branch_id`, `top` (≤ 50) |
| `get_forecast` | `GET /ai/results/forecasts` | `forecast.read` | `branch_id`, `horizon_days` (≤ 28) |
| `get_alerts` | `GET /ai/results/alerts` | `alerts.read` | `branch_id`, `severity` |
| `get_root_causes` | `GET /ai/results/root-causes` | `analytics.read` | `metric`*, `period`*, `branch_id`, `compare_to` |
| `get_product_matrix` | `GET /ai/results/products` | `products.read` | `branch_id`, `period` |
| `get_inventory_status` | `GET /ai/results/inventory` | `inventory.read` | `branch_id`, `only_at_risk` |
| `get_waste_summary` | `GET /ai/results/waste` | `inventory.read` | `branch_id`, `period` |
| `get_staffing_plan` | `GET /ai/results/labour` | `labour.read` | `branch_id`, `date` |
| `get_insights` | `GET /ai/results/insights` | `insights.read` | `branch_id`, `kind` |
| `investigate` | `POST /ai/workflows/investigate` | `analytics.read` | `branch_id`*, `period`* |
| `create_purchase_request_draft` | `POST /purchase-requests/drafts` | `purchasing.create` | `branch_id`*, `lines`* (`item_id`, `qty`) |

`*` = required. The full JSON schemas are in `agent/tools/catalog.py`.

Rules:
- **`period` grammar:** `today | this_week | last_week | this_month | last_month | YYYY-MM-DD..YYYY-MM-DD`,
  resolved in the branch's timezone.
- If the user did not name a branch, the AI service sends **`branch_ids=3,5,8`** (comma-separated, from the user's
  scope). Return the union, or a per-branch breakdown.
- **KPI tools** (`get_kpis`, `compare_periods`, `get_branch_ranking`) must return **your official metrics**, the same
  numbers as `GET /ai/data/metrics` and your dashboards, with `metric_version`. `compare_periods` returns the
  difference and % change already computed: the LLM never does the arithmetic. Two different formulas for
  "net sales" is the most common way an assistant ends up contradicting the dashboard.
- Keep responses **small** (≤ 50 rows, plain JSON, numbers already rounded). The LLM reads them.
- `investigate`: v1 can simply call the AI service's internal investigate run and return the stored result.
  We will provide that endpoint in Phase 3.
- **`create_purchase_request_draft` must only create a DRAFT.** It is never submitted. The user confirms it in the app.
- Errors: `403` with `{"detail": "permission denied"}` or `{"detail": "branch 8 is outside your scope"}`. The
  assistant shows these to the user politely.
- **Audit log** every tool call: user, tool, arguments, status, timestamp.

---

## 6. Part D — chat gateway (priority 4)

```text
Frontend ──POST /assistant/chat (user JWT)──► .NET
.NET: validate JWT → build UserContext → load last 10 messages of the conversation
.NET ──POST {AI}/internal/chat (X-Internal-Key)──► AI service
AI service ──tool calls with the user's JWT──► .NET /ai/tools/*  (you re-check permissions)
AI service ──ChatResponse──► .NET ──► Frontend
```

Request you send to `POST /internal/chat` (`ChatRequest` in `DATA_CONTRACTS.md`):

```json
{
  "conversation_id": "c-123",
  "message": "ليه الهالك زاد في فرع هيلز كيتشن الشهر ده؟",
  "user": {
    "tenant_id": "demo-coffee-chain", "user_id": "u-42", "role": "area_manager",
    "branch_ids": ["5", "8"], "permissions": ["analytics.read", "alerts.read", "inventory.read"],
    "language": "ar", "user_token": "<the user's JWT>"
  },
  "page": {"screen": "branch_dashboard", "branch_id": "8", "period": "this_month"},
  "history": [{"role": "user", "content": "..."}, {"role": "assistant", "content": "..."}]
}
```

- Store conversations on your side (per tenant) and send the last 10 messages as `history`.
- `user.tenant_id` comes from the JWT. Tool calls then carry the user's JWT **and** `X-Tenant-Id`.
- v1 returns a single JSON `ChatResponse`. **Streaming (proposed, C-036)**: `POST /internal/chat/stream` takes the same
  request and sends `progress` events, then one `answer` event with the same JSON. Relay it as it is, unbuffered.
- Drafts: we call `POST /purchase-requests/drafts` at most once per message, only when that message asks for it, with an
  `Idempotency-Key` header (C-033, proposed). Return the same draft for the same key, and always a `draft_id`.
- Timeout: allow up to 60 s per chat turn.

---

## 7. Part E — scheduler (priority 5)

Once per tenant, after that tenant's nightly sync (or at a fixed local time, e.g. 02:00 in the tenant's
timezone), **start a run, then poll it** (asynchronous since C-024: a large tenant's run takes far longer than an
HTTP request should stay open; 192 branches took over 90 minutes on the reference machine):

```http
POST {AI}/internal/runs
X-Internal-Key: <key>
Content-Type: application/json

{"tenant_id": "demo-multi-pos", "service_token": "<token for this tenant, valid for the whole run>",
 "engines": null, "publish": true}
```

`engines: null` runs everything the tenant has data for. The answer comes at once:

```http
HTTP/1.1 202 Accepted
Location: /internal/runs/run_3f2a9c1e5b7d?tenant_id=demo-multi-pos

{"run_id": "run_3f2a9c1e5b7d", "tenant_id": "demo-multi-pos", "status": "queued", "runs_ahead": 0,
 "status_url": "/internal/runs/run_3f2a9c1e5b7d?tenant_id=demo-multi-pos", "accepted_at": "...", ...}
```

Errors answered at once (nothing was fetched): `400` invalid tenant id or unknown engine, `409` a run for this
tenant is already queued or running, `429` this container already has 50 runs waiting (`Retry-After: 600`; send the
run later or to another container, C-026), and, **pending your confirmation (C-001 part 3)**, `503` the AI deployment is
missing packages (retry later and alert us).

Then poll `GET {AI}/internal/runs/{run_id}?tenant_id=<tenant>` (same `X-Internal-Key`), e.g. every 30 seconds:

| `status` | Meaning | What to do |
|---|---|---|
| `queued` | waiting for the run before it (one run at a time per AI container) | keep polling |
| `running` | fetching the snapshot, running the engines, publishing the results | keep polling |
| `finished` | done: `result` holds the run report: `tenant_id`, `run_id`, `snapshot_id`, engine `status` (completed / skipped / failed), `outcome` (completed / partial / failed / no_forecast, `CONTRACTS_CHANGELOG.md` C-001, C-025), `quality_errors`, `quality_warnings`, `quality_checks`, `warnings` | read the report |
| `failed` | the run could not complete: `error` = `{code, http_status, detail}`: `dotnet_error` (502: you refused the token or failed to answer), `tenant_mismatch` (409: your data named another tenant), `internal_error` (500: see our log for the run id) | alert us; retry the next night, or once now for `dotnet_error` |

`404` means the container does not know the run: it was restarted (runs live in its memory) or the run is long
forgotten (the last 500 ended runs are kept). Start the run again. A `404` also answers a `run_id` of another
tenant. The `run_id` is the one in every result the run publishes (`run.run_id`).

Please:
- log the final state and **alert us if `outcome` is not `completed`** (an engine failed, the quality gate blocked
  the run, or a tenant with sales got no forecast: `no_forecast`) **or the run `failed`**;
- show `quality_warnings` to tenant admins (e.g. "SUP03 lead time differs from the supplier master");
- read a failure in `warnings`, `quality_errors` or a branch's `reasons` by its code (`DATA_CHECK_FAILED: ValueError`,
  C-029): the exception's message and traceback are in our log only, under the run id. Show these texts to
  operators or tenant admins, never in a chat answer;
- give the run time: poll for up to **3 hours** before treating it as lost (192 branches took over 90 minutes),
  and issue a `service_token` that stays valid for that long (the run reads your data at its start and publishes
  results as each engine finishes);
- one AI container runs **one run at a time** (C-026: a forecast run already uses every core); other tenants' runs
  queue behind it, at most 50 waiting (`BE_MAX_QUEUED_RUNS`). With many tenants, add containers and send each tenant
  to one of them, or move to a job queue. Run the image as built: one process per container (`--workers 1`).

---

## 8. Conventions

- JSON, UTF-8, `snake_case` field names exactly as in the contracts.
- Send `X-Contract-Version: 1.0.0` on data responses. We will refuse a major version we don't know.
- Errors: standard HTTP status codes plus `{"detail": "..."}`.
- Health: `GET /health` on your side and `GET /internal/health` on ours. Ours answers `200 {"status": "ok"}` when ready
  and `503 {"status": "not_ready", "missing": {...}, "errors": {...}}` when an engine's packages are missing or cannot
  load (C-001), or the moon-sighting overrides file is missing or invalid (`errors.calendar_overrides`, C-028):
  treat 503 as unhealthy.

---

## 9. How to test against our side

```bash
cd brancheye-ai
python -m venv .venv && source .venv/bin/activate && pip install -e ".[dev]"
uvicorn mock_dotnet.main:app --port 8001      # our mock of YOUR API: compare its responses with yours
open http://localhost:8001/docs
```

When your staging data endpoints are ready, point our service at them and run the end-to-end check:

```bash
BE_DOTNET_BASE_URL=https://your-staging BE_DOTNET_SERVICE_TOKEN=... python -m scripts.run_metrics
```

It pulls every dataset, runs the quality gate (16 business checks) and the engines, and prints the result.

**Acceptance checklist**
- [ ] Every dataset validates against `contracts.schema.json` (no missing or extra fields).
- [ ] Paging returns every row exactly once; `total` is correct.
- [ ] `run_metrics` quality gate: **no errors**; warnings understood.
- [ ] Monthly net sales per branch match your own finance report.
- [ ] `GET /ai/data/metrics` returns the same values as your dashboards, and KPI tools return the same values again.
- [ ] A user scoped to branch 5 gets `403` when a tool asks for branch 8.
- [ ] A token of tenant A gets `403` with `X-Tenant-Id` of tenant B, on data, results and tools.
- [ ] A tenant with two POS systems has no colliding ids, a `source_id` on every branch, and money in one currency.
- [ ] Results POST then GET returns the same document, filtered by branch scope.

---

## 10. Questions we need answered

1. Which POS / ERP systems do the first clients use (and do they send recipes / BOM)?
2. Business-day cut-off time per tenant (for late-night sales)?
3. How are returns, voids and discounts represented in the POS data?
4. How many months of history can we get per client? **We need at least 25 months of daily history, from February 2025**, so Ramadan 2025 and 2026 are inside: the first client forecasts fall in Ramadan 2027 (CONTRACTS_CHANGELOG, data request under C-002 to C-010). With less, a branch still gets a forecast, but with no Ramadan effect (factor 1), wider intervals and a clear label.
5. Do clients have staff schedules / clock-in data (for `labour-hours`), or only payroll totals?
6. Public holidays and local events: can you provide a per-tenant calendar?
7. Data residency: must data stay in a specific country (e.g. KSA)? This decides which LLM provider we can use.
8. Which POS systems need adapters first (Foodics, Square, Odoo, others)? Who maps products to master products
   during onboarding: the client admin, or your team?
9. How are subscription plans stored, so the AI side knows which features a tenant may use (e.g. assistant on/off)?
