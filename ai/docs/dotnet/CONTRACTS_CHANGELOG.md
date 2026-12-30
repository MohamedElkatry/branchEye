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
| `RESULT_SUPERSEDED` | you answered 409 `older_result`: you already hold a newer result of that scope (C-055). Not a failure: nothing is retried and the engine stays `completed`; it is a run warning only |

**.NET:** nothing to build. Show `reasons` and engine `warnings` only to operators or tenant admins, never in a chat
answer. If you match on the old texts, match on the code: the list can only grow, and a code keeps its meaning.


---

## C-040 (proposed): alerts result and tenant alert thresholds (23 Dec 2026, branch `feat/engines-launch`, not merged)

IDs C-040 to C-059 are reserved for the engines branch (the forecast branch uses C-015 to C-022, C-021 is the
Chronos-3 shadow storage, the assistant C-030 to C-039). **Pending .NET confirmation.** Fills the Overview counts, the Alerts list, Alert details and the notification bell.

### 1. `POST /ai/results/alerts`: `AlertsResult` (`contract_version` `alerts.v1`), built and on
One document per run: `run` (envelope), `currency` (of every impact), `as_of`, `items` (`Alert`), `summary` (`total`,
`notify`, counts `by_severity`, `by_type`, `by_branch`), `types_evaluated`, `impact_label` (`estimate`),
`data_origin`. Each `Alert`:

| Field | Meaning |
|---|---|
| `alert_id` | deterministic: **upsert by id**. Type, branch, product, metric, and for sales drops/spikes the event's first day. Types read over a sliding window (product decline, food cost, waste, forecast drift) keep **one id while the condition lasts**, so the bell rings once; if an id you closed comes back, it is the same condition again: reopen it |
| `type` | open set: `sales_drop`, `sales_spike`, `product_decline`, `food_cost_pct_high`, `waste_pct_high`, `forecast_drift` |
| `category` | the screen's type filter, open set: `sales`, `products`, `food_cost`, `waste`, `forecast` |
| `severity`, `notify` | `medium` \| `high` (open set); show `high` as "Critical" and `medium` as "Warning" (label keys `alert.severity.<code>`); `notify` is true for `high`: put it on the bell |
| `title_key` | short title (`alert.title.<type>`) |
| `branch_id`, `product_id` | ids; show names (C-014) |
| `metric`, `value`, `threshold`, `comparison`, `unit` | the alert fires when `value` is `above`/`below` `threshold`. `pct`: % vs expected (sales, products) or % of net sales (costs); `ratio`: forecast accuracy |
| `observed`, `expected` | the underlying amounts when there are any (money for sales, units for products) |
| `period` | the days the alert is about. A sales drop / spike is a current alert only when it ends in the branch's last 7 final days: older events stay history |
| `reason_key` + `params` | the one-line reason (`alert.reason.<type>`, texts in `ai/connect/i18n.py`); `product_decline_ramadan` when a product's last window is Ramadan and the earlier one is not (kept medium, off the bell) |
| `calendar_context` | `ramadan` or `holiday` (an Eid or public holiday) when the period holds such days, else null; show it next to the period |
| `impact_estimate`, `impact_basis` | money in `currency`, **always an estimate**, only where it can be counted: `lost_sales_vs_expected`, `extra_sales_vs_expected`, `lost_sales_units_x_price`, `cost_above_threshold`; `null` otherwise (forecast drift). Show it labelled "estimate" |
| `provenance` | `engine`, `engine_version`, `input_snapshot_id`, `signal_ids`, `threshold_source` (`tenant` \| `default` \| `engine`), `metric_source` (`ai_working`), `basis`, `data_sources` (the branch's source names: the screen's "Data Source") |

The list is the tenant's **current** alerts: replace the stored alerts **of the types in `types_evaluated`** (a type
whose source engine failed is left out, so its previous alerts stay), keep older runs for history.
**Branch scope (security):** the document is tenant-wide. `GET /ai/results/alerts` with a user token must return
only `items` of the caller's branches and **recompute `summary`** from those items (`by_branch` names other
branches otherwise). `run.warnings` never name a branch or quote a setting row. The mock does not scope by user
(as for C-006), but `?branch_id=` returns **every** alerts document trimmed to that branch's items (possibly none,
so a newer run where the branch has no alert is never hidden behind an older one) and recomputes `summary`.
Values are AI working numbers, never the official KPIs (METRIC_OWNERSHIP.md); when `/ai/data/metrics` exists the
cost alerts switch to the official figures.

### 2. `GET /ai/data/alert-thresholds` (new dataset, capability `alert_thresholds`), consumer built
One row per alert type, tenant-wide or per branch: `alert_type`, `branch_id` (null = every branch; a branch row
overrides the tenant row), `threshold` (in the alert's unit, signed: `-15` = 15% below expected), `enabled` (false
switches the type off), `updated_at`. The AI reads it only when capabilities list `alert_thresholds`; until then it
uses these defaults and says so (`threshold_source: default`, a run warning). The sign matters: drops are negative,
spikes positive, cost shares above 0 and at most 100. A row with an unknown type, an empty or non-numeric threshold
or the wrong sign is left out with a run warning and the default applies; this dataset is a setting, so its errors
never block the other engines (the AI reads it into the contract's types: a value of the wrong type becomes
empty and is left out, and a left-out optional `branch_id` means tenant-wide):

| `alert_type` | default | comparison |
|---|---|---|
| `sales_drop` | -15 (% vs expected) | below |
| `sales_spike` | +25 | above |
| `product_decline` | -30 (% vs earlier rate) | below |
| `food_cost_pct_high` | 35 (% of net sales) | above |
| `waste_pct_high` | 5 (% of net sales) | above |

