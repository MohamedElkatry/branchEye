# Plan: forecast engine complete for the March 2027 launch

Status: **approved by Mohamed on 16 Dec 2026**, with the answers and additions in §10.
Branch: plans on `ai/phase-1-plan`; the build on `ai/forecast-complete`, cut from `feat/ai-notebooks` (now with Phase 0 merged, `9e0418a`). One commit series per step, pushed after each step, one PR at the end. I don't open it or merge it.
Inputs: your brief of 16 Dec, `FORECAST_ENGINE.md` (engine v0.7.1), `FORECAST_V1_1_SPEC.md` (its 4 decisions are still open, §9 D8), the Rossmann Stage 2 report and error analysis, CLAUDE.md rules 5 to 8.
Overlap with Phase 1: the calendar, weekend per country (F-06), Ramadan and Eid (F-07), the `get_forecast` alignment (F-16) and the back-fill in `regular_series` are planned **here**. `PHASE_1.md` points to these steps.

## 0. What is already true, and what this plan adds

| Area | v0.7.1 today | Gap the brief closes |
|---|---|---|
| Target | branch × day `net_sales` | orders, AOV, hourly split |
| Models | 5 baselines, AutoETS, Theta, AutoARIMA; LightGBM and Ridge experimental | calendar inputs, pooled LightGBM, Chronos-2, cold start |
| Model interface | `forecast(usable, closed_weekdays, cutoff, horizon)`: **no exogenous input** | a point-in-time calendar argument (step 4) |
| Selection | `shared_fold_mase.v1` + holdout gate against seasonal naive | unchanged unless you decide V1.1 (D8) |
| Intervals | split conformal per horizon; rejected on all 3 demo branches | per day class and weekday, closed days, low-history widening |
| Missing data | missing days not used; closures excluded | `regular_series` **back-fills** (breaks rule 6) |
| Calendar | none; `is_weekend = dow >= 5` in marts | Saudi calendar with Hijri, Ramadan, Eid, paydays, overrides |
| Accuracy | backtest only | live scoring of published forecasts, drift alert |
| Evidence | coffee demo (Maven) and Rossmann (development use only) | Sandwich and Recruit public benchmarks, frozen test windows |

**Contract principle.** `forecast.v1` already allows new optional fields and new enum values (targets, units, methods, decisions are open sets). Every contract item below is additive, but each still goes to you and the .NET developer first (§8). Nothing changes until it is approved and logged in `CONTRACTS_CHANGELOG.md`.

## 1. Data and evidence rules

### 1.1 Datasets (checked 16 Dec 2026)

| Dataset | What it is | Licence | Status | Use |
|---|---|---|---|---|
| **Sandwich Analytics Part II**, Mendeley, DOI 10.17632/bfkvybtpj6.2 (Spaulding, Laws, Davenport, Hassler, Cazier; Appalachian State University; v2, 23 Dec 2020) | 10 quick-service sandwich shops, Apr 2012 to Mar 2013. `Receipt.csv` (71 MB), `Item_on_receipt.csv` (59 MB, 575k+ lines), `Payment.csv`, `Menu_item.csv`, `hourly_weather.csv` (NOAA), store attributes | **CC BY 4.0** | Files listed through the public API. **Scripted download is blocked** (Cloudflare check, HTTP 403): you download it in a browser (D2). **Time of day on receipts not yet confirmed**: the hourly step depends on it | main benchmark: daily net sales, orders, AOV; hourly if receipts carry times |
| **Recruit Restaurant Visitor Forecasting** (Kaggle) | Japanese restaurants, daily visitors, reservations, `date_info.csv` holiday flags | competition rules (not readable from the CLI) | Files visible to our Kaggle account; `userHasEntered: false`, so the download probably needs the rules accepted on kaggle.com (D3). If refused, I stop and tell you | internal evaluation only: never shipped, never shown to a client. **Visitors, not money or orders** |
| Pakistan's Largest E-Commerce Dataset (zusmani) | 0.5M e-commerce orders, Mar 2016 to Aug 2018 | **`copyright-authors`** (Kaggle metadata): all rights reserved | **Skipped**, per your rule | none. Ramadan therefore has no public evidence yet (D4) |
| Rossmann (already local, git-ignored) | 1,115 German stores, daily sales, state and school holiday flags | Kaggle rules | in use | development only; 2015-06-20 to 07-31 is **spent** and never used |
| Coffee demo (Maven) and the multi-POS mock | public demo + generated data | | in repo | proves the code runs; never reported as accuracy |
| Client demo (`ai/datasets/client_demo/`: 1 xlsx + 3 CSVs; 6 branches in Riyadh, Jeddah, Dammam; 2024-11-10 to 2026-11-09; daily orders and net sales, no times) | synthetic, from the client | not ours to publish | **git-ignored, never committed** (D14) | pipeline, Saudi calendar and demo tests only; **labelled synthetic everywhere; never reported as accuracy** |

Files go to `ai/data/external/<dataset>/` (git-ignored and docker-ignored). `ai/data/external/SOURCES.md` is committed: licence, citation, URL, download date, sha256 of every file.

### 1.2 No tuning on the test (rule 7)

Each benchmark is split **before** any result exists:

