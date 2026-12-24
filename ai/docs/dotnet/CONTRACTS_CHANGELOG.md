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
The first client forecasts fall in **Ramadan 2027** (about 8 Feb to 9 Mar 2027). To learn a Ramadan effect from the client's own data, .NET should ask the client for **at least 25 months of daily history, from February 2025**, so Ramadan 2025 (about 1 to 29 Mar 2025) and Ramadan 2026 (about 18 Feb to 19 Mar 2026) are inside. A branch without a past Ramadan still gets a forecast, with a Ramadan factor of 1, a `low_history` (wider) interval and a clear label.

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