The engines that emit the signals keep their own statistical bar (robust z ≥ 3.5 for unusual days, the product
rule's -30% and 15 points worse than the branch): a tenant threshold looser than that bar has no effect.
**.NET must:** add the endpoint and the settings screen that writes it; accept and store `alerts`; serve the bell
from `notify`. Mock: `demo-multi-pos` serves example thresholds.


---

## C-041 (proposed): Forecast screen result (24 Dec 2026, branch `feat/engines-launch`, not merged)

**Pending .NET confirmation.** `POST /ai/results/forecast-screen`: `ForecastScreenResult` (`contract_version`
`forecast_screen.v1`), one document per run, built only from that run's served forecast (`forecast_run_id`): it adds
no new number about the future. Replace the previous document. Additive: the `forecasts` result is unchanged.

- `scopes`: one per forecast branch (`scope: branch`) and one for the network (`scope: network`, `branch_id` null,
  the sum of the branches only on days every branch has a point; `branches_missing` lists excluded branches).
- Cards: `first_day` / `first_day_net_sales` / `first_day_orders` (the screen's "Tomorrow": the first forecast day; if
  it is before today because the POS data lags, show the date), `vs_last_7_day_avg_pct` ("vs weekly avg": against
  the daily average of the last 7 final actual days), `next_7_net_sales` (the next 7 calendar days' total), `vs_prior_7_pct` (sales per trading day: the next 7
  days that are not declared or suspected closed, against the last 7 final trading days, so a branch closed one
  weekday is compared like with like). The two comparisons use AI working actuals (`metric_source: ai_working`).
- `accuracy` (the error card): `status` `available` | `collecting` | `off`; `value` only when `available` (WAPE in %,
  of the published 1-7 day-ahead forecasts scored against actuals, the forecast engine's live accuracy C-005), with
  `scored_days`, `min_scored_days` (28), `read_days`, `as_of`, `message_key`. An empty live score (nothing scored yet) is `collecting` with `scored_days: 0`. The network card is the
  live accuracy's tenant row ("all"), which also scores branches excluded from today's network total. **The design's "MAPE 4.6%" is a
  placeholder: show this value, or the collecting / off message, never a fixed number.** The design's label "MAPE"
  should read "WAPE" (or "error"); the wording waits on Mohamed.
- `days` (the 14-day table): `date`, `net_sales`, a branch's `lower` / `upper` / `interval_level` (never summed for
  the network), `orders` (null when `orders_status` is `hidden`: hide the column), `day_status` (C-015) and `tags`
  (the Occasion column, open set, label keys `forecast.tag.<code>`): `peak`, `quiet`, `weekend`, `payday`,
  `declared_closed`, `suspected_closure`. No Ramadan or Eid tags (launch scope).
- `notes` (Planning Notes): `kind`, `title_key`, `text_key`, `params`, `dates`; texts in `ai/connect/i18n.py`
  (`forecast.note.*`): the week's trend, the busiest and quietest days, declared closures, weekdays that look closed
  but are not declared, payday. Every number in a note is a forecast point, a sum of them or a comparison with actuals.
- The Actual vs Forecast chart: actuals are .NET's (official sales); the forecast line is `days`.

**.NET must:** accept and store `forecast-screen`; serve it to the Forecast screen branch-scoped (a user sees their
branches' scopes, and the network scope only with access to every branch of it); send declared events (the
`CustomEvent` of `docs/contracts/CALENDAR_CONTEXT.md`) and closures as data so notes can name them (until then only
`day_status` and the payday rule are used); send the tenant's payday rule (C-008).


---

## C-042 (proposed): root causes per alert (24 Dec 2026, branch `feat/engines-launch`, not merged)

**Pending .NET confirmation.** `POST /ai/results/root-causes`: `RootCausesResult` (`contract_version`
`root_causes.v1`). Fills the Alert details' "AI Root-Cause Analysis" panel. One document per run, one `AlertRootCause`
per current alert (`alert_id` of C-040, `alerts_run_id` names the alerts result it explains); replace the previous
document. **Every driver is a hypothesis to verify**: `label: hypothesis` on the document, each item and shown as the
screen's "Hypothesis to Verify"; never a proven cause.

- `drivers` (most likely first, `rank`): `driver` (open set, see `DRIVERS`), `text_key` (`root_cause.driver.<driver>`,
  texts in `ai/connect/i18n.py`, English and Arabic) + `params`, `share_pct` (the part of the change it accounts for,
  only where the change splits additively: sales = orders x order value on a log scale, so those two add up to 100;
  food cost % = mix effect + each product's own rate effect), `confidence` (`low` / `medium` / `high` from the share;
  low when there is no share) and `evidence`: the numbers behind it (`metric`, `value` in `period`, `baseline` in
  `baseline_period`, `unit`, `source` dataset, `product_id` / `item_id`). The baseline is the 28 days before the
  alert's first day (the alert's own length before it for a product decline); nothing after the alert's last day is
  used.
- Drivers by alert type: sales drop / spike (orders vs order value, products that moved most, channel share shift),
  product decline (price per unit, branch-wide trend, a same-category product that rose), food cost % (mix shift,
  unit cost up, unit price down, discounts up), waste % (items and reasons that rose, lower sales), forecast drift
  (live bias over / under forecast, level shift). `data_gap` (days with no sales in the period) comes first on any
  type. `persistent_level`: the level did not change against the 4 weeks before (a standing level, not a new cause).
- `not_checked`: what the data cannot show, so the screen can say so (`supplier_invoices`, `stock_outs`,
  `waste_records`, `baseline`).