| Dataset | Development | Frozen test (run once, step 12, for v0.7.1 and the final engine together) |
|---|---|---|
| Sandwich | forecast origins with windows ending by 2012-12-31 (Thanksgiving, Christmas inside) | forecast days from 2013-01-01: weekly origins 2012-12-31 to 2013-03-04 (the last whose 14 days end by 2013-03-24, the data's end; 03-19 to 03-24 are not scored). Corrected 16 Dec, before any test result. New Year, MLK Day and Presidents' Day are inside |
| Rossmann | as the V1.1 spec §6: development stores up to 2014-12-31 | not used as a test here |

- Samples are drawn with a fixed seed and stored. Recruit sizes are set in step 1 from measured runtime (18 cores here; Rossmann took about 100 s per store-run). Target: at least 100 stores per sample.
- Recruit's official test period (Golden Week) has no public actuals, so it can't be used.
- Every step reports **development** numbers against the step 1 baseline. The test is run **once**, at the end, under a fingerprint freeze as in Rossmann Stage 2.
- **Every number** carries "public benchmark, not client accuracy". Synthetic results carry "synthetic: proves the code, not accuracy".

### 1.3 Metrics (the same everywhere)

Per branch and overall, per target:
- WAPE.
- MASE (seasonal-naive scale from the training data).
- Relative MASE: served vs seasonal naive on the same rows. This is the number behind "beats seasonal naive".
- Bias, as signed error over actual, in %.
- 80% interval coverage and how often intervals were published.
- Winning candidate counts, and the share of branches where the gate kept seasonal naive.
- A 95% bootstrap interval over stores for the relative MASE.

**Segments**, scored separately: normal days, public-holiday weeks (the ISO week holding a holiday), Ramadan (whole month, plus the last 10 nights), the Eid periods. A segment with no data says "none in this dataset". It never shows 0.

## 2. Steps, in the order I recommend (D1)

Your list, reordered. Missing data moves first because every model's input passes through it. Intervals move before the pooled models so new candidates are judged with the final interval method. Cold start comes after pooled because it needs the pooled profile.

| # | Step | Your item |
|---|---|---|
| 1 | Public benchmark, engine unchanged | 1 |
| 2 | Missing data: unknown never zero, forward-fill only | 9 |
| 3 | Saudi calendar (`data/calendar.py`) | 2 |
| 4 | Calendar in the models, segment scoring | 3 |
| 5 | Targets: orders and AOV | 4 |
| 6 | Intervals per day class | 8 |
| 7 | Pooled candidates: global LightGBM, Chronos-2 | 6 |
| 8 | Cold start | 7 |
| 9 | Hourly profile | 5 |
| 10 | Live accuracy | 10 |
| 11 | Explanation per forecast, `get_forecast` aligned | 11 |
| 12 | Frozen test, final report, full review | 12 + final review |

**Every step runs the same loop** (from your brief):
1. **Think:** plan mode; read the code it touches; write the step plan (files, tests, acceptance check) into this file's step section.
2. **Code:** failing test first, then the code; small commits.
3. **Review:** `/code-review high` and `/simplify` on the step's diff, repeated until no important finding is left. `/security-review` too when the step touches `app/`, `clients/`, `contracts/`, `agent/`, Docker or CI.
4. **Finalize:** ruff, ruff format, mypy, full suite with coverage ≥ 90%, docs and CHANGELOG, push, and a short report (what changed, numbers labelled, what I need, skills used).

"Every later step must beat the baseline" means:
- Steps 4, 5, 7 and 8 must improve development relative MASE, or what they add stays behind its flag.
- Steps 2, 3, 6, 9, 10 and 11 must not make it worse; the report shows the delta.

---

### Step 1: public benchmark, engine unchanged

- **Loaders** (`eval/benchmarks/sandwich.py`, `recruit.py`), one per dataset, each into the canonical daily frame `(tenant, branch, date, net_sales, orders, aov)` plus `hourly` where it exists. Each writes a data-quality report: date range per branch, missing days, duplicate keys, zero and negative days, receipts without lines.
  - Sandwich: net sales = sum of receipt lines (VAT treatment as the files define it, stated in SOURCES.md); orders = distinct receipts. Weather is kept for step 4 but **not** used (no weather provider decision yet).
  - Recruit: visitors go into `orders`; `net_sales` and `aov` are unknown (NaN, never 0). The report says "visitors, not orders".
- **Runner** `eval/forecast_benchmark.py`. It feeds each branch through v0.7.1's own pipeline: data checks, `backtest_branch`, `select_model`, `calibrate`. It doesn't copy that logic. One process per store, saved fold errors (parquet, git-ignored) and a fingerprint of the engine config.
- **Sandwich end-to-end:** also served by `mock_dotnet` as tenant `public-sandwich`, so one run goes through snapshot, quality gate, marts and publishing. Data stays local and is never committed, like Rossmann.
- **Output:** `ai/docs/review/PUBLIC_DATA_BACKTEST.md`, with development numbers only, per §1.3, holiday weeks separate. Ramadan and Eid: "none in these datasets".
- **Tests:** loader schema and quality checks on tiny synthetic CSVs shaped like each dataset (CI has no external data, so the skip guard allows a new "external benchmark data not present" reason). The runner gives the same numbers as the engine for one branch.
- **Acceptance:** the report exists; numbers reproduce from saved errors; v0.7.1 is untouched (config hash unchanged).

#### Step 1 detailed plan (16 Dec 2026, after reading the files)

**Data facts (Sandwich, all 11 files match Mendeley's sha256):**
- 575,507 receipts, 10 stores (2, 5, 7, 9, 11, 14, 16, 19, 23, 24), 2012-04-01 to 2013-03-24. Each store has 355 to 357 of its 358 days.
- `Total = Sub_Total + Tax − Discount_Amt` on 100% of receipts. **net_sales = Sub_Total − Discount_Amt** (excluding sales tax).
- `Return = 1` on 2,357 receipts: their amounts are negative. They count in net_sales, not in orders. **orders** = receipts with `Return = 0`.
- **32% of receipts have no item lines**, and item sums match `Sub_Total` on only 51% of receipts. So money comes from `Receipt.csv`, never from items.
- `Start_Time` gives the hour: 06:00 to 22:00, plus 96 receipts between 00:00 and 05:59. Locations are pseudonymised (US, NOAA weather).

**Data facts (Recruit):**
- Visitors per store per day; a closed day has no row (so unknown).
- `date_info.csv` holiday flags.

**Files:**
- `eval/benchmarks/common.py`: canonical daily and hourly schemas, a validator, the quality report, splits and the seeded store sample.
- `eval/benchmarks/sandwich.py` and `eval/benchmarks/recruit.py`: one loader each.
- `eval/forecast_benchmark.py`: the runner and the report.
- `data/external/SOURCES.md`: licence, citation, sha256.

**Runner (prequential, like Rossmann Stage 2):**
- At each origin, the **unchanged** `ForecastEngine.forecast_branch` sees canonical daily rows up to the origin only. No sales lines; `BranchMeta()` with nothing declared, so a day without data is `missing`, never 0.
- Its published 14 days are scored against actuals that exist. In the same rows:
  - seasonal naive and the best eligible baseline are fitted on the same usable history;
  - the MASE scale is computed as the engine does.
- Recruit's visitors go through the engine's `net_sales` column inside the runner only. The engine is untouched, and the report says "visitors".
- Origins every 7 days. Development: from the first origin where the engine can backtest (97 days of history) to the last whose window ends by the development end. Process pool; rows saved to `data/external/results/` (git-ignored); engine config hash recorded.

**Segments:**
- Holiday week = the ISO week holding a public holiday.
  - Sandwich: US federal holidays 2012-2013 (OPM list in the loader).
  - Recruit: every `holiday_flg = 1` day (corrected 16 Dec: the file flags a weekend day only when it is a real holiday; the first wording, weekday flags only, would have dropped them).
- Ramadan and Eid: "none in these datasets".

**Tests (no external data needed; a new allowed skip reason for the real-data tests):**
- loaders on tiny synthetic CSVs shaped like the real files:
  - net_sales and orders arithmetic, returns, receipts without items;
  - a missing day stays missing;
  - duplicates and negative days are reported;
- the canonical validator rejects a bad frame;
- origin planning respects the development end;
- the runner on a synthetic branch reproduces the engine's own published points and its seasonal naive;
- the report writer labels every table "public benchmark, not client accuracy".

**Acceptance:**
- `PUBLIC_DATA_BACKTEST.md` written from saved rows, rebuildable without recompute;
- engine config hash unchanged (v0.7.1);
- full suite green, coverage ≥ 90%.

### Step 2: missing data

- `candidates.regular_series` drops `.groupby(weekday).bfill()`: forward-fill within the weekday only. A model needing a regular series starts at the first day it can fill, otherwise ModelError. Pre-existing finding from the Phase 0 review.
- Audit every `fillna`, `bfill` and `ffill` under `engines/forecast` and in what the forecast reads from `data/marts.py`. Each one becomes a test, or is removed.
- **Already true, now pinned by tests:**
  - a missing day is not used;
  - a declared closure is excluded from training and scoring;
  - genuine zeros need a declared opening and `data_until`;
  - an undeclared closed weekday is reported, never inferred.
- **Acceptance:** a property test (hypothesis) shows no forecast input value comes from a later date. The development benchmark is not worse.

### Step 3: Saudi calendar (`data/calendar.py`)

The pick here is **one calendar function used by marts, models, intervals, alerts and the assistant**: deterministic code, never the LLM.
- **Hijri:** `hijridate` (MIT; Umm al-Qura, 1343 to 1500 AH; new runtime dependency, D6). A generator script writes `data/calendars/sa_2023_2028.csv`, which is committed and checked in CI. It holds per Gregorian date: Hijri y/m/d, `ramadan_day` (1 to 30, else NaN), `last_10_nights`, Eid al-Fitr and Eid al-Adha periods (day index from 3 days before to the last holiday day), Day of Arafah, Founding Day (22 Feb), National Day (23 Sep).
- **Overrides** `data/calendars/sa_overrides.csv`: a moon-sighting change (start of Ramadan, Eid) with `announced_at`, source, operator. Versioned, with a changelog in `docs/CALENDAR.md`. A day is `expected` until an override confirms it, then `confirmed`.
- **Weekend per country, with effective dates:**
  - SA: Friday and Saturday (since 29 Jun 2013).
  - AE: Saturday and Sunday (since 2022).
  - EG: Friday and Saturday.
  - A branch with no `country` gets **no** weekend flag and a warning. Never a default.
  - Marts `is_weekend` reads this (closes F-06).
- **Payday per tenant:** a rule `{day: 27, if_weekend: previous_workday}`. The 27th is the Saudi government salary day; private sector varies. Where it comes from is D11.
- **School terms:** only for academic years with an official Ministry of Education source in the table. Otherwise unknown, never assumed.
- **Official holiday lengths** (Eid days off for the private sector) come from a cited source in the table, not from memory.
- **Point in time:** every row carries `known_from`. Umm al-Qura dates count as known in advance, but stay `expected`. An override counts only from `announced_at`. `calendar_as_of(date)` returns what was known that day.
- **Benchmark countries:** Sandwich uses US federal holidays 2012 to 2013, listed in the loader with the OPM source. Recruit uses its own `date_info.csv`. No `holidays` package.
- **Tests:**
  - Hijri ↔ Gregorian for known dates;
  - Ramadan 1444 to 1449 start and length against the table;
  - weekend per country, including the 2013 SA change;
  - payday moved off a weekend;
  - an override changes `confirmed` and leaves earlier `as_of` views unchanged;
  - Riyadh midnight: a 23:30 UTC sale is the next local day;
  - a branch without a country has no weekend.
- **Acceptance:** the table matches Umm al-Qura for 2023 to 2028; the full suite passes; marts weekend is per branch.

### Step 4: calendar in the models

- **Interface:** `ForecastModel.forecast(usable, closed, cutoff, horizon, calendar=None)`. `calendar` is the point-in-time calendar frame for history and horizon as known at the cutoff. Baselines ignore it; the backtest passes `calendar_as_of(origin)`.
- **AutoARIMA:** exogenous dummies (holiday, day before and after, payday, Ramadan, last 10 nights, Eid day index groups). A dummy is kept only if the training window has at least `MIN_EVENT_DAYS` occurrences. Otherwise it is dropped, never guessed.
- **ETS and Theta, as day classes:** special days are left out of the fit (a new non-usable reason, `calendar_event`). The forecast is then multiplied by the event's factor, which is learned from the branch's own past same-event days (median ratio to the weekday-baseline). It needs at least N past occurrences; otherwise the factor is 1 and the day is flagged `no_event_history`. Step 6 widens its interval.
- **LightGBM:** gets the calendar features. It stays experimental until it wins, and **never** gets day of month (payday is a separate flag; its gain is checked for trend-proxy behaviour, as notebook 03's day-of-month was).
- **New baseline `event_naive`:** same event day last year (for example Ramadan day 12), scaled by the recent level ratio. A strong simple reference for event days; it goes through the same gate.
- **Segment scoring:** the backtest's error rows get a `segment` from the calendar at the target date; the summaries report per segment. Optional contract fields (C-003).
- **Leakage test:** an override announced after an origin must not change that origin's forecasts.
- **Synthetic Ramadan proof:** a generated series with a known Ramadan effect. Calendar-aware models must recover it and beat seasonal naive on Ramadan days. Labelled synthetic.
- **Acceptance:** development relative MASE improves on holiday weeks without getting worse on normal weeks. Otherwise the calendar inputs stay behind `BE_FORECAST_CALENDAR`.

### Step 5: targets, orders and AOV

- The engine runs per target: `net_sales`, `orders` (visitors on Recruit), `aov`. Each has its own checks, backtest, selection and intervals. AOV is unknown on a day with no orders.
- **Consistency:** per day, the gap `|orders × aov − net_sales| / net_sales` between independently forecast targets is reported per branch (mean and p90).
- **What to publish for AOV (D9, decided):** AOV = forecast `net_sales` / forecast `orders`, so the set always adds up; the direct AOV forecast is scored and reported next to it.
- **Contract (C-002):** one `ForecastResult` per target; new `unit` value `count`. .NET stores three results per run.
- **Acceptance:** each target beats seasonal naive on development data, or reports that it doesn't; the gap table is in the report.

### Step 6: intervals per day class

The V1.1 interval design (§4.3 to 4.5) plus day classes:
- Calibration keys: (forecast week 1 or 2, weekday) for normal days. Holiday, Ramadan and Eid days get their own key when they have at least K calibration scores.
- **Little history** (a tenant's first Ramadan, any event under K scores): the interval uses the normal-day quantile at a higher level (0.95 instead of 0.80). It is marked `interval_basis: low_history`. Wider, never narrower. Whether such intervals still count as "80%" is reported honestly: they are excluded from the coverage figure and counted on their own.
- Declared closed days: [0, 0], no quantile needed; they no longer block a branch.
- **Rolling coverage check** (D8 point 2) over past origins:
  - overall coverage 70% to 90%;
  - every weekday at least 60% where it has 20 or more scored days;
  - otherwise no intervals, with the reason.
- **Acceptance:** development coverage within 70% to 90% overall and on most branches; the interval availability rate is reported.

### Step 7: pooled candidates

- **Global LightGBM** (`pooled_lightgbm`):
  - one model per origin, fit on **all** the tenant's branches with data up to that origin;
  - target scaled per series (divided by its trailing 28 usable days at the origin);
  - direct multi-horizon (horizon as a feature), lags of at least 14 days, weekday, calendar features, no day of month, no branch id by default;
  - bottom-up tenant totals are scored too.
  - This changes the backtest from "per branch" to "per origin, all branches, then per branch rows". Selection per branch is unchanged: the pooled model is one more candidate there.
- **Chronos-2** (`chronos2`, Apache 2.0, 120M parameters, CPU):
  - zero-shot, context up to the origin, known-future covariates from the calendar;
  - its own quantiles are reported for information only; published intervals stay conformal, one method.
  - Needs `chronos-forecasting` + CPU `torch` + about 0.5 GB of weights from Hugging Face (D5). They go in an optional `foundation` extra and are not in the production image until it wins. Weights are cached outside the repo with the model revision pinned.
- **Both are behind flags** (`BE_FORECAST_POOLED_LGBM`, `BE_FORECAST_CHRONOS2`, off) and kind `experimental` until they win on development data. Then you decide whether to switch the flag.
- **Selection rule:** `shared_fold_mase.v1` and its holdout gate unchanged, as you wrote. The V1.1 baseline-first rule is evaluated alongside only if you say yes to D8, with the V1.1 decision rules fixed in advance.
- **Acceptance:** each pooled model's development relative MASE against v0.7.1's served model, with a bootstrap interval. It "wins" only if the upper end of that interval is below 1.0.

### Step 8: cold start

- A branch with fewer than 56 usable days (and at least 7): the forecast is its own recent level × the **pooled profile** of the tenant's other branches (weekday shape, calendar factors).
- Intervals: the pooled quantiles × a widening factor. New status `cold_start` and label "based on N other branches".
- Fewer than 7 days, or no other branches: **no forecast**, with the reason. The level is unknown.
- Chronos-2, if D5 is approved and it wins, is a candidate for short histories too.
- **Proof:** on the benchmarks, cut branches to their first 7, 14, 28 and 42 days and score against the weekday mean of what is available. Recruit's late-opening stores are natural cases.
- **Acceptance:** cold-start forecasts beat the simple alternative at 14 days and more, or the report says from which day they do.

### Step 9: hourly profile

- Hourly forecast = daily forecast × the branch's hour shares for that day's class (normal weekday, weekend, holiday, Ramadan, Eid). The shares come from the last 8 same-class days, and fall back to a coarser class when there are too few.
- **Ramadan and Eid without the tenant's own history get no hourly split, with the reason** (D12). The iftar and suhoor peaks can't be guessed from Sandwich or Recruit.
- Overnight branches use business-date hours past midnight, as marts already do.
- **Score:** per hour slot against seasonal naive (same hour, same weekday last week) on Sandwich development data. Only if receipts carry times; if they don't, I tell you at step 1 and the step is proven on the coffee demo only, labelled.
- **Contract (C-004):** optional `hourly_points` per target.
- **Acceptance:** beats seasonal naive per hour slot on most slots of the trading day, or reports which.

### Step 10: live accuracy (`engines/forecast/accuracy.py`)

- Scores every **published** forecast against actuals once they are usable days:
  - WAPE, MASE (scale recomputed from the history before the issue date), bias, coverage;
  - per branch, target, horizon bucket (1 to 7, 8 to 14), day class and segment, with Ramadan and Eid separate.
  - Missing and closed days are never scored.
- **Drift alert:** the served model's rolling 28-day relative MASE above 1.0 for 2 consecutive weeks, or coverage outside 70% to 90%. It becomes a signal with an i18n key.
- **Where past forecasts come from (D10).** Recommended: a .NET read endpoint for previously published forecasts (C-006); the mock implements it now. The alternative, a local store, breaks on redeploy and with replicas.
- **New result kind** `forecast_accuracy` (C-005).
- **Proof by replay:** run the engine day by day over the Sandwich test window (about 90 runs × 10 stores) and a 20-store Recruit sample, then run accuracy. Test: live numbers equal an independent recomputation from the saved forecasts.
- The 8 weeks of real-tenant live accuracy wait for a tenant and are **not** part of done.

### Step 11: explanation per forecast, `get_forecast` aligned (F-16)

- Per branch and point, **from code only**:
  - the range;
  - the model and the selection reason;
  - the calendar drivers with their learned effect (for example `forecast.driver.ramadan_day`, params `{day: 12, effect_pct: -18, past_occurrences: 2}`);
  - accuracy to date (live if any, else the backtest holdout, labelled as such).
- Text comes from i18n keys (ar/en); the LLM never retypes a number.
- **Contract (C-007):** optional `drivers` on points, `explanation` on branches, new status and method values.
- `get_forecast` tool schema: targets, horizon 14 (today it says orders and 28 days). The agent eval gets cases for it.

### Step 12: frozen test, final report, full review

1. Freeze: set `after` in `eval/benchmarks/test_freeze.json` to the final engine's key (`before` is already the v0.7.1 key `0.7.1-02aaef1f-812906e3`). Run both **once** on the Sandwich and Recruit test windows:
   - the **before** run from a git worktree at the v0.7.1 engine commit, with the final harness copied in (including `eval/benchmarks/test_freeze.json` with `after` set, committed on the final branch) and `BE_EXTERNAL_DIR` pointing at the main checkout's `data/external` (shared data, results and claims), so its engine fingerprint matches the frozen key;
   - the **after** run on the final commit.

   The harness enforces this. Only frozen keys may run, once each and at most twice per dataset; engine files must be committed; a source change during a run voids it.
2. `ai/docs/review/FORECAST_REPORT.md`:
   - before and after per dataset and segment;
   - a Ramadan section. Unless D4 finds a public dataset, it says plainly: "Ramadan is proven only on synthetic data";
   - what sits behind flags, and what still needs a real tenant.
3. `/code-review high` on the whole diff against `feat/ai-notebooks`, then `/security-review`.
4. Rebuild the Docker image and rerun every benchmark **inside it**. Confirm the numbers match the report.
5. Write `ai/docs/review/FORECAST_PR.md`, push, and stop so you open the PR.

## 3. Done when (from your brief)

- On Sandwich and Recruit **test** windows, the published forecast beats seasonal naive on relative MASE overall and for most branches.
- Interval coverage 70% to 90%.
- Ramadan and Eid reported separately.
- All tests pass, coverage ≥ 90%.
- Every number labelled "public benchmark, not client accuracy".
- Live accuracy over 8 weeks is not part of done.

**Honest risk.** The engine may not beat seasonal naive overall on one of the datasets. Rossmann Stage 2 beat seasonal naive (0.682 vs 0.809) but not the best simple baseline. If the gate keeps seasonal naive on most Recruit stores, relative MASE sits near 1.0 and that criterion fails. I will report that rather than tune on the test.

## 4. Feature flags (F-00)

`BE_FORECAST_CALENDAR`, `BE_FORECAST_TARGETS` (`net_sales` only by default until C-002 is approved), `BE_FORECAST_HOURLY`, `BE_FORECAST_POOLED_LGBM`, `BE_FORECAST_CHRONOS2`, `BE_FORECAST_COLD_START`, `BE_FORECAST_ACCURACY`. All in `app/settings.py`, validated, and listed in every run result.

## 5. Dependencies

| Package | Licence | Where | Decision |
|---|---|---|---|
| `hijridate` | MIT | runtime | D6 |
| `chronos-forecasting`, CPU `torch` | Apache 2.0, BSD | optional `foundation` extra | D5 |
| `hypothesis` | MPL 2.0 | dev | (prompt already lists it) |

## 6. Effort (agent time, rough)

| Step | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | 10 | 11 | 12 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| days | 1.5 | 0.5 | 1.5 | 2 | 1.5 | 1.5 | 2.5 | 1 | 1 | 2 | 1 | 1.5 |

About 18 working days plus review rounds, so late January 2027 if started now. That is before the .NET results endpoint date (12 Mar).

## 7. Skills

Installed and relevant:
- `/code-review` (every step, high);
- `/simplify` (every step);
- `/security-review` (steps touching `app/`, `clients/`, `contracts/`, `agent/`, Docker, CI);
- `find-skills` (searched at each step's start; nothing installed without your approval, recorded in `SKILLS.md`);
- `dataviz` (only if a report gets charts).

Not relevant: `claude-mem:make-plan` and `do` (this plan format replaces them), `deep-research` (no literature review needed). Each step report names the skills used and what they found.

## 8. Contract changes for you and the .NET developer (stop and ask)

All are additive within `forecast.v1` except the new endpoints. Each is logged in `CONTRACTS_CHANGELOG.md` as **pending .NET confirmation** and built behind its flag until confirmed.

| ID | Change | Step |
|---|---|---|
| C-002 | forecast targets `orders`, `aov`; one result per target; unit `count` | 5 |
| C-003 | optional segment scores in backtests; V1.1 interval fields; `interval_basis` | 4, 6 |
| C-004 | optional `hourly_points` | 9 |
| C-005 | result kind `forecast_accuracy` (POST) and a drift alert signal | 10 |
| C-006 | read previously published forecasts (GET) | 10 |
| C-007 | optional `drivers` and `explanation`; status `cold_start`; new method and decision values | 8, 11 |
| C-008 | calendar inputs from .NET: branch `country` and `city` required (F-08 overlap), tenant payday rule, calendar overrides delivered by .NET later | 3 |

## 9. Decisions needed from you

| # | Decision | My recommendation |
|---|---|---|
| D1 | Step order in §2 | approve the reorder |
| D2 | Sandwich: scripted download is blocked. Will you download the zip in a browser into `ai/data/external/sandwich/`? | yes |
| D3 | Recruit: accept the competition rules on kaggle.com for our Kaggle account, so the CLI can download | yes; if refused I stop |
| D4 | Pakistan is skipped (all rights reserved). Should I search once for another permissively licensed daily sales dataset from a Muslim-majority market for the Ramadan test, with a licence check before any download? | yes, one bounded search in step 1; otherwise "synthetic only" |
| D5 | Chronos-2: allow CPU torch + about 0.5 GB of weights (optional extra, not in the production image until it wins)? | yes |
| D6 | `hijridate` as a runtime dependency | yes |
| D7 | Direction for C-002 to C-008 (I log them; .NET confirms) | approve direction |
| D8 | The V1.1 spec's 4 open decisions. (1) default baseline skips the holdout gate; (2) rolling coverage replaces the 3-fold check; (3) unseen Rossmann stores as V1.1 evidence; (4) orders as its own phase, now superseded by step 5 | (1) evaluate only, keep the gate as you wrote; (2) yes; (3) superseded by the public test windows; (4) superseded |
| D9 | AOV published as `net_sales / orders` (forecast of each), or the direct AOV forecast | `net_sales / orders` (always consistent); direct one reported next to it |
| D10 | Past forecasts for live accuracy: .NET read endpoint, or a local store | .NET endpoint (mock now) |
| D11 | Payday rule default and who sets it per tenant; who maintains overrides and school terms | 27th, previous workday; tenant setting via .NET; overrides in the repo file until .NET delivers them |
| D12 | Ramadan and Eid hourly split without the tenant's own history | none, with the reason |
| D13 | Phase 1's other items (F-04, F-08, F-09, F-10, reconciliation, strict typing) before, after or between these steps | after step 3, on their own branch (see `PHASE_1.md`) |
| D14 | Where is the client's synthetic workbook? | |
| D15 | Recruit sample sizes, set from measured runtime in step 1 | at least 100 + 100 stores |
| D16 | (raised in step 2, open) **Stale fills:** a long same-weekday gap is filled with the last value before it (as in v0.7.1, bounded only by 20% filled days overall). Five code-review passes found that every tighter bound has a cost. A cut loses history; a failed fold disqualifies the model for the branch for good; a skip weakens the holdout gate. | keep v0.7.1's bound for now; revisit with step 6 (intervals per day class) and step 10 (live accuracy), where stale fills show up as error |

## 10. Decisions and additions (Mohamed, 16 Dec 2026)

| # | Answer |
|---|---|
| D1 | yes: the order in §2 |
| D2 | Sandwich zip to be placed in `ai/data/external/sandwich/` |
| D3 | Recruit rules accepted |
| D4 | yes: one bounded search, licence checked before any download |
| D5 | yes: optional extra only, never in the production image |
| D6 | yes |
| D7 | direction approved; all logged in `CONTRACTS_CHANGELOG.md` for the .NET developer. **C-005 and C-006 are needed before launch**, not by 12 Mar |
| D8 | as recommended |
| D9 | AOV = `net_sales / orders`; direct AOV forecast reported next to it |
| D10 | .NET endpoint; the mock now. .NET already stores what was published |
| D11 | 27th, previous workday, per tenant via .NET; overrides in the repo file for now |
| D12 | no hourly split without the tenant's own history, with the reason |
| D13 | yes |
| D14 | client demo data in `ai/datasets/client_demo/`, synthetic, git-ignored |
| D15 | yes |

**Additions:**
1. **Any POS.** The engine reads only canonical data; no POS-specific logic anywhere. Each target and feature turns on per tenant from what its data carries:
   - orders and AOV only with receipt (order) counts;
   - hourly only with receipt times;
   - money targets unknown when the source has none (as with Recruit).

   A **capability check** runs per tenant before forecasting and its result is in the run result (`available` / `not available: reason` per target and feature). **Test:** a tenant with only daily net sales gets a valid sales forecast and clear "not available" reasons for orders, AOV and hourly. Built in step 5 (targets) and checked again in step 9 (hourly).
2. **First Ramadan at launch.** The first client forecasts fall in Ramadan 2027.
   - The client data request asks for at least 25 months of history, from Feb 2025, so Ramadan 2025 and 2026 are inside (`docs/dotnet/DOTNET_INTEGRATION.md`, data request).
   - The final report shows what a branch with no past Ramadan gets: factor 1, `low_history` interval, a clear label (steps 4, 6, 12).
3. **Calendar (step 3).**
   - The Hajj and Umrah seasons are a day class for branches whose `city` is Makkah or Madinah. Dates come from the Hijri table: Hajj around 1 to 13 Dhu al-Hijjah; the Umrah peak in Ramadan, with the exact span cited in the table.
   - When a moon-sighting override changes a date, the forecasts whose horizon contains an affected date are listed and re-run. The engine returns `affected_branches` and `rerun_reason`; .NET triggers the run (no scheduler here). Tested.
4. **Chronos-2 stays behind its flag** even if it wins on Sandwich and Recruit, until it is measured on real Ramadan weeks.
5. Phase 0: PR #3 merged as `9e0418a`, 6 checks green; `PHASE_0_REPORT.md` written.

**D4 result (16 Dec 2026, one bounded search, no download):** no permissively licensed public daily sales dataset from a Muslim-majority market covering Ramadan was found.
- Pakistan e-commerce: `copyright-authors`.
- Kaggle restaurant and cafe sets: CC BY-SA, CC BY-NC-SA or synthetic, no target country.
- Mendeley "Retail Transactions and Stocks Data" (DOI 10.17632/27x8mjm8k4.1, CC BY 4.0, 40 stores): no country and no date range stated.

So the final report will say plainly: **Ramadan is proven only on synthetic data** (the client demo, labelled synthetic, and generated series), until a real tenant's Ramadan exists.

## 11. Accuracy push (Mohamed, 17 Dec 2026): new order and accuracy bar

Step 1 development numbers on v0.7.1 were judged too weak for production: Sandwich WAPE 14.1%, the engine only about 1% better than the best simple baseline, and a +10.9% over-forecast in Sandwich holiday weeks. **Accuracy is now the top priority.**

### 11.1 Order (replaces §2 from step 2b on)

| # | Step | Note |
|---|---|---|
| 1 | Public benchmark | done |
| 2 | Missing data | done (engine 0.7.5) |
| — | Full review + accuracy review | after step 2 (`docs/review/FORECAST_REVIEW_1.md`) |
| 2b | **Data cleaning (new):** detect and flag closed days, promotion days, outliers and level shifts (renovation, reopening, new branch) from the canonical data only, so models don't learn from them | any POS: flags come from canonical columns, nothing POS-specific |
| 3 | Saudi calendar, in full: Ramadan (with shifted hours), Eid al-Fitr and al-Adha, payday (27th), Fri-Sat weekend, school holidays, National Day, Founding Day, Riyadh Season, Hajj and Umrah; moon-sighting re-runs | as planned, plus Riyadh Season |
| 4 | Calendar features in the models | |
| 7 | **Global model, moved up:** one LightGBM across all branches with lags 7, 14, 28 and 364, rolling statistics, day of week, calendar and cleaning flags. Then an **ensemble** of the top candidates weighted by recent error, kept only if it beats single-model selection on the shared folds | depends on 3 and 4 (features) and 2b (flags) |
| 5 | Targets: orders × AOV forecast separately and multiplied, kept only if it beats direct sales | |
| 6 | Intervals | |
| 8 | Cold start, Chronos-2 as a candidate behind its flag | |
| 9 | Hourly | |
| 10 | Live accuracy, plus a monthly retrain and drift check | |
| 11 | Explanation | |
| 12 | Frozen test and full review | |

Dependencies hold: the global model needs the calendar features (3, 4) and the cleaning flags (2b); targets (5) reuse the global model as a candidate; intervals (6) calibrate the final served model.

### 11.2 Accuracy bar (every step from now on)

- Report **WAPE, relative MASE and bias per dataset**, daily and weekly totals (weekly beside daily, never instead of it), against the v0.7.1 baseline and the previous step, on the **development windows**.
- A change counts as an improvement only if it **beats the previous step on both datasets**. Otherwise it is reverted or kept behind a flag, and the report says so.
- Correctness fixes demanded by the rules (e.g. step 2's rule 6 fix) are kept even if they cost a little; the cost is reported.

### 11.3 Effort policy

- Default effort medium.
- The main model for planning, design, error analysis, hard debugging and `/code-review`.
- Routine work (running and summarising tests and benchmarks, lint and type fixes, docs, searches, boilerplate tests) is delegated to subagents on the standard model.

### 11.4 Rules unchanged

- Tune on development windows only; the frozen test windows stay untouched until step 12.
- No accuracy from `ai/datasets/client_demo/`.
- Every number is labelled "public benchmark, not client accuracy".

### Step 2b detailed plan: data cleaning (17 Dec 2026)

**Why:** the review found spikes and drops carry most of the error (on the second benchmark most of the absolute error sits on days far above or below the forecast), and models learn from them. Today outliers are only reported ("kept, not removed").

**What, from canonical data only, point in time** (each rule sees only days up to the origin):

| Flag | Rule | Effect |
|---|---|---|
| `outlier_high`, `outlier_low` | robust z (median and MAD of the same weekday over the previous 8 weeks) beyond `OUTLIER_TRAIN_Z` | not used for **training** (filled forward like a missing day); still reported |
| `level_shift` | the median of the last 28 days differs from the median of the 56 days before by more than `SHIFT_RATIO`, and has lasted at least 14 days | models train from the shift on, if at least 56 days remain; otherwise unchanged and reported |
| `promotion` | only when the source carries discounts: the day's discount share is far above its weekday norm | flagged and reported; excluded from training like an outlier |

No closure is inferred: undeclared closures stay `missing`, as today.

**Scoring stays honest.** The benchmark scores every real day (flagged or not). The engine's own backtest selects and calibrates on unflagged days, so selection judges models on normal days.

**Choices on development data only** (short lists, decided before looking):
- `OUTLIER_TRAIN_Z` ∈ {3.5, 5};
- `SHIFT_RATIO` ∈ {0.35, 0.5}.

If two settings are within 0.002 relative MASE, take the stricter one (fewer days removed).

**Contract (C-012, additive, pending .NET):** new `ForecastDayCounts` fields `outlier`, `pre_shift` (named for what it counts: the days before a level shift), `promotion`; `outlier_dates` comment changes from "reported only" to "flagged, excluded from training, reported".

**Promotions in the public data:**
- Sandwich discounts are senior and employee meals, not promotions.
- Recruit has none.

So promotion flagging is built and tested on synthetic data only, and the report says so.

**Accuracy bar:** must beat engine 0.7.6 on the development windows of **both** datasets (relative MASE), with WAPE and bias reported daily and weekly. Otherwise it stays behind `BE_FORECAST_CLEANING`.

**Step 2b result (17 Dec 2026): built, off by default.** Every variant improved WAPE and worsened relative MASE on both datasets, so it failed the accuracy bar (§11.2).

| Variant (dev windows, public benchmark, not client accuracy) | Sandwich WAPE / rel. MASE |
|---|---|
| 0.7.6, no cleaning | 14.07 / 0.8628 |
| all flags | 13.53 / 0.8700 |
| outliers only | 13.53 / 0.8700 |
| level shifts only | 14.07 / 0.8628 |
| low outliers only | 13.91 / 0.8727 |

`BE_FORECAST_CLEANING` stays off. The flags become candidate features for the global model in step 7 (learned, not dropped), which is where they can help without biasing the level.

### Step 5 detailed plan: orders × AOV (18 Dec 2026)

Split in two, because only the second half changes what .NET receives:

- **5a (this session, no contract change):** a net_sales candidate `orders_x_aov` (`engines/forecast/decompose.py`,
  `BE_FORECAST_ORDERS_AOV=1`, off until it beats 0.11.0). Per branch and origin: orders from a pooled LightGBM fitted
  on the tenant's **orders** (the step 7 model, same settings, its own fits), times AOV = the mean of the last 4
  usable same-weekday values of net_sales / orders (orders > 0 only; unknown otherwise, never 0). Both parts see
  data up to the origin only. The candidate goes through the same backtest, selection and holdout gate as every
  other model, so it is served only on branches where it wins (rule 7). The choices above are fixed before the first
  run, not tuned. Measured on Sandwich only: the second benchmark has visitors and no money, so AOV does not exist
  there and the report says so.
- **5b (later, needs Mohamed and .NET, C-002):** publish `orders` and `aov` as their own `ForecastResult`s, unit
  `count`, AOV = forecast net_sales / forecast orders (D9), consistency gap per branch.

### §11 progress (one line per session)

1. Steps 1, 2, full review (`FORECAST_REVIEW_1.md`) and step 2b (cleaning, off: failed the bar) done, engine 0.7.7.
2. Holdout gate fix done (17 Dec 2026, engine 0.7.8): fallback to the best baseline on the holdout; 6/5/3 holdout folds.
3. Gate result, dev windows, public benchmark, not client accuracy: Sandwich rel. MASE 0.8628 → 0.8458; kept on.
4. Step 3 (Saudi calendar) done (17 Dec 2026): `data/calendar.py`, `docs/CALENDAR.md`, marts weekend per branch (F-06). School holidays, Riyadh Season and Eid holiday lengths stay unknown until a cited source is entered. Engine unchanged.
5. Gate code review (engine 0.7.9): the fallback is ranked on the selection folds again (rule 7), stable baselines only, long holdout needs 8 selection folds. Dev, public benchmark, not client accuracy: Sandwich rel. MASE 0.8523; beats 0.7.7 on both, kept on (`FORECAST_REVIEW_1.md` §7).
6. Step 4 (calendar in the models) done (17 Dec 2026, engine 0.8.0), **off by default**: dev, public benchmark, not client accuracy, rel. MASE Sandwich 0.8523 → 0.8517 (holiday weeks 0.8727 → 0.8633); worse on the second benchmark: fails §11.2 there. `BE_FORECAST_CALENDAR` stays off; the features feed the global model (step 7).
7. Step 7 (global model) done (17 Dec 2026, engine 0.9.0): `pooled_lightgbm` and Tweedie **on** (each beats 0.8.0 on both dev benchmarks; public benchmark, not client accuracy: rel. MASE Sandwich 0.8523 → 0.8516, and better on the second benchmark too); the Hijri lag and Eid/payday distances built, **off** (not measurable on the public data). Chronos-2 not built (D5). CHANGELOG 0.9.0.
8. Step 7b (ensemble, Chronos-3 / TiRex-2) done (17 Dec 2026, engine 0.10.0), both **off**: dev, public benchmark, not client accuracy, rel. MASE Sandwich 0.8516 → 0.8236 with the foundation models, better on the second benchmark too (WAPE better too), but bias worse on both (much worse on the second benchmark) and production needs the `foundation` extra and the weights (Mohamed's decision); the ensemble fails Sandwich (0.8539). CHANGELOG 0.10.0.
9. Step 7c (per-branch bias correction, brought forward; foundation extra and weights in the image) done (17 Dec 2026, engine 0.11.0): Mohamed's bar for foundation (bias within 0.5 points of 0.9.0 on both, rel. MASE better) **not met on the second benchmark** (public benchmark, not client accuracy), so foundation stays **off**; the correction lowers |bias| but costs rel. MASE everywhere: **off**. Image 1.92 GB → 3.81 GB, runtime offline. CHANGELOG 0.11.0.
10. Step 5a (orders × AOV, 18 Dec 2026, engine 0.12.0, branch `ai/main`): candidate `orders_x_aov` built, **off**.
    Dev, public benchmark, not client accuracy: Sandwich rel. MASE 0.8516 → 0.8523, WAPE 13.87 → 13.88, bias +2.03 → +2.03.
    Served at 1 of 240 store-origins; not measurable on the second benchmark (no money). Re-run on the final code gave identical results.
    Review fixes: config hash records the orders model, a pool `name` and a `branch_points` hook replace class-name lookups and the copied guard.
    Stash 0.12.0 WIP (foundation + bias on) stays parked (Mohamed, 18 Dec). 5b (publish orders/AOV, C-002) needs Mohamed and .NET.
11. 19 Dec 2026 (engine 0.13.0): CI fixed (pip-audit on CPU torch; no ML = nothing published). Foundation re-measured
    with a mean-of-quantiles point: dev, public benchmark, not client accuracy, Sandwich rel. MASE 0.8516 → 0.8194,
    better on the second benchmark too but bias worse there: **off, decision for Mohamed**. Then weather, steps 6, 8,
    9, 10, 11 behind switches (off; weekday intervals on, Mohamed). Step 12: frozen test once per key; Sandwich test
    rel. MASE 0.8478 (v0.7.1) → 0.8349, 9 of 11 final checks pass (bias −5.7% and week totals fail), second benchmark
    all pass: `docs/review/FORECAST_REPORT.md`. 5b held (.NET).
12. 19 Dec 2026, accuracy round 1 (dev windows, public benchmark, not client accuracy): fresher lags for days 1-7
    fail; foundation mean + bias (Sandwich rel. MASE 0.8516 → 0.8224, bias +2.03 → +1.02), the pooled x foundation
    blend and rolling features pass the bar on both benchmarks. All off, decision for Mohamed (CHANGELOG).
13. 20 Dec 2026 (engine 0.14.0): foundation mean point + bias correction on by default (Mohamed). Accuracy round 2
    (weekly reconciliation, served-point and higher-rank interval calibration, cold start bands, big-miss analysis):
    nothing passes, all off (CHANGELOG). Step 5b and the AI side of C-002, C-005, C-006 built, off until .NET serves
    them (Mohamed: .NET adapts). Final review and report: `docs/review/FORECAST_FINAL_REPORT.md`.
14. 20 Dec 2026, production readiness and final review: failure modes and the day-one ladder tested; runtime about
    1 min per branch with 2 years of history, sequential (192 branches: over 3 h; parallel branch loop is an open
    item); /code-review high (10 fixed), /simplify, security review (no findings); Sandwich dev reproduced exactly at
    the final commit; tests, coverage, lint, mypy and the offline image smoke pass. Verdict and launch blockers:
    `docs/review/FORECAST_FINAL_REPORT.md` section 8.
15. 21 Dec 2026, parallel branches (`BE_FORECAST_WORKERS`, off by default): same output as the serial run (tests;
    identical `output_hash` in the image), a failing branch no longer stops the run. In the image 24 branches take
    587 s instead of 1460 s; 192 branches did not finish within 90 minutes, held up by Chronos in one process
    (`docs/review/FORECAST_FINAL_REPORT.md` section 3).

