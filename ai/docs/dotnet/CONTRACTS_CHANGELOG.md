# Contracts changelog: AI service ↔ .NET

Every change to an interface the .NET backend uses is recorded here, with its status. The contract is still the **1.0.0 draft** (`DOTNET_INTEGRATION.md`, `DATA_CONTRACTS.md`), so changes are numbered (C-001, …) instead of bumping the version. Versioning starts once 1.0.0 is signed off.

| Status | Meaning |
|---|---|
| approved | agreed on the AI side and in effect |
| **pending .NET confirmation** | built, but off or unused until the .NET developer confirms |

---

## C-001: run outcome, health readiness, and a 503 for runs (16 Dec 2026)

**Why.** The production image once shipped without the forecasting packages. The forecast engine failed on every run, but `GET /internal/health` still answered `200 {"status": "ok"}` and `POST /internal/runs` answered `200`. Nothing outside the per-engine `status` map showed the problem (audit F-01, baseline N-01).

### 1. `POST /internal/runs`: new field `outcome` (approved, additive)

Every 200 response now carries:

```json
{ "...": "...", "status": {"metrics": "completed", "forecast": "failed", "...": "skipped"}, "outcome": "partial" }
```

| `outcome` | When |
|---|---|
| `completed` | no engine failed (some may be `skipped` for missing data; that's normal) |
| `partial` | at least one engine failed and at least one completed |
| `failed` | the data quality gate blocked the run, or no engine completed while at least one failed |

All existing fields are unchanged. **What .NET should do:** alert the AI team when `outcome` is not `completed`. This replaces "alert if any engine is `failed` or quality has errors" in §7 and means the same thing, in one field.

### 2. `GET /internal/health`: 503 when not ready (approved)

| Response | Meaning |
|---|---|
| `200 {"status": "ok"}` | unchanged: ready |
| `503 {"status": "not_ready", "missing": {"forecast": ["lightgbm"]}, "errors": {"lightgbm": "OSError: libgomp.so.1: ..."}}` | **new**: an engine's Python packages are missing or cannot load; the deployment is broken |

`missing` names the engines and packages; `errors` gives the import error per package, for the logs. "Cannot load" counts: on 16 Dec lightgbm was installed in the image but its native library could not load (the system `libgomp1` was missing). **What .NET should do:** treat 503 as unhealthy (stop scheduling runs, alert). The Docker image's own `HEALTHCHECK` uses the same endpoint, so the container shows as unhealthy too.

### 3. `POST /internal/runs`: 503 before any work when not ready (**pending .NET confirmation**)

When an engine that would run lacks its packages, the AI service would answer `503 {"detail": "deployment error: missing packages {...}; the image needs the ml extra"}` before fetching any data from .NET.

- **Built but off:** the setting `BE_REFUSE_RUNS_WHEN_NOT_READY` defaults to `false`.
- **While off:** such a run answers 200 with that engine `failed` (warning `missing package '…'`) and `outcome` not `completed` (part 1).
- **Question for the .NET developer:** can the scheduler handle a 503 from `POST /internal/runs` (treat it as "retry later and alert", not "tenant error")? Once you confirm, we set the default to `true` and mark this part approved.

### Tests
`ai/tests/test_readiness.py` covers all three parts, including "the flag is off by default" and "a refused run makes no call to .NET".

---

## C-002 to C-010: proposed for the forecast work and Phase 1 (logged 16 Dec 2026)

Direction approved by Mohamed on 16 Dec 2026; **every item is pending .NET confirmation** and stays behind its feature flag (or off) until confirmed. Plans: `docs/plans/FORECAST_COMPLETE.md` §8 and `docs/plans/PHASE_1.md`. All forecast items are additive within `forecast.v1` (new optional fields, new open-set enum values), except the two new endpoints in C-005 and C-006.

| ID | Change | Needed by | Status |
|---|---|---|---|
| C-002 | Forecast targets `orders` and `aov` besides `net_sales`. **One `ForecastResult` per target** per run; new `unit` value `count` (orders). AOV is published as forecast `net_sales / orders`; (as built, 20 Dec 2026: no direct AOV forecast is published for comparison). A target the tenant's data can't support is not published, and the run says why | after launch scope | built on the AI side (20 Dec 2026, below), pending .NET implementation |
| C-003 | Optional backtest scores per calendar segment (normal, holiday week, Ramadan, last 10 nights, Eid); V1.1 interval report fields (`coverage_folds`, `rolling_coverage`, `weekday_coverage`); per point `interval_basis` (`calibrated` \| `low_history`) | with the forecast | pending .NET confirmation |
| C-004 | Optional `hourly_points` per target (date, hour, point, basis day class). Only when the tenant's data has receipt times and the day class has the tenant's own history | after launch | pending .NET confirmation |
| C-005 | **New result kind `forecast_accuracy`** (`POST /ai/results/forecast-accuracy`): published forecasts scored against actuals (WAPE, MASE, bias, coverage) per branch, target, horizon bucket, day class and segment; plus a forecast-drift alert signal (i18n key) | **before launch** | built on the AI side (20 Dec 2026, below), pending .NET implementation |
| C-006 | **Read previously published forecasts**: `GET /ai/results/forecasts?branch_id=&issued_from=&issued_to=&target=` returning the stored `ForecastResult` payloads as published. .NET already stores them; the AI service needs to read them back to score them (C-005). The mock implements it first | **before launch** | built on the AI side (20 Dec 2026, below), pending .NET implementation |
| C-007 | Optional `drivers` on forecast points (i18n key + numeric params, e.g. `forecast.driver.ramadan_day {day: 12, effect_pct: -18}`), optional `explanation` on branches; branch status `cold_start`; new `method` and `decision` values; a run-level list of targets and features with `available` or `not available: reason` | with the forecast | pending .NET confirmation |
| C-008 | Calendar inputs: branch `country` and `city` required (overlaps F-08); tenant payday rule (default: the 27th, moved to the previous workday; set per tenant); calendar overrides (moon sighting) delivered by .NET later; in the AI repo file for now. A response field `affected_branches` / `rerun_reason` when an override changes dates inside a published horizon, so .NET can trigger a re-run | with the calendar | pending .NET confirmation |
| C-009 | Metrics (Phase 1, D-P1, D-P3): cost and price **coverage shares** on daily and monthly metrics; gross and operating margins **not published (null, with a reason) when cost coverage is below 95%** of net sales; AI working metrics reconcile with the .NET official metrics within 0.5% of net sales per branch-day and 0.01 pp on margins | Phase 1 | pending .NET confirmation |
| C-010 | Run `outcome` gets a new value **`nothing_to_do`**: no engine failed and none completed (every engine skipped, e.g. no sales capability). Today that reads `completed` (Phase 1, D-P4; follows C-001). Built on the AI side behind `BE_OUTCOME_NOTHING_TO_DO` (off; 21 Dec 2026) | Phase 1 | built, off, pending .NET confirmation |

### Data request to the client (for the first Ramadan at launch)
The first client forecasts fall in **Ramadan 2027** (8 Feb to 8 Mar 2027 by Umm al-Qura, Eid al-Fitr about 9 Mar; corrected 22 Dec 2026, it said 9 Mar). To learn a Ramadan effect from the client's own data, .NET should ask the client for **at least 25 months of daily history, from February 2025**, so Ramadan 2025 (about 1 to 29 Mar 2025) and Ramadan 2026 (about 18 Feb to 19 Mar 2026) are inside. A branch without a past Ramadan still gets a forecast, with a Ramadan factor of 1, a `low_history` (wider) interval and a clear label.

---

## C-011: forecast `failed_folds` meaning clarified; new live reason text (17 Dec 2026, engine 0.7.6)

No schema change. **Pending .NET acknowledgement.**
- `ForecastBacktest.failed_folds` counts origins where the model **failed** (an error fitting or forecasting). An origin where it was **skipped** for too little history is not counted. That was always so for a usable history under the model's minimum, and since 0.7.6 it also applies to too little *regular* history (a weekday first seen inside the window). A model with failed folds is not selected; a skipped one may be.
- When the served model can't fit today's history because of too little regular history, the warning and `selection.reason` say "has too little regular history" instead of "failed". `selection.decision` stays `live_fit_failed`.

---

## C-012: forecast day counts for cleaning flags (17 Dec 2026, engine 0.7.7)

Additive, within `forecast.v1`. **Pending .NET confirmation.**
- `ForecastDayCounts` gets `outlier`, `pre_shift` and `promotion` (integers, default 0): days the step 2b cleaning flagged and left out of training.
- The cleaning is **off by default** (it failed the accuracy bar), so these stay 0 unless `BE_FORECAST_CLEANING=1`.
- The `outlier_dates` comment now says outliers are also excluded from training when cleaning is on.

---

## C-002, C-005, C-006 built on the AI side; .NET adapts to them (20 Dec 2026, engine 0.14.0)

Mohamed, 19 Dec 2026: the .NET backend adapts to what the AI service publishes. All three are **additive** (no field
removed or renamed, `forecast.v1` unchanged) and each is **off by default** in the AI service until .NET serves it, so
nothing changes for .NET until a flag is turned on. Schemas: `contracts.schema.json`, `DATA_CONTRACTS.md` (regenerated).
**Status: built on the AI side, pending .NET implementation.**

### C-002: forecast targets `orders` and `aov` (flag `BE_FORECAST_TARGETS=net_sales,orders,aov`)
- One `ForecastResult` per target per run, each a separate `POST /ai/results/forecasts`, the `net_sales` one first.
  All share `run.run_id`; `target` tells them apart. `target` gets the values `orders` and `aov`; `unit` gets `count`
  (orders). AOV is `money`, in the same reporting `currency`.
- `orders`: the full pipeline on the daily order count (backtest, selection, holdout gate, intervals).
- `aov`: forecast net_sales / forecast orders per branch-day, so the three always agree. `model`
  `net_sales_over_orders`, `evaluation_status` `not_backtested`, no `lower`/`upper` (intervals not accepted, the
  reason says why), no backtests. A day whose orders forecast is 0 (a declared closure) has no AOV point.
- A target the data can't support (no order counts) is not published; the net_sales result's `run.warnings` say why.
- **.NET must:** store forecasts keyed by (`run.run_id`, `target`) instead of `run_id` alone; accept `unit` `count`;
  show orders as a count, AOV as money; not expect intervals on AOV.

### C-005: live accuracy result (flag `BE_FORECAST_ACCURACY=1`)
- New result `ForecastAccuracyResult` (`contract_version` `forecast_accuracy.v1`) to
  **`POST /ai/results/forecast-accuracy`**, once per run after the forecasts: `target`, `as_of`, `published_runs`,
  `scored_days`, `summary` (rows per `branch_id` x `horizon_bucket` x `segment`, each also `all`: `n`, `wape`, `mase`,
  `relative_mase`, `bias_pct`, `coverage`, `interval_rows`; unknown values `null`) and `alerts` (drift alerts:
  `branch_id`, `metric` `relative_mase` | `interval_coverage`, `observed`, `expected`, `i18n_key`, `params`). The
  alerts also go to the signal store as `forecast_drift` signals, as before.
- A failed post of this result is a warning on the run; the forecast is still published.
- **.NET must:** add the endpoint (service token, tenant from the token like every `/ai/results/*`), store the latest
  per tenant and target, and show the label (`validation_label`) with the numbers.

### C-006: read published forecasts back, with filters (needed by C-005)
- **`GET /ai/results/forecasts?target=&branch_id=&issued_from=&issued_to=`**, all filters optional, returning
  `{"items": [<ForecastResult as published>, ...]}` oldest first, for the token's tenant only.
  `target`: that target only. `branch_id`: results that contain the branch (whole payloads, not trimmed).
  `issued_from` / `issued_to`: ISO dates, inclusive, on the day of `run.created_at`.
- The AI service asks for `target=net_sales&issued_from=<snapshot end - 91 days>` and also filters on its side, so
  a store that ignores a filter is still read correctly (only slower). The mock implements exactly this.
- **.NET must:** add the endpoint with these filters and return the payloads unchanged **to the service token**. For a
  user token (screens, the assistant's `get_forecast`), keep the existing rule of §4: return only the branches the
  caller may see, trimming branches and points of other branches out of each payload (the mock does not scope by
  user; it is a stand-in for the service-token read).

---

## C-013 (proposed): a `budgets` dataset, for the "under budget" insight (21 Dec 2026)

**Status: proposed, pending .NET confirmation.** Needed by M5 (budgets, 12 Jan 2027). Nothing changes for .NET today.

- The insight builder has an "under budget" rule (M3): a final month whose net sales are 5% or more under its budget
  becomes a risk insight (`insight.branch_under_budget`). It is **off** (`BE_INSIGHTS_BUDGET`) and reads nothing until
  .NET serves the dataset, because budgets are not in the data contract.
- Proposed: `GET /ai/data/budgets` (capability `budgets`, already in the capability list), one row per branch and
  month: `month` (`YYYY-MM`), `branch_id`, `net_sales_budget` (money, reporting currency). Other budget lines (cost of
  sales, labour) can be added the same way later.
- **Question for the .NET developer:** is one row per branch and month, net sales first, the shape the budget screens
  (M5) will store? Once confirmed, the dataset goes into `contracts/data.py` and the switch can be turned on.

---

## C-014: how insight params are shown (22 Dec 2026)

No schema change (`Insight` is unchanged). **Pending .NET / frontend acknowledgement.** Display rules for the M3
insights (`DOTNET_INTEGRATION.md` §4):
- `branch_id` and `product_id` in `params` are ids: show the branch's and the product's **name** in their place.
- `menu_class`, `from_class` and `to_class` hold a code (`star`, `plowhorse`, `puzzle`, `dog`): show the label of the
  key `menu_class.<code>` in the user's language, never the code.
- The Arabic and English texts of every insight, recommendation and label key are in `ai/connect/i18n.py`;
  recommendations travel as `params.recommendation_key`.

---

## C-015: forecast `day_status` per point (22 Dec 2026, engine 0.15.0, branch `fix/pre-launch-hardening`, not merged)

**Additive, pending .NET confirmation.** `ForecastPoint` gains an optional open-set string `day_status`
(`x-known-values`; map to `string`, accept unknown values). Every point the engine publishes carries it; `null` only
from producers older than C-015.

| `day_status` | Meaning | How to show it |
|---|---|---|
| `declared_closed` | a closure .NET declared (weekly closed day or closure date); `point` is 0 | closed, not a forecast |
| `suspected_closure` | a weekday empty in most recent weeks that nobody declared closed; `point` is the model's number | not a reliable demand figure: show it as doubtful and leave it out of weekly totals until the closing day is declared (or Mohamed decides to publish no number, review decision 5) |
| `expected_open` | declared opening hours, no closure | a normal forecast day |
| `schedule_unknown` | no declared opening hours | a forecast day; nothing is known about the schedule |

Also: a declared closure **date** on a model-served branch now has `method: declared_closure` (it said `model`).
The real fix for `suspected_closure` is the weekly closed day from .NET (DOTNET_INTEGRATION.md §3.6).

**For every consumer of `ForecastResult` (the .NET store, the frontend, and the assistant's `get_forecast` tool on
branch `feat/assistant-agents`):** pass `day_status` through unchanged; never add a `suspected_closure` or
`declared_closed` day into a weekly or monthly demand total; when explaining a forecast, say that a
`suspected_closure` day is not a reliable demand figure. Engine 0.15.0 also changes, without a schema change:
`model_version` (`<model>@0.15.0`), the config hash (new entries, CHANGELOG), and `provenance.sources` for a branch
with several sales sources (each source with its own `data_until`; the branch's `data_until` is the earliest, F10).

---

## C-016 to C-019: proposed with the pre-launch hardening (22 Dec 2026, not merged)

Requests to the .NET developer, each written up as a handoff (problem, fields, semantics, acceptance tests). All
**pending .NET confirmation**; the AI side stays off or reports the data as missing until they exist.

| ID | Change | Handoff | AI side |
|---|---|---|---|
| C-016 | Branch calendar fields: `timezone` (IANA), `jurisdiction` (ISO 3166-2), `business_day_cutoff`, `schedule_version`; new dataset `custom-events` (versioned, `created_at` for point in time). Extends C-008 | `docs/handoff/CALENDAR_FIELDS.md` | Calendar Context Service (`docs/contracts/CALENDAR_CONTEXT.md`) reports missing fields in `coverage.missing` |
| C-017 | Weekly operating schedule (versioned, `effective_from`/`effective_to`, `published_at`) and one-off closures/openings (`declared_on`, `status`). Replaces the §3.6 proposal in `DOTNET_INTEGRATION.md` | `docs/handoff/WEEKLY_CLOSURES.md` | consumer built (`engines/forecast/schedules.py`), behind `BE_FORECAST_WEEKLY_CLOSURES=0` |
| C-018 | Planned promotions dataset (versioned, `published_at`, scope, discount, business dates). The 22 Dec review called it "C-009", which is taken (metrics coverage) | `docs/handoff/PROMOTIONS.md` | consumer built (`engines/forecast/promotions.py`, inputs only), behind `BE_FORECAST_PROMOTIONS=0` |
| C-019 | `reconciliation_status` per branch and business date (`reconciled`, `pending`, `unreliable`, `not_applicable`) from the Foodics reconciliation | `docs/handoff/FOODICS_RECONCILIATION.md` | not built; `unreliable` days will be treated like `partial` |
| C-022 | **`Idempotency-Key` header** on `POST /ai/results/{kind}`: the same key for the same result (sha256 of kind and content). .NET stores the first and answers a repeat without storing it again. Additive and optional (an unknown header is ignored); until .NET honours it the AI retries only failures .NET certainly did not process (never sent, 408, 429, 503), so no result is stored twice | (this entry) | sent on every result POST; the mock honours it |

---

## C-020: forecast provenance `calendar_version` (22 Dec 2026, engine 0.15.0, branch `fix/pre-launch-hardening`, not merged)

**Additive, pending .NET confirmation.** `ForecastProvenance.calendar_version` (string, e.g. `cal-3f2a9c1e5b7d`): a
hash of every calendar table the run used and of the hijridate release (`data.calendar.calendar_version()`). It
changes whenever a calendar row changes (a moon-sighting announcement, a school-holiday table), which can change
forecasts even with `BE_FORECAST_CALENDAR=0` because the pooled model takes calendar inputs. *(Correction, 26 Dec
2026, engine 0.16.0, branch `fix/pre-launch-3`: the pooled model no longer bypasses the flag. With
`BE_FORECAST_CALENDAR=0` a calendar row changes no forecast number, only the points' `calendar_events` /
`calendar_status` (C-027), so `calendar_version` still changes with it.)* Also, without a schema
change: `provenance.libraries` lists `torch`, `chronos-forecasting` and `tirex-2` when the foundation models are on.
**Persistence and matching (.NET):** store each result immutably, record `supersedes_run_id` lineage on the .NET side,
and keep actual revisions; the AI's live accuracy (C-005) scores the forecast originally issued for each branch and
cutoff. Full list of where each provenance item lives: `docs/handoff/FORECAST_PERSISTENCE.md`.

---

## C-021: shadow forecast storage, `forecast_shadow.v1` (24 Dec 2026, proposed; decided by Mohamed on 23 Dec 2026)

**New result, proposed, pending .NET confirmation; nothing is sent until .NET builds it.** Chronos-3 for all branches
is evaluated in shadow before any client sees it (`docs/plans/CHRONOS3_SHADOW_PLAN.md` on `feat/chronos3-shadow`;
promotion criteria frozen 23 Dec). Mohamed decided on 23 Dec that **.NET owns durable shadow storage, in its own
contract and table, isolated from the production forecasts.** The AI computes the shadow forecast in the run
(`engines/forecast_shadow/` on `feat/chronos3-shadow`, off by default, `BE_FORECAST_CHRONOS3_SHADOW=0`) and keeps it
in the run only until this endpoint exists. Full handoff: `docs/handoff/FORECAST_SHADOW.md`.

**Endpoint.** `POST /ai/results/forecast-shadow` (service token, `Idempotency-Key` as C-022), one document per tenant
run, sent after the production `forecasts` result (a shadow failure never delays or blocks it).
`GET /ai/results/forecast-shadow?branch_id=&issued_from=&issued_to=` with the **AI service token only**: never a user
token, never a screen.

**Document (`forecast_shadow.v1`).**

| Field | Type | Meaning |
|---|---|---|
| `contract_version` | string | `forecast_shadow.v1` |
| `tenant_id`, `run_id`, `snapshot_id` | string | the same as the run's production `ForecastResult` (`run.tenant_id`, `run.run_id`, `run.input_snapshot_id`) |
| `issued_at` | UTC timestamp | when the shadow forecast was issued |
| `engine_version`, `config_hash` | string | the production result's `run.engine_version` and `provenance.config_hash` |
| `candidate` | object | `model` (`chronos3`), `model_version` (library version and pinned weights revision), `strategy` (`chronos3_all_eligible`), `cross_learning` (bool) |
| `incumbent` | object | `strategy` (`rule7`, today's production selection), `run_id` (the production result it shadows) |
| `runtime` | object | `budget_s` (600), `hard_timeout_s` (900), `wall_s`, `outcome` (`completed`, `budget_exceeded`, `timeout`, `failed`), `reason` |
| `coverage` | object | counts `eligible`, `scored`, `timed_out`, `failed`, `not_eligible`, and `scored_share` |
| `branches[]` | list | `branch_id`, `status` (`scored`, `timeout`, `failed`, `not_eligible`), `reason`, `training_cutoff`, and when scored `points[]`: `date`, `point`, `quantiles` (level as a string, e.g. `"0.1"`, → value) |

Open-set strings (`outcome`, `status`, `strategy`) follow the contracts' rule: accept unknown values.

**Storage and isolation (.NET):** a separate table (runs and points), never the production forecast table; tenant
isolation like every result; never returned by `GET /ai/results/forecasts`, a dashboard, an export, a notification
or an assistant tool; idempotent on (`tenant_id`, `run_id`) (a second payload for the same run is refused or
versioned, never merged); joined later to finalized actuals by (`tenant_id`, `branch_id`, business date) once the
day is final (C-019); kept at least 13 months. A `timeout` or `failed` branch is a stored result, not an error: the
nightly coverage is part of the evaluation.

**Acceptance tests (.NET):** a stored shadow result never appears in any customer-facing endpoint, export,
notification or assistant tool; another tenant's token cannot read or write it; resending the same (`tenant_id`,
`run_id`) creates no second copy; a shadow failure never changes, delays or blocks the production forecast; shadow
points join finalized actuals by tenant, branch and business date. Wanted before 1 Mar 2027, so the first live days
are kept as issued.

**Note for the shadow branch (not changed here):** its payload builder reads `incumbent.get("run_id")` and
`incumbent.get("engine_version")`, which a `ForecastResult` keeps under `run` (`run.run_id`, `run.engine_version`):
both would be `null`. Fix it there before the first publication.

---

## C-023: insights carry their tenant; the insights result gets the run envelope (24 Dec 2026, branch `fix/pre-launch-2`, not merged)

**Changes a document .NET stores; pending .NET confirmation.** Two changes to `POST /ai/results/insights`:
1. `Insight.tenant_id` (string, required) is new, and the tenant is part of the deterministic `insight_id`. Before,
   the id hashed kind, title, scope and period only, so two tenants with the same finding (branch ids such as `br1`
   repeat across tenants) produced the same id, and an upsert by id that is not also keyed by tenant could overwrite
   one tenant's insight with another's. **Every insight id changes once** when this ships: treat the first run after
   the upgrade as a new set (the previous ids stop being produced; keep their feedback rows as history).
2. The body is now `InsightsResult`: `{"run": EngineRun, "items": [Insight, ...]}` (it was `{"run_id", "items"}`),
   like every other result: `run.tenant_id`, `engine_name` (`insight_builder`), `engine_version`,
   `input_snapshot_id`, `period` (the window analysed), `status`, `warnings`, `created_at`. The AI refuses to build
   a document holding an insight of another tenant than `run.tenant_id`.

**.NET:** reject a POST whose `run.tenant_id` (or any `items[].tenant_id`) is not the token's tenant; upsert by
(`tenant_id`, `insight_id`); store insight feedback (DOTNET_INTEGRATION.md §4) with the tenant. Schema:
`InsightsResult` in `contracts.schema.json` and `DATA_CONTRACTS.md`.

---

## C-024: `/internal/runs` is asynchronous (24 Dec 2026, branch `fix/pre-launch-2`, not merged)

**Changes how .NET's scheduler calls us; pending .NET confirmation.** `POST /internal/runs` (same body) no longer
answers when the run is over: it answers **`202 Accepted`** at once with `run_id`, `status` (`queued`),
`runs_ahead`, `status_url` and a `Location` header, and runs in the background. The run report (the body the
synchronous endpoint returned, unchanged) is read with **`GET /internal/runs/{run_id}?tenant_id=<tenant>`**
(`X-Internal-Key`): `status` `queued` | `running` | `finished` (with `result`) | `failed` (with `error`: `code`,
`http_status`, `detail`). Why: a large tenant's run takes far longer than an HTTP request should stay open (192
branches took over 90 minutes; the guide said "allow up to 10 minutes").

| Before (synchronous) | Now |
|---|---|
| `200` + report | `202` + `run_id`; later `GET` → `finished` + `result` (the same report) |
| `400` invalid tenant | `400` at once (also an unknown engine) |
| `409` run in progress | `409` at once: a run of this tenant is queued or running |
| `409` .NET returned another tenant's data | `GET` → `failed`, `error.code` `tenant_mismatch` (409) |
| `502` .NET refused the token | `GET` → `failed`, `error.code` `dotnet_error` (502) |
| `503` missing packages (flag, C-001) | `503` at once (unchanged) |
| `500` unexpected error | `GET` → `failed`, `error.code` `internal_error` (500, no internal detail) |

Run state lives in the container's memory: after a restart, or for a run of another tenant, `GET` answers `404`;
start the run again. The service token must stay valid for the whole run. Guide: `DOTNET_INTEGRATION.md` §7.

---

## C-025: run outcome `no_forecast` (24 Dec 2026, branch `fix/pre-launch-2`, not merged)

**New value of the run report's `outcome` (C-001); pending .NET confirmation.** `no_forecast`: nothing failed, but
the forecast engine ran (the tenant has sales and its dependencies completed) and produced **no forecast point**,
because no branch has enough recent history; the forecast engine's `status` is `skipped` with that reason in
`warnings.forecast`. Before, this run said `completed`, so a tenant with sales and no forecast raised no alert.
Precedence: `failed` (gate blocked, or nothing completed) and `partial` (a failure or an undelivered result) win
over `no_forecast`; `no_forecast` wins over `nothing_to_do` (C-010). Not reported when the forecast was not asked
for (`engines` without it) or could not run (no sales capability).

**.NET:** treat it like any outcome other than `completed`: log it and alert (DOTNET_INTEGRATION.md §7); show the
tenant admin that the forecast starts once each branch has enough history. Map `outcome` to a string and accept
unknown values.

---

## C-026: one run at a time per AI container; `429` when its queue is full (24 Dec 2026, branch `fix/pre-launch-2`, not merged)

**New status code on `POST /internal/runs`.** Before: the synchronous endpoint ran in FastAPI's thread pool, so runs
of different tenants went side by side in one process, each forecast spreading over every core (`BE_FORECAST_WORKERS=auto`):
CPU and memory oversubscribed, and a large tenant could push the container out of memory. Now every run of a
container goes through one queue and one process-wide slot (`app/runs.py`, `RUN_SLOT`): a second run waits as
`queued`, never runs in parallel. The image starts exactly one uvicorn process (`--workers 1`).

| Case | Answer |
|---|---|
| a run of this tenant already queued or running | `409` (as C-024) |
| `BE_MAX_QUEUED_RUNS` runs (default 50) already waiting in this container | **`429`** with `Retry-After: 600` and `{"detail": "..."}`; nothing is queued |

**.NET:** treat `429` as "try later or another container": retry after `Retry-After`, alert if it repeats. Do not
run several replicas of the image behind one URL without sending each tenant to the same replica (the run lives in
the memory of the container that accepted it; another replica answers `404` to its `GET`). Map the status code;
no field changed.

---

## C-027: Hijri day flags on every forecast point (24 Dec 2026, engine 0.15.1, branch `fix/pre-launch-2`, not merged)

**Two new OPTIONAL fields on `ForecastPoint`, within `forecast.v1`** (new optional fields are allowed in v1; ignore
them if you are not ready):

| Field | Type | Meaning |
|---|---|---|
| `calendar_events` | list of strings, default `[]` | the day's Hijri events, open set: `ramadan`, `last_10_nights`, `eid_al_fitr_eve`, `eid_al_fitr` (days 1-7), `eid_al_adha_eve` (Arafah), `eid_al_adha` (days 1-7). `[]` on other days and for branches outside Hijri-calendar countries |
| `calendar_status` | string or null | `expected` (Umm al-Qura, not announced) or `confirmed` (the country's authority announced the month start); null when `calendar_events` is empty |

Computed for any year from the calendar as known when the run was issued (`docs/CALENDAR.md`, policy). The numbers
do not change: forecast 0.15.1 gives the same points as 0.15.0 (`output_hash` changes because the points carry the
new fields).

**.NET:** store both with the point; show "Eid" / "last ten nights" next to the number, and "expected date" while
`calendar_status` is `expected`. Accept unknown event names. When a moon-sighting announcement moves a date, the AI
lists the forecasts to re-run (`docs/runbooks/MOON_SIGHTING.md`).

---

## C-028: moon-sighting overrides from config; `/internal/health` 503 when they are invalid (24 Dec 2026, branch `fix/pre-launch-2`, not merged)

**No field changes.** Saudi moon-sighting announcements can now be entered without a new image: the operator mounts
a file and sets `BE_CALENDAR_OVERRIDES` (runbook `docs/runbooks/MOON_SIGHTING.md`). Every row is checked. When the
file is missing or invalid, `GET /internal/health` answers `503` with
`{"status": "not_ready", "missing": {}, "errors": {"calendar_overrides": "..."}}` (the C-001 shape, one more key in
`errors`), and a forecast never uses a wrong calendar. The forecasts' `provenance.calendar_version` (C-020) changes
when the file changes.

**.NET:** nothing new to build. Treat the 503 as unhealthy, as for C-001. After an announcement that moves a date, run
the forecasts the AI lists (`forecasts_to_rerun`). Points then show `calendar_status: "confirmed"` (C-027).


## C-029: a failure is a code and an exception type, never the message (26 Dec 2026, branch `fix/pre-launch-3`, not merged)

**No field or schema changes; the text of some free-text fields changes.** Every failure the AI service reports in
what it sends you now reads `<CODE>: <ExceptionType>`, from the closed list below (`contracts/failures.py`). This
covers branch `reasons`, `run.warnings` and a selection's `reason` in the published results, and in the run report
(`GET /internal/runs/{id}`) `warnings` and `quality_errors`. The exception's message never goes out. It can hold a
value of the tenant's data, a file path or a library's internals. Before this change, a failed engine also put a
stack trace (absolute paths, source lines) in the run report. The message and the traceback now go only to the AI
service's log, with `tenant_id` and `run_id`: give us the run id and we find them.

Examples:
- `forecast failed: DATA_CHECK_FAILED: ValueError` (a branch's data check raised; the branch is excluded);
- `engine forecast failed: ALL_BRANCHES_FAILED: AllBranchesFailed`;
- `forecasts result not published: PUBLISH_FAILED: DotNetError (HTTP 422)` (only your status, not your body).

| Code | Meaning |
|---|---|
| `DATA_CHECK_FAILED` | a branch's data check raised; the branch is excluded |
| `BRANCH_FORECAST_FAILED` | a branch's forecast raised; the branch is excluded |
| `ALL_BRANCHES_FAILED` | every branch failed; the forecast engine is `failed` |
| `BACKTEST_FAILED` | a branch's backtest raised; it is served without one |
| `MODEL_FIT_FAILED` | the selected model (or the cold start) could not fit the live history; seasonal naive is served |
| `FOUNDATION_FAILED` | a foundation model could not be imported, loaded or run; not used in this run |
| `TARGET_FAILED` | an optional target (orders, aov) could not be built or published; net sales stands |
| `LIVE_ACCURACY_FAILED` | live accuracy could not be scored or built; the forecast stands |
| `CALENDAR_UNAVAILABLE` | a country's calendar could not be built (anomaly scores calendar days as usual) |
| `INPUT_ROW_INVALID` | a promotion, schedule or closure row you sent could not be read; it is ignored (its ids are named) |
| `QUALITY_CHECK_FAILED` | a data quality check raised; the run is blocked |
| `DEPENDENCY_MISSING` | a package an engine needs is missing or cannot load (a deployment error; `/internal/health` names it) |
| `ENGINE_FAILED` | another unexpected error in an engine; that engine is `failed`, the others go on |
| `PUBLISH_FAILED` | a result could not be delivered to you (your HTTP status, or "no answer") |

**.NET:** nothing to build. Show `reasons` and engine `warnings` only to operators or tenant admins, never in a chat
answer. If you match on the old texts, match on the code: the list can only grow, and a code keeps its meaning.

## C-030 to C-034: assistant contracts, proposed (23 Dec 2026, branch `feat/assistant-agents`, not merged)

**Proposed, pending .NET agreement. None is built and none is agreed.** Each one is reviewed with the .NET developer
before its AI side is built; that side then ships behind a switch that stays off until the .NET developer confirms.
IDs C-030 to C-039 are reserved for the assistant, so they cannot collide with the forecast branch's entries (C-015 to
C-020, unmerged). Plan: `docs/plans/ASSISTANT_AGENTS.md` §6.3; decision record: `docs/adr/0003-...`.

| Id | Change | Compatibility | Needed |
|---|---|---|---|
| **C-034** | **Results read with the user's token are trimmed to that user's scope.** `GET /ai/results/{kind}` called by the assistant (user JWT + `X-Tenant-Id`) returns only the caller's tenant and only rows of the caller's branches (`branch_id` or `branch_ids` filter applied to rows and points, not whole payloads); by default only the latest run per target. Today's C-006 read returns "whole payloads, not trimmed": a user of one branch would receive every branch's forecast points | behaviour change of a read; the engines' service-token reads (C-006) keep today's behaviour | **mandatory P0, release blocker.** Enforced by .NET; the AI side checks again in code, never through the LLM |
| C-030 | `get_forecast` sends `horizon_days` ≤ 14 (the engine's horizon) and always `target` (`net_sales` default); `DOTNET_INTEGRATION.md` §5 still says ≤ 28 and has no `target` | the AI side sends a subset of what .NET accepts | before the assistant reads forecasts |
| C-031 | `ChatResponse` gains optional fields: `status` (`ok`, `partial`, `refused`, `unavailable`), `error_code`, `evidence` (value, unit, source, as-of per item, matching `evidence_refs`), `proposed_actions` (draft id and `created`/`uncertain`), `model` (profile + model id). **Built on the AI side, off**: `BE_ASSISTANT_RESPONSE_DETAILS`; types in DATA_CONTRACTS.md §4 | additive; .NET must ignore unknown fields until it uses them | before the chat gateway (23 Apr 2027) |
| C-032 | Branch context for chat (IANA timezone, country, business-day cutoff) | may be withdrawn: since assistant Phase 3 the AI side reads branch name, city, timezone and data freshness from the tenant's latest snapshot; still useful for a tenant with no engine run yet | with the Context Builder |
| C-033 | `Idempotency-Key` header on `POST /purchase-requests/drafts` (conversation + request hash): a retried request returns the same draft, never a second one. **The AI side sends it since assistant Phase 5** (sha256; keep it at least 24 h); ignoring it is safe but a user who resends the same message can then get two drafts | optional header | before drafts go live (2 Apr 2027) |
| C-036 | `POST /internal/chat/stream`: the same request as `/internal/chat`, answered as `text/event-stream`: `progress` events (`stage`, `part`, `tool`; never data), `: ping` comments every 10 s, then one `answer` event holding the exact JSON of `/internal/chat`. **Built on the AI side** (assistant Phase 7); .NET chooses which endpoint to call | additive; the JSON endpoint stays | with the chat gateway (23 Apr 2027) |

Status on 23 Dec 2026 (assistant Phase 1): none of these is built on the .NET-facing side. Two AI-internal changes need
no .NET change and are in place: the assistant's own forecast tool now asks for at most 14 days (a subset of what the
endpoint accepts; the §5 text changes with C-030 once agreed), and the Tool Gateway checks every result against the
user's tenant and branches in code (a second layer; it does not replace C-034). `ToolResult` and `ChatResponse` are
unchanged.

---

## C-035: what `ChatResponse.text` and `evidence_refs` look like now (23 Dec 2026, assistant Phase 2, not merged)

No schema change. **Pending .NET / frontend acknowledgement.**
- `text`: the numbers are written by code from the tool results (grouped thousands, the data's currency, "دولار" /
  "ريال" in Arabic); interpretations start with "Inferred:" / "استنتاج:"; missing data is stated on its own lines
  ("Unknown: …" / "غير معروف: …", "Incomplete: …" / "غير مكتمل: …"); a note says when statements were left out; a
  forecast answer ends with "Note: … estimates … (DEMO DATA …)". Display the text as it is.
- `evidence_refs` (was always empty): one string per value used in the reply,
  `ev<n>|<tool>|<path>=<value>|<currency or unit>|branch=…|period=…|as_of=…|source=…|metric_version=…` (empty parts
  omitted). The structured form stays C-031.

## C-035 addendum: live awareness and the time limit (24 Dec 2026, assistant pre-launch, not merged)

No schema change. **Pending .NET / frontend acknowledgement.**
- `text` of the first answer of a conversation may end with one line about an event on now or in the next 7 days:
  "Heads-up: today is day 12 of Ramadan (confirmed)." / "Heads-up: Eid al-Fitr starts on 2027-02-04 (expected: not
  officially announced yet), in 3 days." (Arabic: "تنبيه: …"). Written by code from the Calendar Context Service's own
  fields; shown as it is. A follow-up (non-empty `history`) never gets it.
- `evidence_refs` may hold one more string when the answer used the calendar:
  `calendar|calendar_context.v1|calendar_version=<version>`. Values taken from the calendar or from the open insights the
  assistant reads each turn carry `source=calendar_context.v1@<version>` / `source=/ai/results/insights`.
- The assistant now reads `/ai/results/insights` (and `/ai/results/alerts` once it exists) at the start of each turn, with
  the user's own token, like any tool call: **two extra reads per turn** for .NET, none when the user lacks `insights.read`.
- A turn that runs out of time answers with what is already checked and ends with "I ran out of time: this is only part of
  the answer…"; with the C-031 fields, `status` is `partial` and `error_code` is `turn_deadline`. `/internal/chat/stream`
  always ends with an `answer` event.
