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
| C-002 | Forecast targets `orders` and `aov` besides `net_sales`. **One `ForecastResult` per target** per run; new `unit` value `count` (orders). AOV is published as forecast `net_sales / orders`; the direct AOV forecast is reported in the result for comparison. A target the tenant's data can't support is not published, and the run says why | after launch scope | pending .NET confirmation |
| C-003 | Optional backtest scores per calendar segment (normal, holiday week, Ramadan, last 10 nights, Eid); V1.1 interval report fields (`coverage_folds`, `rolling_coverage`, `weekday_coverage`); per point `interval_basis` (`calibrated` \| `low_history`) | with the forecast | pending .NET confirmation |
| C-004 | Optional `hourly_points` per target (date, hour, point, basis day class). Only when the tenant's data has receipt times and the day class has the tenant's own history | after launch | pending .NET confirmation |
| C-005 | **New result kind `forecast_accuracy`** (`POST /ai/results/forecast-accuracy`): published forecasts scored against actuals (WAPE, MASE, bias, coverage) per branch, target, horizon bucket, day class and segment; plus a forecast-drift alert signal (i18n key) | **before launch** | pending .NET confirmation |
| C-006 | **Read previously published forecasts**: `GET /ai/results/forecasts?branch_id=&issued_from=&issued_to=&target=` returning the stored `ForecastResult` payloads as published. .NET already stores them; the AI service needs to read them back to score them (C-005). The mock implements it first | **before launch** | pending .NET confirmation |
| C-007 | Optional `drivers` on forecast points (i18n key + numeric params, e.g. `forecast.driver.ramadan_day {day: 12, effect_pct: -18}`), optional `explanation` on branches; branch status `cold_start`; new `method` and `decision` values; a run-level list of targets and features with `available` or `not available: reason` | with the forecast | pending .NET confirmation |
| C-008 | Calendar inputs: branch `country` and `city` required (overlaps F-08); tenant payday rule (default: the 27th, moved to the previous workday; set per tenant); calendar overrides (moon sighting) delivered by .NET later; in the AI repo file for now. A response field `affected_branches` / `rerun_reason` when an override changes dates inside a published horizon, so .NET can trigger a re-run | with the calendar | pending .NET confirmation |
| C-009 | Metrics (Phase 1, D-P1, D-P3): cost and price **coverage shares** on daily and monthly metrics; gross and operating margins **not published (null, with a reason) when cost coverage is below 95%** of net sales; AI working metrics reconcile with the .NET official metrics within 0.5% of net sales per branch-day and 0.01 pp on margins | Phase 1 | pending .NET confirmation |
| C-010 | Run `outcome` gets a new value **`nothing_to_do`**: no engine failed and none completed (every engine skipped, e.g. no sales capability). Today that reads `completed` (Phase 1, D-P4; follows C-001) | Phase 1 | pending .NET confirmation |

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