- A period that holds Ramadan or Eid days gets a `calendar_season` driver first (the alert's `calendar_context`), so a
  normal seasonal change is never presented as a fault.

**.NET must:** accept and store `root-causes`; serve it with the alert, branch-scoped like alerts. Not needed from
.NET for this engine; richer drivers need supplier invoices and stock levels (`supplier_invoices`, `stock_outs`).

---

## C-041 addendum (proposed, 24 Dec 2026): Ramadan, Eid and Saudi calendar events on the forecast screen

Additive to `forecast_screen.v1`; same branch, not merged. **Ramadan and Eid are supported for any year and date**:
nothing is hard-coded, every span comes from the calendar tables (`data/occasions.py` over `data/calendar.py`: Umm
al-Qura months, the Saudi moon-sighting announcements known at the snapshot's last day, Saudi school holidays).

- `ForecastScreenDay.tags` gains the occasion keys `ramadan`, `ramadan_last_10`, `eid_fitr`, `eid_adha`, `arafah`,
  `founding_day`, `national_day`, `school_holiday` (a day inside the forecast window that falls on one; for the
  network, only when every branch's day does). `eid_*` covers the eve and the first three days.
- `ForecastScreenDay.occasion_status` (new, open string): `expected` (the calendar's estimate: a moon sighting can move
  it by a day) or `confirmed` (the start was announced by the snapshot's last day). Null on a day without an occasion.
  Per-country authority: only Saudi branches can be `confirmed`; Egypt, UAE, Kuwait, Qatar, Bahrain, Oman and Jordan use
  the Umm al-Qura estimate and are always `expected`; any other country has no occasion tags (never an invented one).
- `PlanningNote.kind` gains `occasion`: one note per run of consecutive days of an occasion in the window, `text_key`
  `forecast.note.occasion` (or `forecast.note.occasion_alone` when no other day is left to compare), params
  `occasion` (key), `occasion_status`, `start`, `end`, `count`, `net_sales` (the forecast's sum over those days),
  `currency`, and `pct` + `direction` (the occasion days' daily average against the window's other open days, both from the
  served forecast). `occasion`, `occasion_status` and `direction` are coded params: render shows their label in
  English and Arabic (`connect/i18n.py`).
- Alerts, anomalies and root causes: the anomaly engine already treats Eid days and the 1st of Ramadan as calendar
  days (not unusual) and compares Ramadan days only with other Ramadan days; alerts carry `calendar_context`
  (`ramadan` / `holiday`) and root causes say the season first. A regression test covers two future years.

**.NET must:** nothing new. Branch holidays and closures (`branch_meta`) stay declared by .NET as before.


---

## C-043 (proposed): action plans per alert (24 Dec 2026, branch `feat/engines-launch`, not merged)

**Pending .NET confirmation.** `POST /ai/results/action-plans`: `ActionPlansResult` (`contract_version`
`action_plans.v1`). Fills the Alert details' "Recommended Action Plan" tab. One document per run, one `AlertActionPlan`
per current alert (`alert_id` of C-040); replace the previous document. **Drafts only** (`label: draft`, each action
`status: draft`): the AI never executes, sends or orders anything; a manager accepts, edits or drops each step in .NET.

- `actions` (ranked): one per root-cause driver of C-042 (up to 4, most likely first), then the alert's own action.
  `text_key` (`action.<driver>`, `action.<driver>_keep` for a sales spike where the gain is to be kept,
  `action.alert.<type>`; English and Arabic in `ai/connect/i18n.py`) + `params`; `driver` (null for the alert's own
  action); `action_id` is deterministic per alert and action, so a manager's checked state survives the next run.
- `check`: how to tell it worked: `metric`, `comparison` (`above` / `below`, null = review only), `target`, `unit`,
  `product_id` / `item_id`, `window_days` (7) and `check_after` (a day after the snapshot's last day). Targets are
  copied from the driver's evidence baseline or the alert's threshold, never invented; a standing level, a
  channel shift or a substitution carries no target (`comparison: null`, text `action.check.review`). **.NET** (or
  the next run) compares the metric from `check_after`; the AI does not claim an action worked.
- Without root causes (engine off or failed) each alert still gets its own action and the run warns.

**.NET must:** accept and store `action-plans`; show actions as draft steps the manager can tick; keep the tick by
`action_id`. Ordering, messages or purchase requests stay with .NET and a human.


---

## C-044 (proposed): menu engineering (24 Dec 2026, branch `feat/engines-launch`, not merged)

**Pending .NET confirmation.** `POST /ai/results/menu-engineering`: `MenuEngineeringResult` (`contract_version`
`menu_engineering.v1`). Fills the Menu Engineering screen. One document per run; replace the previous one. Numbers are
AI working numbers from the POS lines (`metric_source: ai_working`), not official KPIs.

- `scopes[]`: one per branch (`scope: branch`, `branch_id`) and one for the network (`scope: network`, items joined by
  master product). Window: each branch's last `window_days` (28) final days (the network period is the union).
- Per item: `units`, `net_sales`, `net_price`, `unit_cost`, `unit_margin`, `margin_pct`, `popularity_share` (% of the
  scope's units), `menu_class` and `cost_known`. A class is Kasavana & Smith (1982): popular = share of units at least
  `popularity_factor` (0.7) / number of items; high margin = unit margin at least the unit-weighted average of items with
  a known cost. `star` (popular, high), `plowhorse` (popular, low), `puzzle` (unpopular, high), `dog` (unpopular, low).
  **Unknown cost: `menu_class` null and `unit_cost` / `unit_margin` null, never zero.** The class name `plowhorse`:
  the design says "Workhorse"; the name waits on Mohamed (the display labels are in `connect/i18n.py`, `menu_class.*`).
- Per scope summary for the KPI cards: `active_items`, `plate_cost_pct` (cost / net sales of the items with a known
  cost) with `cost_coverage_pct` (the share of sales that covers), `highest_margin_item` / `highest_margin_pct`,
  `by_class`, `underperforming` (the dogs), `unclassified`, and the two bars of the matrix (`average_unit_margin`,
  `popularity_threshold_pct`).

**.NET must:** accept and store `menu-engineering`. Not available without .NET: the plate-cost target ("vs target 30.6%")
and "new items this month" (item launch dates). Price adjustment suggestions come from engine 11, only where the data supports it.


---

## C-045 (proposed): weekly summaries (24 Dec 2026, branch `feat/engines-launch`, not merged)

**Pending .NET confirmation.** `POST /ai/results/weekly-summaries`: `WeeklySummaryResult` (`contract_version`
`weekly_summary.v1`). One document per run; replace the previous one. A short summary per branch (`scope: branch`) and
for the whole tenant (`scope: network`) for the week ending on the snapshot's last day (`period`).

- Built **only from the result documents this run published** (alerts, root causes, action plans, forecast screen, menu
  engineering): `sources` lists the kinds and run ids used. A result whose delivery to .NET failed is left out (the
  orchestrator tells the engine), so the summary never says more than .NET holds. The engine has no number of its own:
  every param is copied from those documents.
- `lines[]`: `kind` (`alerts`, `top_alert`, `top_cause`, `actions`, `forecast_week`, `accuracy`, `menu`,
  `attention_branches`, `no_alerts`), `text_key` + `params` (English and Arabic in `connect/i18n.py`), `refs` (alert ids,
  or branch ids for `attention_branches`) and `source_kind`. A line whose source is absent is omitted, never a zero.
  `top_cause` reuses the root cause's own text key and params (a hypothesis, as in C-042).

**.NET must:** accept and store `weekly-summaries`; map `refs` to its own alert and branch names; schedule the weekly
email or push (the AI only prepares the content, it sends nothing).


---

## C-046 to C-051 (proposed, 24 Dec 2026, branch `feat/engines-launch`, not merged)

All **pending .NET confirmation**; one result kind each, "replace the previous document", AI working numbers
(`metric_source: ai_working`) unless said, English and Arabic texts in `ai/connect/i18n.py`.

**C-046 `occasion-plans`** (`OccasionPlansResult`, `occasion_plans.v1`; Ramadan, Eid and Saudi occasions planning notes
per branch). For each occasion starting within `lookahead_days` (60) of the snapshot's last day (or under way), per
branch: `occasion` (ramadan, ramadan_last_10, eid_fitr, eid_adha, arafah, founding_day, national_day, school_holiday),
`status` **expected** (calendar estimate; a moon sighting can move it a day) or **confirmed** (announced), `start`,
`end`, `days_until`; `forecast` (the served forecast's sales and orders change over the occasion's days that fall in
the forecast window, vs the window's other days); `last_time` (the previous occurrence inside the snapshot, final days
only: daily sales and orders change vs the 28 days before it without an occasion day; null if it was not in the data
or had fewer than 2 days / 14 baseline days); `busiest_hour_now` / `busiest_hour_last_time` (peak hour shift) and
`hints` (staff_up / staff_down / peak_shift / stock_up / stock_down at a change of 10% or more, or `no_history`).
Suggestions only. Any year: the dates come from the calendar tables. **.NET:** store and show; nothing else.

**C-047 `peak-hours`** (`PeakHoursResult`, `peak_hours.v1`). Per branch and network over the last 28 final days against
the 28 before: `busiest_hour` (+ its share of orders), `busiest_dow` vs the average day, `avg_orders_per_hour` vs
previous, `heatmap` (weekday x hour, intensity % of the busiest cell), `hours` (orders per day by hour, this vs
previous period), `staffing` (a suggestion from the peak hour's orders and the branch's own p75 orders per labour
hour: `add_staff`, `staff_needed`; `no_labour_data` when the POS gives no labour hours). **.NET:** serve
`labour-hours` (already a data contract) for staffing; **prep time** ("Avg Peak Prep Time", "Prep Time") has no source
in any contract: the design's prep figures stay empty until .NET provides order preparation timestamps.

**C-048 `supplier-prices`** (`SupplierPricesResult`, `supplier_prices.v1`; replaces the planned stub). The same item
across suppliers (price in force on the last day, never a later one), the gap per unit and % to the cheapest, each
supplier's own previous price and change, every price change as `history`, and `estimated_saving` (quantity bought
in the last 28 days from non-cheapest suppliers x their gap; **null** when the item has no purchases: never a guess).
Uses `items`, `suppliers`, `item-prices` and `purchases` (existing data contracts). Items with one supplier are
`comparable: false`. **.NET:** serve those four datasets from the ERP; supplier rating, on-time % and terms in the
design are .NET's.

**C-049 `reconciliation`** (`ReconciliationResult`, `reconciliation.v1`) and a **new data contract**
`GET /ai/data/erp-daily-sales` (`ErpDailySales`: `branch_id`, `business_date`, `net_sales` after discounts and before
tax, optional `orders`, `source`) with the capability `erp_sales`. Per branch and day over the last 31 days: POS vs ERP
net sales, `status` (matched within `tolerance_pct` = 0.5, a documented default; discrepancy; pos_only / erp_only: the
other side has nothing, never zero), `difference`, and **hypotheses with evidence** (missing day, discounts booked
differently, a steady tax or rounding ratio, a business-day cutoff shift). Per scope: variance, match rate, open
discrepancies, age of the oldest. **.NET:** provide `erp-daily-sales` and the capability; resolving or commenting on a
discrepancy (the screen's modal) and its audit trail stay in .NET; "POS Sync" logs are .NET's.

**C-050 `price-elasticity`** (`PriceElasticityResult`, `price_elasticity.v1`). Per branch and product: elasticity of units
to the net price (log-log, weekday-adjusted, last 180 days), 95% range, `confidence`, and the **Expected Impact** of a
5% price move (money per 28 days, at the point estimate and at both ends of the range; margin when the unit cost is
known, else revenue) as a `suggestion` only when the estimate is medium or high confidence and the impact is positive
across the whole range. Otherwise `not_enough_data` with the reason (few_days, no_price_change, unreliable_estimate,
no_sales): never a placeholder number. **.NET:** nothing; accuracy rises with price history in `sales-lines`.

**C-051 `strategic-assessments`** (`StrategicAssessmentResult`, `strategic_assessment.v1`). Per branch and tenant: a
`headline` (attention_needed, steady, limited_information) and three sections (attention, opportunities, outlook) of
the same `SummaryLine` as C-045, built only from the results this run delivered (alerts, forecast screen, menu
engineering, peak hours, supplier prices, reconciliation, price elasticity, occasion plans), each line naming its
`source_kind`. `SummaryLine.kind` (C-045) gains `reconciliation`, `supplier_saving`, `price_suggestions`, `occasion`,
`peak_hour`, `staffing` (additive). **.NET:** store and show.

## C-052 (proposed): coverage, so an empty result is never an all-clear (26 Dec 2026, branch `fix/engines-blockers`, not merged)

Additive to `alerts.v1`, `weekly_summary.v1` and `strategic_assessment.v1`.

- **`AlertsResult.branch_coverage`** (`BranchAlertCoverage`: `branch_id`, `status`, `types_evaluated`,
  `types_not_evaluated[{type, reason}]`) and **`types_not_evaluated`** (tenant level). `status`: `no_alerts` (every
  applicable type was evaluated and none fired), `alerts_found`, `partial` (some types were not evaluated),
  `not_evaluated` (none was: an engine did not run), `insufficient_data` (none was: too few or too old days, e.g. a POS
  outage). Reasons: `source_not_run`, `not_scored`, `insufficient_data`, `stale_data` (the branch's last complete day is
  more than 3 days behind the snapshot), `cost_unknown`. Types the tenant switched off, and waste where the POS does not
  track it, are not applicable. An alert is raised only for a branch and type that were evaluated.
- **`WeeklySummaryResult` / `StrategicAssessmentResult`**: `sources_missing[{kind, reason}]` (`not_run`, `skipped`,
  `failed`, `not_delivered`), `completeness` (`complete` | `partial`); `SummaryScope.alerts_status`;
  `AssessmentScope.alerts_status` and `inputs_missing`. New line kinds `alerts_partial`, `alerts_unknown`,
  `inputs_missing`; new headline `partial`. `no_alerts` and `steady` are printed only when the alerts were fully
  evaluated for the scope (and, for `steady`, the forecast screen, menu engineering and POS vs ERP have a document for
  it). There is no score. A document without coverage (older run) is treated as `not_evaluated`.
- **.NET:** show `partial` / `insufficient_data` as "not checked", never as "no problems"; do not treat a branch as
  clear from an empty `items` list.

## C-053 (proposed): the Expected Impact is off by default and validated when on (26 Dec 2026, branch `fix/engines-blockers`, not merged)

Additive to `price_elasticity.v1`. The money figure of a price suggestion is not a finding yet: it comes from observational
price history (promotions, season and cost changes confound it) and has no holdout validation.

- **Flag `BE_EXPECTED_IMPACT`, default off.** Off: no `suggestion` on any item, `summary.suggestions = 0`, `summary.expected_impact`
  and `expected_impact_revenue_only` null, `expected_impact.status = "off"`. The elasticity itself (with its 95% range and
  confidence) is still published. The strategic assessment shows no price-suggestion line unless the document says
  `expected_impact.status = "on"`.
- **On:** `expected_impact.status = "on"`, `label = "experimental"`, `conditions` (`min_days` 90, `min_price_spread_pct` 10,
  `min_level_days` 10, `max_interval_width` 1.0). A suggestion is published only for an estimate that passes: at least 90
  trading days (`sample`), two price levels each held 10 days and 10% apart (`price_change`), and a 95% range of the
  elasticity entirely below zero and no wider than 1.0 (`interval`). A failed estimate has `impact_checks_failed`.
- **Each suggestion says what it is:** `measure` (`gross_profit` = (price - unit cost) x units, or `revenue` when the cost is
  unknown), `currency`, `period` (the last 28 days whose volume it is based on), `assumptions`
  (`price_effect_constant`, `volume_of_last_period`, `other_factors_unchanged`, `net_price_before_tax`) and
  `label = "experimental"`.
- **.NET:** hide any Expected Impact unless `expected_impact.status = "on"`; when on, show the label, currency, period and
  assumptions next to the figure; keep it out of customer-facing totals until the owner validates it.

## C-054 (proposed): alert lifecycle, and missing data never resolves an alert (26 Dec 2026, branch `fix/engines-blockers`, not merged)

Additive to `alerts.v1`. The AI keeps no state of its own: the last published alerts result (`GET /ai/results/alerts`, C-006)
is its memory, so `lifecycle_basis` says `previous_result`, or `none` when it could not be read (then every alert is `new`
and nothing may be inferred from absence).

- **`Alert.state`**: `new` (first seen), `active` (still found), `monitoring_unavailable` (still open, but this run could
  not check it), `resolved`, `reopened` (found again after it was resolved). Also `first_seen`, `last_seen`, `resolved_at`,
  `state_history[{state, on, run_id, reason}]` (one line per change; an unchanged state adds none).
- **`monitoring_unavailable`** is set when an open alert's branch and type were not evaluated this run: `monitoring_status`
  `insufficient_data` (the branch's data is too short or more than 3 days old, a POS outage, or a cost is unknown) or
  `monitoring_unavailable` (its source engine did not run / live accuracy was not scored); `monitoring_reason` has the
  C-052 reason. The alert stays in `items` with the numbers of the last run that could check it, `resolved_at` stays null,
  and `summary.monitoring_unavailable` counts it. It is re-evaluated by the next run: found again = `active` (reason
  `monitoring_restored`); not found by an evaluated run = `resolved`.
- **`AlertsResult.resolved_items`**: alerts an evaluated run no longer found (`state = resolved`, `resolved_at` set), kept 30
  days so a return is `reopened`. An alert of a branch or type the run does not know is never resolved.
- **.NET handoff:** resolve an alert only when it is in `resolved_items` (or `state = resolved`); **never because it is
  absent from `items`**. Show `monitoring_unavailable` as "open, not checked since <last_seen>". `notify` fires once per
  `alert_id`; a carried alert keeps the `notify` it had. The mock `GET /ai/results/alerts?branch_id=` trims `resolved_items`
  and `branch_coverage` to the branch.

## C-055 (proposed): one result envelope and monotonic publishing (26 Dec 2026, branch `fix/engines-blockers`, not merged)

Additive to every result (`EngineRun`, the `run` block), stamped by the orchestrator for EVERY engine and for Insights, so no
engine can forget a field. Before: `data_as_of` existed on 2 of 13 results, `contract_version` was missing on metrics, the insights
result had no envelope at all, `period` was null on metrics and forecasts.

| Field | Meaning |
|---|---|
| `tenant_id`, `run_id`, `engine_name`, `engine_version`, `input_snapshot_id`, `status`, `warnings`, `created_at` | as before |
| `period` | the DATA window the run analysed (the snapshot's); lines carry their own windows. Never null now |
| `data_as_of` | the snapshot's last business day |
| `contract_version` | the result's contract (metrics: its `metric_version`; insights: `insights.v1`) |
| `result_version` | microseconds since the epoch of `created_at`, forced strictly increasing within the AI process (`max(last + 1, now)`), so two results never tie and a clock step back never lowers it. **Across several AI containers it is only as good as their clocks: keep them on NTP** (a skew larger than the gap between two runs of one scope can order them wrongly) |
| `input_result_ids`, `inputs[{engine, kind, run_id, input_snapshot_id, engine_version, data_as_of, period}]` | the results this one consumed |
| `coverage {status, branches, inputs_missing[{kind, reason}]}` | `partial` when a declared input was not available (`not_run`, `skipped`, `failed`, `not_delivered`, `other_snapshot`, `other_period`) |

- **Never mixing snapshots or periods.** An engine's output built from another snapshot or another `data_as_of` than the run's
  is refused as an input (`sources_missing` says `other_snapshot` / `other_period`); the weekly summary and the strategic
  assessment list each source with its own `data_as_of`, `input_snapshot_id`, versions (`SummarySource`). Insights are built only
  from signals of THIS snapshot written by engines that completed in THIS run; signals of earlier runs are history.
- **Monotonic publishing (.NET MUST).** Store a result for `(tenant_id, kind, target)` only if `(run.data_as_of,
  run.result_version)` is greater than or equal to the stored one; otherwise refuse it with `409` `{"error": "older_result"}`.
  An identical repeat (same Idempotency-Key, C-022) is answered, not stored twice. A slow retry or a second container can therefore
  never overwrite a newer result. We read `{"error": "older_result"}` (or `{"detail": {"error": "older_result"}}`) as `RESULT_SUPERSEDED` (C-029),
  not as a failed publish; any other 409 (an Idempotency-Key reused for another payload) stays `PUBLISH_FAILED`. Your body is never echoed. A result without these fields (an older AI) is accepted as before. The mock implements it.
- **Isolation.** `tenant_id` is in every envelope and `.NET` already scopes by it (C-022 scope: tenant, kind, key); two tenants
  with the same branch ids never share a document, a key or an order.

## C-056 to C-059 (proposed): forecast screen rows, evidence strength, supplier price comparison, plain-text names (26 Dec 2026, branch `fix/engines-blockers`, not merged)

**C-056 `forecast_screen.v1` (additive): every branch has a row.** `ForecastScreenScope.status` (`available`, `short_history`,
`excluded`, `not_forecast`) and `status_reasons`. An excluded branch (the forecast left it out) or a branch of the snapshot with no
forecast result gets a scope with no days and no number, its reasons, and the accuracy card's own state; a new branch shows
`short_history` with the accuracy `collecting`. The network scope lists them in `branches_missing`. **.NET:** show the status
instead of a missing row; never total a network from branches whose status is not `available` / `short_history`.

**C-057 `root_causes.v1`: `Driver.confidence` is replaced by `Driver.evidence_strength`** (`low` / `medium` / `high`; the root
causes contract is proposed and not merged, so this is not a break for a released client). It is how directly the shown numbers
account for the change, NOT a probability and not calibrated: with a share, high from 60%, medium from 30%, else low; a driver
with no numbers is always low; drivers without a share carry a fixed strength set where they are built. Every driver now has
evidence (the calendar-season driver cites the calendar). **.NET/UI:** label it "evidence strength", never as likelihood.
Two Arabic texts that said "بسبب" (because of) no longer imply a cause.

**C-058 `supplier_prices.v1` (additive): a price comparison, never a best supplier.** The comparison is the lowest price per the
item's unit among FRESH prices (at most `max_price_age_days` = 90 days old at the snapshot's last day). `ItemPriceComparison`:
`not_comparable_reason` (`single_supplier`, `stale_prices`, `unit_unknown`), `price_basis = unit_price_only`, `not_compared`
(`pack_size`, `vat`, `minimum_order`, `lead_time`, `payment_terms`). `SupplierOption`: `price_age_days`, `stale`; `gap` is null for a
stale price (shown, never compared, never in a saving). An item with no unit, one supplier or fewer than two fresh prices has no
cheapest, spread or saving. `summary.stale_prices`. **.NET:** serve pack size, VAT flag, currency, minimum order, lead time and
payment terms per price (dataset `item-prices`) so a later version can compare terms; until then show "lowest unit price", not
"best".

**C-059 tenant-written text is plain text.** Product, category, supplier, item, data-source and waste-reason names are cleaned
(`connect/text.py`): control, bidirectional-override and zero-width characters removed, tags removed and stray angle brackets made
full-width, whitespace collapsed, at most 80 characters. Identifiers (`branch_id`, `product_id`, `item_id`, `supplier_id`) are opaque
keys and are not changed. **.NET/UI MUST render every `name`, `category`, `key` and `data_sources` value as text, never as HTML**
(escaped output / `textContent`); the cleaning is a second line, not the first. The assistant treats these values as data.

**Dependencies (no contract change).** The `metrics` engine was a hard dependency of nine engines although none reads its output (they
read the shared marts), so one failed metrics run skipped alerts, anomaly, menu engineering, peak hours, occasion plans, price
elasticity, product performance and POS vs ERP. It is now an ordering dependency (`optional_deps`) of all of them; the alerts' food
cost and waste types read the marts and are evaluated whenever the data allows. The forecast engine (owned by the forecast branch)
still declares it: a one-line change there (`optional_deps`).

## C-060 (proposed): menu classes need cost coverage and selling days (26 Dec 2026, branch `fix/engines-blockers`, not merged)

`menu-engineering` (additive). An item gets a class only when its scope's cost coverage is at least `min_cost_coverage_pct` (80) and the
item sold on at least `min_days_sold` (14) days of the window. Otherwise `menu_class` is null and `MenuItem.class_reason` says why
(`cost_unknown`, `new_item`, `low_cost_coverage`); `MenuItem.days_sold` is published. `MenuScope.classes_withheld` is true when the whole
scope is under the coverage minimum; `unclassified` counts every item without a class. **.NET/UI:** show "not enough data" with the
reason instead of a class; never treat a missing class as a "dog".

## C-061 (proposed): staffing needs labour data on at least 14 days (26 Dec 2026, branch `fix/engines-blockers`, not merged)

`peak-hours` (additive). `StaffingSuggestion.labour_days` (trading days of the window with labour data) and `min_labour_days` (14).
With fewer labour days the status is `no_labour_data` and there is no staff number. **.NET/UI:** keep staffing hidden unless
`status = suggested`.

## C-062 (proposed): POS vs ERP grace days (26 Dec 2026, branch `fix/engines-blockers`, not merged)

`reconciliation` (additive). A day within `grace_days` (2, setting `BE_RECON_GRACE_DAYS`) of the snapshot's last day whose ERP figure
differs or is missing is `pending`: no hypotheses, not an open discrepancy, not counted in `days_compared`. `ReconScope.pending_days`.
**.NET/UI:** show "not posted yet" for `pending`; do not alert on it.

## C-063 (no contract change): one calendar function for the engines (26 Dec 2026, branch `fix/engines-blockers`, not merged)

`data/occasions.calendar_for` is the only place the engines build the calendar (Saudi moon-sighting overrides for Saudi Arabia only);
occasions and anomaly read it, so the occasion plans, the anomaly calendar days and the alerts built on them agree on Ramadan and Eid.
After the forecast branch's configurable overrides (C-028) merge, change which overrides apply in that one function. The forecast
package's own `calendar_features` is forecast-owned and is not changed here.

## C-064 (proposed): action plan baseline value and period (26 Dec 2026, branch `fix/engines-blockers`, not merged)

`action-plans` (additive). `ActionCheck.baseline_value` and `baseline_period`: where the measure stands when the plan starts (the
alert's value and days, or the driver's evidence), separate from `target`. Null when nothing was measured. **.NET/UI:** show
"from <baseline> to <target>" and compare the later value with both.

## C-065 (proposed): price elasticity keeps only estimates that survive multiple testing (26 Dec 2026, branch `fix/engines-blockers`, not merged)

`price-elasticity` (additive). Every product with an estimate is tested; the Benjamini-Hochberg adjusted p-value is `ElasticityItem.q_value`
and an estimate is kept only when `q_value <= summary.fdr_q` (0.05). Otherwise `status = not_enough_data`, `reason = multiple_testing`.
`summary.tests_run`. **.NET/UI:** treat `multiple_testing` like any other "no estimate".

## C-066 (proposed): menu cost basis (26 Dec 2026, branch `fix/engines-blockers`, not merged)

`menu-engineering` (additive). `MenuItem.cost_basis`: `recipe` (the ingredient prices in force each day), `current_master_cost` (the
product list's `unit_cost`, which has no date, so today's cost is applied to past days) or `mixed`; null when the cost is unknown.
`MenuScope.master_cost_sales_pct`: the share of the costed sales that rests on the current master cost. **.NET:** serve a dated
product cost (a `product-costs` dataset with `effective_from`) so the AI can cost past days at the cost of that day; until then show
"cost as of today" for `current_master_cost`.


## C-067 to C-071 (proposed): the five planned engines, built and off by default (28 Dec 2026, branch `feat/engines-five`, not merged)

**New result kinds, all additive, all behind a flag that is off by default.** Schemas in `contracts.schema.json`
(`contracts/planned_results.py`); every status is an open set. What .NET must send first: `DOTNET_INTEGRATION.md` §4.1.

| Id | Kind | Contract | Flag | Data .NET does not send yet |
|---|---|---|---|---|
| C-067 | `patterns` | `PatternsResult` (`patterns.v1`) | `BE_PATTERNS` | none (sales only) |
| C-068 | `inventory` | `InventoryResult` (`inventory.v1`) | `BE_INVENTORY` | items, suppliers, stock-counts, purchases, waste, bom |
| C-069 | `item-demand` | `RecipeBomResult` (`recipe_bom.v1`) | `BE_RECIPE_BOM` | bom, items, item-prices, stock-counts |
| C-070 | `labour` | `LabourResult` (`labour.v1`) | `BE_LABOUR` | labour-hours |
| C-071 | `recommendations` | `RecommendationsResult` (`recommendations.v1`) | `BE_RECOMMENDATIONS` | none (reads this run's results) |

- **patterns**: weekday index, day-part, channel and top-product shares per branch and network over 84 final days;
  past Ramadan, last ten nights and both Eids against normal days of the same weekday, from the calendar tables
  (any year; no date in code; fewer than 3 past days: left out).
- **inventory**: on hand = last count + deliveries - recipe usage - waste since it; on order = open POs; reorder point
  = daily demand x lead time + 1.65 x sd x sqrt(lead time); suggested quantity capped by shelf life. Statuses `ok`,
  `reorder_now`, `stockout_risk`, `over_stock`, `no_demand`, `no_count`.
- **item-demand**: per branch and ingredient, expected use over 7 days = recipe use per unit of net sales (28 days) x
  the net-sales forecast (`basis: sales_intensity`: the forecast has no product split); `waste_risk` for stock above
  the use over the shelf life; `products_without_recipe_pct`.
- **labour**: per branch and forecast day, staff needed per hour = ceil(expected orders / the branch's 75th
  percentile orders per labour hour), against the usual staff at that weekday-hour; `orders_basis` says whether the
  orders forecast or net sales / order value was used.
- **recommendations**: ranked drafts from alerts, menu engineering, peak hours, inventory and labour; numbers copied
  from the source; money cards rank by impact x confidence, the rest by confidence; `sources_missing` lists absent
  sources. It does not publish to `insights` (the stub planned that; it would overwrite the Insight Builder's document).

**.NET:** store each kind like the others (C-022 keys, C-055 order) before the flag is turned on for a tenant.

## C-072 (proposed): the same fields, right values (29 Dec 2026, branch `test/ai-full-check`, not merged)

Found by checking every result against numbers worked out from the raw rows (`docs/plans/AI_FULL_CHECK.md`). **No field
is added, removed or retyped**; what a value means in a corner case changes. .NET has nothing to build, only to know:

- **metrics**: `labour_cost` and `labour_pct` are null until `labour_account_codes` is declared (they were 0);
  a percentage of zero net sales is null (it was `Infinity`, which is not JSON).
- **inventory**: daily demand is per day the branch really traded (a new branch or a POS gap no longer lowers it).
  Days whose sales did not arrive since the last count are in `params.missing_days`; when they could change the status
  the row is `no_count` with `text_key` `inventory.count_again` and no `on_hand`. So is a branch that sent no sales in
  the window (`inventory.no_sales`) and an item no recipe uses (`inventory.no_recipe`): `no_demand` now always means "in a
  recipe and not used". An empty shelf with nothing on order is always
  `stockout_risk`. `suggested_qty` under 1 has 3 decimals.
- **item-demand**: use and sales come from the same days of the branch; an ingredient with more returned than sold in
  the window is left out (it was a negative quantity); `waste_risk` counts missing days as days of usual use.
- **labour**: the hourly shape reads only the branch's complete days; `staff_needed` no longer asks for one person too
  many when the division is exact.
- **patterns** and **peak-hours**, the network row: every branch with enough days of its own (28 and 14) counts at its
  usual level of each weekday, so a day one branch did not send is not a weak day of the network, and a weekday most
  branches close on is listed as the weak day it is (it was left out). A branch with fewer days is left out and named in
  `run.warnings`. `top_products` of the network are master product ids, as in menu engineering; an occasion compares
  each branch with itself by its own country's calendar. No share is negative or above 100 after refunds.
- **peak-hours**: `avg_orders_per_hour` counts hours with at least 2% of the busiest hour's orders (one order at 3 am
  opened an hour); the network has no previous period when a branch sent too few days in it; `staff_needed` as above.
- **alerts**, `branch_coverage`: a type is in `types_evaluated` only when its engine could judge the branch: sales need 5
  scored days in the last 7, `product_decline` a product sold long enough to compare, `forecast_drift` 14 scored
  forecast days. Otherwise `insufficient_data` / `not_scored`, and an open alert stays open (`monitoring_unavailable`)
  instead of being resolved. **Expect more `partial`**: a Saudi branch without served forecasts has nothing to compare with in
  the first two weeks of Ramadan; it was reported as "no alerts" then.
- **alerts**, sales after Eid: compared with the last normal weeks before Ramadan. Until now nothing was judged for two
  months after Eid (with the first weeks of Ramadan 74 days a year; now 16).
- **alerts**, `product_decline`: the missing units must also be 3 times what luck alone explains, so a product that sells
  a few units a week is no longer reported for a quiet month.
- **root-causes**, waste: `now` and `before` are per trading day in both periods.
- **weekly-summaries**, **strategic-assessments**: `top_alert` is the one with the most money, lost or gained (a loss of
  9,000 came after 120 of extra cost); `attention_branches.count` counts every branch with a critical alert, `refs`
  still names five.
- **forecasts**, `day_status`: a weekday that is always empty and not declared closed is `suspected_closure` for every
  client. With declared hours and a source that confirms its days it was `expected_open`, with a forecast of about 0.
- **`GET /ai/results/{kind}` (C-006)**: if any returned document names another tenant (`run.tenant_id`), none of the
  answer is used and `run.warnings` says `TenantMismatch`. .NET must filter by `X-Tenant-Id`, as for every call.
- **supplier-prices**: `estimated_saving` is null when nothing to save is known and part of the purchases came from a
  supplier without a fresh price (it was 0); a `unit_cost` of 0 or less is left out and counted in `run.warnings` (it was
  "the cheapest supplier").
- **recommendations**: `score` = size of the impact x confidence, so the biggest loss is first (it was negative and came
  last); at the same confidence stock, staffing and labour come before menu ideas.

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

---

## C-068 addendum: unknown is said in the inventory result (30 Dec 2026, branch `test/ai-full-check`, not merged)

**P2-6 of the 30 Dec review; the engine is still off (`BE_INVENTORY`).** `StockPosition.on_order` may be `null`: the
tenant sends no purchases table, so what is on order is unknown (`params.on_order_unknown: true` on every item). A
reorder or stockout case then has `suggested_qty: null` and `text_key` `inventory.on_order_unknown` ("check open orders
first"), so nothing is ordered twice; its stockout signal has confidence 0.5 and the flag in `details`. `safety_stock`
is `null` with `params.safety_stock_unknown: true` when demand comes from the forecast and the item has no usage history
to measure its spread; `reorder_point` is then the lead-time demand only (a lower bound), an `ok` says so
(`inventory.ok_no_safety_stock`) and a recommendation card lists it in `assumptions`. Show both as unknown, never as 0.

## C-070 addendum: an unknown weekday (30 Dec 2026, branch `test/ai-full-check`, not merged)

A forecast day whose weekday has no history has no hourly shape: `StaffDay.understaffed_hours` and
`overstaffed_hours` are `null` (unknown), never 0. Show "no history for this weekday". Engine off (`BE_LABOUR`).
