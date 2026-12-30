# Forecast engine

The Forecast engine is a **pipeline**, not a model. LightGBM, ETS and the rest are candidates inside it:

```
data checks  ->  features  ->  baselines + candidate models  ->  rolling backtest  ->  model selection
             ->  prediction intervals (calibrated separately)  ->  versioned result
```

Code: `engines/forecast/`. Result kind: `forecasts` (`POST /ai/results/forecasts`, contract `ForecastResult`).

| Module | Responsibility |
|---|---|
| `closures.py` | Declared facts per branch (`BranchMeta`: hours, POS source, `data_until`, `observed_until`, weekly closed days, closure dates), read from the snapshot; point-in-time closure rules (`apply_declared_closures`) |
| `data_checks.py` | Branch daily frame, day classification, per-branch checks and quality status, usable values, history hash |
| `baselines.py` | Seasonal naive and the 4-week weekday mean, with the source trace |
| `candidates.py` | AutoETS, Theta, AutoARIMA, LightGBM (detrended), Ridge-Fourier, and the regular daily series they train on |
| `versioning.py` | F5: config hash, library versions, output hash, data-origin label |
| `intervals.py` | F4: calibration folds, per-horizon conformal quantiles, holdout coverage, acceptance |
| `selection.py` | F3: per-branch selection on shared selection folds, the holdout gate, fallbacks, the selection report |
| `models.py` | `ForecastModel`, the one interface every model implements (name, kind, minimum history, forecaster), the candidate registry and the served model. F2 adds candidates here only. |
| `metrics.py` | WAPE, MASE and the MASE scale |
| `backtest.py` | Fold plan (selection / holdout), the leak-free backtest run over models, per-horizon summaries |
| `engine.py` | Orchestration only: per branch checks, forecast, backtest; then provenance and the result |

## Scope of v1

- **Branch × day net sales (revenue).** One series per branch.
- It is an internal forecast. It is **not** an official financial KPI and is never shown as one
  (see `dotnet/METRIC_OWNERSHIP.md`).
- v1 is **not** proven good enough to drive Inventory, Labour or Recipe/BOM. Those engines need item- or hour-level
  demand and their own backtests before they use it.

## Install and deployment (Phase 0)

- The candidates need the **`ml` extra** (statsmodels, lightgbm, scikit-learn). Install from the lock:
  `uv sync --locked --extra ml`. The Docker image installs it; LightGBM also needs the system `libgomp1`, which the
  image installs.
- A missing or unloadable package raises `MissingDependencyError`. It is **never** turned into a `ModelError`, which
  would quietly serve seasonal naive everywhere. The engine is marked `failed` ("missing package: …"), the run's
  `outcome` is not `completed`, and `/internal/health` answers 503 (CONTRACTS_CHANGELOG C-001).
- CI builds the image and runs `scripts/container_smoke.py`: the demo run must end with the forecast `completed`
  and at least one forecast published. An image without `ml` must answer 503.
- The image also installs the **`foundation` extra** (CPU torch, Chronos-3, TiRex-2) and bakes their weights at the
  pinned revisions (engine 0.11.0); the build loads each model with `HF_HUB_OFFLINE=1` to prove the baked files are
  complete, and the container keeps `HF_HUB_OFFLINE=1`. `BE_FORECAST_FOUNDATION` is on by default since engine 0.14.0
  (checked with `docker run --network none`). A broken install (torch failing to load with an error other than
  `ImportError`) leaves the foundation candidates out with a warning naming the error, never a failed forecast (F3).
- **Batch isolation (Task 2b, `python -m eval.foundation_isolation`, synthetic series, the pinned weights):** each
  origin sends every eligible branch of the tenant to the model in one call. Chronos-3 with `cross_learning` on
  (the library default, what 0.14.0 ran, and still the default: `BE_FORECAST_FOUNDATION_CROSS_LEARNING=1`) lets the
  batch's series attend to each other: one branch's 14-day path moved by up to 1.1% when other branches of the same
  tenant were added or removed (order 1e-7, repeat exact). Off, it is isolated (1e-7). The batch never mixes tenants.
  Above `CHRONOS_BATCH_SIZE` (128) eligible branches the batch is cut in branch id order, so the chunk matters too.
  TiRex-2 is identical across batches of 2 or more (1e-7); a batch of one branch takes another float32 kernel path
  (1.5e-4 relative). Both settings are in the config hash. Keeping or dropping cross-learning is Mohamed's decision.
- **Known issue, macOS development machines only (investigated 23 Dec 2026; not fixed in code):** a process that
  uses both torch (the foundation models) and LightGBM (the pooled model) hangs or crashes on macOS. **Cause:** three
  copies of the LLVM OpenMP runtime load into one process: torch's bundled `torch/lib/libomp.dylib`, scikit-learn's
  bundled `sklearn/.dylibs/libomp.dylib`, and Homebrew's `libomp`, which LightGBM finds through its rpath
  (`/opt/homebrew/opt/libomp/lib`). **Evidence** (torch 2.15.0, LightGBM 4.7.0, macOS 27.2 arm64, each case in a
  fresh process): torch then LightGBM, LightGBM then torch, and alternating each hang past 90 s, while each library
  alone finishes in under a second; the engine run serially at its production defaults (pooled + foundation)
  segfaults after 6 s while the foundation weights load, in 0.14.0 and 0.15.0 alike. `OMP_NUM_THREADS=1` and
  `KMP_DUPLICATE_LIB_OK=TRUE` do not help. **Workaround:** make every library load torch's copy by starting Python
  with `DYLD_LIBRARY_PATH="$(python -c 'import os, torch; print(os.path.join(os.path.dirname(torch.__file__), "lib"))')"`
  (dyld reads it only at process start; it works with the uv-managed Python, not with SIP-protected system
  binaries). One runtime is then loaded and every case above passes, the serial engine run included (74 s). The
  parallel path keeps the foundation models in the parent, but the parent can also run LightGBM (a branch redone in
  the parent), so set it for any engine run on macOS. **Linux is not affected:** the image uses the GNU OpenMP
  runtime (LightGBM links the system `libgomp.so.1`), and the serial 24-branch run in the image with the engine's
  defaults (pooled + foundation models) completed (1460 s, engine 0.14.0). The CI smoke test is weaker evidence:
  its demo tenant has 28 days per branch, too short to backtest, so it may not fit the pooled model.

## Data source of the research numbers (notebook 03)

Checked on 2026-12-14 in `datasets/coffee_chain/DATASET_README.md`:

| Table | Source |
|---|---|
| `02_sales_lines.csv` | **Public dataset**: Maven Roasters "Coffee Shop Sales" (Maven Analytics / Kaggle), unmodified. 149,116 lines, 3 New York branches, 2023-01-01 to 2023-06-30, USD. Two derived columns (`line_total`, `order_id`). |
| Everything else (orders' channel/payment, costs, recipes, purchases, stock, waste, staff, expenses) | **Generated** to be consistent with the sales |

What this means:

- The sales are real transactions, but **public demo data, not a BranchEye client's POS data**, and not Saudi.
  There is no Ramadan, Eid, Friday/Saturday weekend, the 27th payday, or summer-heat effect in it.
- Notebook 03's results (LightGBM 10.3% WAPE, ETS 12.6%, seasonal naive 17.9%, branch × day) are a **pipeline
  sanity check only**. They are not evidence of accuracy for any tenant, and **not an independent out-of-sample
  result**: the champion was picked on the same 4 cutoffs it is scored on. The independent test is Rossmann
  Stage 2 (`eval/rossmann_stage2_report.md`; why the engine lost to a simple baseline and why its intervals fail:
  `eval/rossmann_stage2_error_analysis.md`).
- The data has a strong trend: average daily sales go from about 2,600 (January) to about 5,550 (June) and rise
  inside every month (April: about 3,500/day in the first week, 3,900 in the last). LightGBM's gain from the
  `day_of_month` feature is most likely this trend, not a real calendar effect. Tree models cannot extrapolate a
  trend, so the engine must detrend or include trend-aware models, and `day_of_month` must earn its place in the
  backtest.
- Accuracy numbers are only quoted for a tenant after a backtest on that tenant's own data.

## Steps (each must pass its checks before the next one)

| Step | What | Gate |
|---|---|---|
| **F0** ✅ | Day classification, data checks, seasonal-naive forecast with a trace of the source day, provenance (tenant, snapshot, sources, data window) | Tests: classification, checks, traceability, no look-ahead, determinism, fallbacks, tenant isolation |
| **F1** ✅ | Rolling-origin backtest: expanding window, weekly origins, horizons 1–14, WAPE/MASE per horizon and branch. A final holdout (6, 5 or 3 weekly folds) that model selection never sees. | Tests: origins, holdout separation, cutoff protection, leakage, hand-checked WAPE/MASE, reproducibility |
| **F2** ✅ | Every model behind one interface (`ForecastModel`): baselines naive, seasonal naive, rolling average, drift, weekday mean; candidates AutoETS, Theta, AutoARIMA; experimental LightGBM (detrended), Ridge-Fourier. MSTL dropped: with one weekly season it is STL, already covered by ETS/Theta. | Every model goes through the same backtest; shared rules tested for each model; a failing model loses only its own folds |
| **F3** ✅ | Model selection per branch on the **selection folds only**; the winner is served only if it also beats seasonal naive on the holdout, else the best stable baseline on the selection folds if it passes the same gate, else seasonal naive | Selection report stored with every branch (`branch.selection`); tests prove the holdout never ranks and nothing is served without passing |
| **F4** ✅ | 80% split-conformal intervals per horizon, calibrated on dedicated folds (never used for selection), validated on the untouched holdout; published only when coverage is within 80% ± 10 points | Report in `branch.intervals`; tests: finite-sample quantile, dedicated folds, holdout never calibrates, accept / reject both ways. Demo: all 3 branches rejected (over-coverage), so no intervals are published |
| **F5** ✅ | Versioning (model + version, training cutoff, data hash, metrics, config hash, library versions, output hash), published to `POST /ai/results/forecasts`, demo results labelled, deterministic, no LLM | Tests: reproducible output hash, config hash moves with any rule, label per data origin, per-tenant publishing, LLM-free imports |
| F6 | Later: Chronos-Bolt challenger (ask before download), order-count target, product × day (Hijri calendar: step 4, engine 0.8.0) | Each must beat the current champion |

## F0 day classification (`engines/forecast/data_checks.py`)

Every day from a branch's first sale to the training cutoff gets one class. Missing POS data is **never** read as a
closure, and transaction timestamps alone never make a day partial. Only `normal` and `zero_sales` days are used
to train and to score.

| Class | Rule | Used for |
|---|---|---|
| `normal` | sales lines with a positive net total | train + score |
| `zero_sales` | **genuine zero**: no lines, but the branch has declared opening hours, is not declared closed, and its POS source confirms the day complete (on or before `data_until`) | train + score, as 0 |
| `missing` | no lines and no such confirmation | not used |
| `closed` | **declared only**: a closure date known at that point in time, or a declared weekly closed day | forecast 0, not scored |
| `partial` | sales after the source's `data_until`; or a short trading day (opened 3+ h late / stopped 3+ h early against **declared** hours) with sales under half the median of the previous 4 same weekdays, on a day the source confirms complete | not used |
| `zero_net_activity` | lines exist and the net total is exactly 0 | not used |
| `negative_net_sales` | lines exist and the net total is below 0 | not used |

- The last two are **inferred from amounts** (`classification_basis: inferred_from_amounts`). The sales contract
  has no refund or void flag, so they say nothing about the cause (refund, void, discount, correction). Lines
  with a negative amount are counted as they are (`negative_line_days`, `negative_line_amount`, sign kept); no
  amount is ever changed.
- A weekday with no sales in ≥ 80% of its last 8 weeks is only **reported** as `possibly_closed_weekdays`, with
  a warning. Its days stay `missing` (`zero_sales` where the source confirms them) until .NET declares the closure. Its
  **forecast** days carry
  `day_status: suspected_closure` (C-015): the number is the model's, not a reliable demand figure. Whether to
  publish no number on those days (review decision 5) waits for Mohamed.
- **Forecast day status (C-015, `ForecastPoint.day_status`):** `declared_closed` (a declared weekly closed day or
  closure date, point 0, method `declared_closed_weekday` / `declared_closure`), `suspected_closure` (above),
  `expected_open` (declared hours, no closure), `schedule_unknown` (no declared hours: nothing is known about the
  day). A declared closure date on a model-served branch now says `declared_closure`, not `model`.
- **Several sales sources on one branch** (F10, corrected after the independent review): a day is confirmed complete
  only when every LIVE source that declares `sales` has delivered it: the earliest `data_until` among sources within
  14 days of the most advanced. A source further behind has ended (a history import) and owes no later day; a source
  without `data_until` neither confirms nor holds back. Both are named in the run's warnings. Provenance lists each
  source with its own `data_until`.
- **Before opening** (F12): with declared hours, a sale before the opening hour does not count as the start of
  trading, so a test sale at 07:00 cannot hide a late start for the short-day rule.
- **Point in time:** each declared closure has a `declared_on` date (if unknown, it counts as known from its own
  date). The backtest uses a closure in a fold only if it was declared by that fold's origin. The actuals use
  every closure. Declared weekly closed days are assumed valid for the whole history (no schedule history yet).
- **Overnight branches** (closes earlier than it opens, e.g. 16:00–02:00): sales before the opening hour belong
  to the previous evening and count as hour 24+.
- Each rule uses only data up to the cutoff, and the partial-day rule compares a day only with earlier days, so
  the same function is safe inside a backtest fold.
- Declared closures and weekly closed days need a .NET endpoint that does not exist yet: see the contract request
  in `dotnet/DOTNET_INTEGRATION.md` §3.6. Until then nothing is ever `closed`.

## F0 data checks

Per branch, on its classified days up to the snapshot's last day:

| Check | Rule | Effect |
|---|---|---|
| Usable days | fewer than 14 `normal` + `zero_sales` days | branch **excluded** (`quality_status: excluded`) |
| Usable days | fewer than 56 | `short_history`: baselines only (F2 will not try models) |
| Recent sales | more than 7 days after the last **usable** day (a genuine zero is usable and resets the count) that are **open** (declared hours, not declared closed) and **complete**, with completeness **confirmed** by the source's `data_until` (`completeness_basis: source_data_until`) | branch **excluded** (closed, or sync broken) |
| Days behind (F7) | 14 (the horizon) or more **open** days (declared closed days do not count) from the last day with **known sales** (usable, or set aside by the cleaning) to the source's confirmed `data_until` | branch **excluded**: no sales since |
| Source behind the tenant (F7) | the source's confirmed `data_until` is 14 days or more before the tenant's present: the latest last-sold day over the tenant's branches, each capped at its own `data_until` and at the day after the snapshot was taken (`BranchMeta.tenant_until`) | branch **excluded**: every forecast day would already be past |
| Days behind, unconfirmed (F7) | the same open-day gap against the tenant's present, without `data_until` (a line dated after the snapshot was taken is a wrong clock and moves nothing) | `quality_status: stale` + warning; still forecast |
| Recent sales, unconfirmed | the same gap, but completeness only **observed**: other branches of the source have data up to that day (`completeness_basis: observed`), which does not prove this branch's data is complete | `quality_status: stale` + warning; still forecast |
| Missing days | more than 20% of the branch's days | warning |
| Possibly closed weekdays, zero-net / negative-net / partial days | any | warning |
| Completeness unknown | no `data_until` and no observed data for the source | warning (genuine zeros cannot be confirmed) |
| Unusual days | robust z-score above 5 against the same weekday (median / MAD, spread floored at 1% of the level) | reported only, nothing removed |

`quality_status` is `excluded`, `stale`, `warning` (any other warning) or `ok`.

**Local time.** `business_date` and the sale `time` are the branch's local values (contract:
`DOTNET_INTEGRATION.md`, "Local time per branch"), and `opens`/`closes` are local too. The engine never converts
time zones, so every date and hour comparison is in the branch's own local time.

## Result contract (`ForecastResult`, `contract_version: forecast.v1`)

- **Money:** every value is in `currency` (the tenant's reporting currency, ISO 4217), with `unit: money`.
- **Provenance:** tenant, snapshot, data window and POS sources (each with its own `data_until`), config hash,
  library versions (with the foundation models on: torch, chronos-forecasting, tirex-2; F13) and, since C-020,
  `calendar_version`. Per branch: source, `data_until` (the earliest of its sales sources, F10), `observed_until`,
  `completeness_basis`, training cutoff and history hash. Where every provenance item lives, and the timestamp
  semantics (`run.created_at` = issue time in UTC; business dates local, without a time zone):
  `docs/handoff/FORECAST_PERSISTENCE.md` §3. Live accuracy scores the forecast **originally issued** for a branch
  and cutoff (earliest `run.created_at`), never a re-issued replacement.
- **Compatibility:** within v1, new optional fields and new enum values (a new `method` or day class) may be
  added. Clients must ignore unknown fields and accept unknown enum values. To make that safe for strict
  deserializers, every enum-like field is exported as a plain `string` with its current values listed in
  `x-known-values` (no JSON Schema `enum`, so no generated C# enum). Removing or renaming a field, or
  changing a type or unit, needs `forecast.v2`.
- **Optional by design:** `lower`/`upper`/`interval_level` until F4, `model` for excluded branches,
  `source_date`/`source_value` for closures and fallbacks, and `backtests` (empty when history is too short).

## Traceability

Every `ForecastPoint` says how it was made: `method` (`last_week`, `earlier_week` when last week's day was not
usable, `declared_closed_weekday`, `declared_closure`, `recent_mean` when that weekday was never usable) with `source_date` and `source_value`,
the exact history day it came from. `ForecastBranch.training_data_hash` is a sha256 of the (date, value, class)
history the model saw; `ForecastResult.provenance` names the tenant, snapshot, data window and POS sources.

## F2 models (`engines/forecast/models.py`, `baselines.py`, `candidates.py`)

One interface: `ForecastModel(name, forecaster, kind, min_history_days, uses_calendar)`. A forecaster gets only the
usable history up to the cutoff and the declared closed weekdays (and, for `uses_calendar` models, the calendar
features as known at the cutoff), and returns one point per future day. Declared closure
dates are applied afterwards, point in time. Shared output rule (`finish`): finite, non-negative, 0 on a declared
closed weekday.

| Model | Kind | Min usable days | How |
|---|---|---|---|
| `naive` | baseline | 14 | last usable value |
| `seasonal_naive` | baseline (**reference**, default) | 14 | last usable same weekday, traced |
| `rolling_average_7d` | baseline | 14 | mean of the last 7 usable values |
| `drift` | baseline | 14 | last value + average daily change (first → last usable day) |
| `weekday_mean_4w` | baseline | 14 | mean of the last 4 usable same weekdays |
| `auto_ets` | candidate | 56 | ETS(A, N or Ad, A) weekly, chosen by AIC |
| `theta` | candidate | 56 | Theta, weekly pattern removed additively |
| `auto_arima` | candidate | 56 | SARIMA(p,0,q)(0,1,1)7 + constant, p, q ∈ {0, 1} by AIC |
| `lightgbm_detrended` | experimental | 98 | LightGBM on sales / level (28-day mean, 14 days back); weekday + same-weekday ratios 14/21/28 days back; direct, no recursion |
| `ridge_fourier` | experimental | 56 | Ridge on a linear trend + 3 weekly sine/cosine pairs, last 84 days |
| `pooled_lightgbm` | candidate (off with `BE_FORECAST_POOLED_LGBM=0`) | 56 | one LightGBM per origin over all the tenant's branches (step 7, below) |
| `chronos3`, `tirex2` | candidate (on by default since 0.14.0, off with `BE_FORECAST_FOUNDATION=0`; needs the `foundation` extra) | 56 | zero-shot foundation models on CPU, mean of the quantiles as the point (step 7b, below) |
| `ensemble` | candidate (on with `BE_FORECAST_ENSEMBLE=1`, off by default) | 56 | equal-weight mean of the best statistical model, `pooled_lightgbm` and the best foundation model (step 7b) |

- **Regular series:** the statistical and ML models need one value per day. A declared closed weekday is 0. Any
  other gap gets the last **earlier** usable value of the same weekday (from before the model's window too), never
  0 and never a later value: forward-fill only (since engine 0.7.2, first released in 0.7.5; 0.7.1 and earlier back-filled). The earlier value
  may come from before the window. A weekday with no value in the whole history is a failed fold (as v0.7.1); one first seen
  inside the window is not filled: the series starts after it. Fewer days than the model's minimum (56; 98 for LightGBM):
  the model is skipped at that origin. A weekday with no usable value of its own in the window, or more than 20%
  filled days in the series it trains on: a failed fold, as in v0.7.1. Known limit (unchanged from v0.7.1): within
  those bounds a long gap is filled with the last value before it; intervals and live accuracy (steps 6, 10) are
  where that shows.
- **Calendar (step 4, engine 0.8.0, `engines/forecast/calendar_features.py`), off by default:** with
  `BE_FORECAST_CALENDAR=1`. It failed the accuracy bar on the public development data (better on Sandwich, worse on
  Recruit overall and on holiday weeks; CHANGELOG), so 0.8.0 gives the same forecasts as 0.7.9. Built from `data/calendar.py`
  (`docs/CALENDAR.md`), point in time: each backtest origin gets the calendar known on that day (a moon-sighting
  override announced later is not used). Dummies: holiday (Founding and National Day in SA; the branch's declared
  public holidays), the day before and after a holiday or Eid, payday (SA only until a tenant declares one), Ramadan,
  last 10 nights, Eid eve, days 1-3, days 4-7 (al-Fitr and al-Adha together). Hijri events only for SA, AE, EG; a
  branch with no country and no declared holidays gets no calendar (models as in 0.7.9).
- **Hijri day flags (engine 0.15.1, C-027):** every point carries `calendar_events` (Ramadan, its last ten nights,
  the Eid eves and Eid days 1-7) and `calendar_status` (`expected` / `confirmed`), whatever `BE_FORECAST_CALENDAR`
  says, as known when the run was issued (`calendar_features.day_flags`). Flags only: the numbers are 0.15.0's. What
  adjusts the number on those days: `docs/CALENDAR.md`, policy.
  - `auto_arima`: regression on the dummies with SARIMA errors (series and dummies weekly differenced, seasonal
    MA(1)); a dummy with fewer than 3 days in the training window is dropped.
  - `auto_ets`, `theta`: day classes. A class (one per day, Eid first, payday last) with at least 3 past days gets a
    factor: the median ratio of those days to the median of the same weekday's normal days in the 8 weeks before.
    Days of such a class are left out of the fit (filled forward, not counted as filled), and the forecast for a day
    of that class is multiplied by its factor. A class without enough history has no factor and stays in the fit.
  - `lightgbm_detrended`: the dummies as features (never day of month); still experimental.
  - Baselines never see the calendar. Off, the config hash has no calendar section.
  - Every backtest row has a `segment` (eid, ramadan, holiday_week, normal), so each kind of day is scored apart.
- **Pooled LightGBM (step 7, engine 0.9.0, `engines/forecast/pooled.py`), on by default**
  (`BE_FORECAST_POOLED_LGBM=0` turns it off): `pooled_lightgbm` is one more **candidate** in every branch's selection (same folds,
  same holdout gate: served only where it beats seasonal naive on the holdout). One LightGBM per origin, fitted on
  all the tenant's branches with the data each had at that origin (usable days only, classified point in time);
  the fit is cached per origin and shared by every branch.
  - Target: the day's value / the branch's mean of its last 28 usable days at the anchor (the origin the row is
    forecast from). Direct multi-horizon: one row per (day, horizon 1-14), horizon as a feature.
  - Features: horizon, weekday, same-weekday lags 14/21/28/35 days and the 7-day mean ending 14 days back (scaled),
    the step 4 calendar dummies (as known at the origin, whether or not `BE_FORECAST_CALENDAR` is on; NaN for a
    branch whose calendar is unknown). No day of month, no branch id. A day without a usable value is NaN in every
    lag (never 0, never filled).
  - Three extra inputs, each with its own switch: `BE_FORECAST_POOLED_TWEEDIE` (**on** by default; Tweedie objective; the
    variance power 1.1-1.5 is chosen per origin, tenant-wide, on the 8 weekly folds ending at least 70 days before
    the origin, so no holdout ever picks it; with fewer than 3 such folds the L2 objective is used);
    `BE_FORECAST_POOLED_HIJRI=1` (off; the value on the same Hijri date one Hijri year back, 354/355 days, and the 7-day
    mean around it, Hijri months as known at the origin); `BE_FORECAST_POOLED_DISTANCE=1` (off; days to the next / since
    the last Eid in Hijri countries, and to / since payday where the payday is known, capped at 45, calendar as
    known at the origin; NaN where unknown).
  - Results and why each switch is on or off: CHANGELOG (engine 0.9.0). Bottom-up tenant totals are scored in the
    step 7 comparison there. The cleaning flags of step 2b are not yet pooled features.
- **Foundation models and ensemble (step 7b, engine 0.10.0), both off by default.**
  - `engines/forecast/foundation.py`, `BE_FORECAST_FOUNDATION=1`: `chronos3` (amazon/chronos-3-small) and `tirex2`
    (NX-AI/TiRex-2-fevbench, the checkpoint that never saw the fev-bench data, which includes Recruit), Apache-2.0,
    revisions pinned. Zero-shot, univariate, CPU: per origin one batch over all branches, each with its usable values
    up to the origin (last 512 days, NaN where a day has no usable value). Point = the model's median; intervals stay
    conformal. No covariates; Chronos-3's text steering is never used. Needs the `foundation` extra
    (`uv sync --locked --extra ml --extra foundation`). Since engine 0.11.0 the Docker image installs it and bakes the
    weights at the pinned revisions into `/opt/hf` at build time (`scripts/fetch_foundation_weights.py`); the
    container runs with `HF_HUB_OFFLINE=1`, so production never calls Hugging Face (`INSTALL_FOUNDATION=false` builds
    without them). Switched on without the extra, the engine warns and runs without them. Never committed.
  - `engines/forecast/ensemble.py`, `BE_FORECAST_ENSEMBLE=1`: the mean of the best statistical model, the pooled
    model and the best foundation model, each chosen at the origin on the branch's last 8 origins of scored days
    known by then. Same gate as every candidate.
  - Results and why both stay off: CHANGELOG (engine 0.10.0). The foundation models win on relative MASE and WAPE on
    both public benchmarks but worsen the bias.
- **Per-branch bias correction (engine 0.11.0), on by default since 0.14.0** (`engines/forecast/bias.py`, off with
  `BE_FORECAST_BIAS=0`).
  After selection, the served model's points (whatever model is served) are multiplied by one factor per branch:
  sum(actual) / sum(forecast) over that model's own backtest rows of the last 8 origins whose windows end by the
  cutoff (point in time), shrunk toward 1.0 by n / (n + 4) origins, capped to ±10%, and 1.0 with fewer than 2
  origins. It never changes which model is served (the holdout gate judges uncorrected candidates); closures stay 0;
  the relative conformal intervals move with the point (their coverage is still validated on uncorrected holdout
  rows). The factor is written into `selection.reason` (no contract change). Parameters fixed before any run.
  Results: CHANGELOG (engine 0.11.0, accuracy round 1, engine 0.14.0).
- **Orders × AOV (step 5a, engine 0.12.0), off by default** (`engines/forecast/decompose.py`,
  `BE_FORECAST_ORDERS_AOV=1`). The net_sales candidate `orders_x_aov` multiplies the orders forecast (the pooled
  LightGBM above, fitted on the tenant's orders) by an AOV forecast (the mean of the last 4 usable same-weekday
  values of net_sales / orders, days with orders > 0 only). Point in time, the same gate as every candidate. A tenant
  without orders gets a warning, and the candidate is skipped. Publishing orders and AOV as their own results is step
  5b (C-002). Results and why it stays off: CHANGELOG (engine 0.12.0).
- **Foundation point (engine 0.13.0), the default since 0.14.0** (`BE_FORECAST_FOUNDATION_POINT=mean`; `median`
  restores the 0.10.0 point): the mean of the 9 quantiles 0.1..0.9 instead of the median. With the bias correction it
  passed accuracy round 1 on both public benchmarks and became the default (Mohamed, 19 Dec). CHANGELOG.
- **Weather (engine 0.13.0), off by default** (`engines/forecast/weather.py`, `BE_FORECAST_WEATHER=1`): four daily
  weather columns for the pooled model from `BranchMeta.weather` (benchmarks only; .NET sends none). No gain on
  Sandwich even with the observed weather (an upper bound). CHANGELOG.
- **Cold start (step 8, engine 0.13.0), off by default** (`engines/forecast/cold_start.py`, `BE_FORECAST_COLD_START=1`):
  a `short_history` branch (14 to 55 usable days) can get its own level x the median weekday profile of the tenant's
  other branches, served only where a tenant gate (the method replayed on other branches cut to the same length)
  beats seasonal naive. Model `cold_start_profile`, status `short_history`, no intervals. Proof:
  `python -m eval.cold_start_proof --dataset <d>`; it helps only the youngest branches (CHANGELOG).
- **Hourly split (step 9, engine 0.13.0): UNSUPPORTED in 0.15.0, off by default** (`engines/forecast/hourly.py`,
  `BE_FORECAST_HOURLY=1`):
  daily point x the branch's hour shares over its last 8 same-weekday usable days (fallback all normal days);
  Ramadan and Eid only from the branch's own such days, otherwise no split with the reason. In-process only
  (`EngineOutput.data["hourly"]`) until `hourly_points` (C-004); no engine consumes it. Proof: `python -m eval.hourly_proof`.
  **Why unsupported (review finding F11, not fixed):** the split takes its Ramadan and Eid day classes from
  `calendar_features.features_for` without `force`, so with the production setting `BE_FORECAST_CALENDAR=0` it gets
  none and would split Ramadan and Eid days with normal-day hour shares, which D12 rules out (the iftar and suhoor
  peaks cannot be guessed). Do not switch `BE_FORECAST_HOURLY` on for a client. It can become supported only when
  (1) the split reads its day classes from the Calendar Context Service whatever `BE_FORECAST_CALENDAR` says, with a
  test that a Ramadan day without the branch's own Ramadan history gets no split; (2) the tenant's own Ramadan and
  Eid hourly history is present; (3) `hourly_points` (C-004) is agreed with .NET; (4) Mohamed approves.
- **Live accuracy (step 10, engine 0.13.0), off by default** (`engines/forecast/accuracy.py`,
  `BE_FORECAST_ACCURACY=1`): scores the forecasts published before the run (read through `RunContext.results_reader`,
  the .NET client's `published_results`; the mock serves it, C-006 pending) on usable days only, with scale and
  seasonal naive from each forecast's own history; summaries per branch, horizon bucket and segment; drift alerts
  (relative MASE above 1 over 28 days, now and a week ago, or coverage outside 70-90%) as `forecast_drift` signals
  with i18n keys. Since 0.14.0 also published as `ForecastAccuracyResult` (C-005, below).
- **Explanations (step 11, engine 0.13.0), off by default** (`engines/forecast/explain.py`, `BE_FORECAST_EXPLAIN=1`):
  per served branch, from code only: model, decision and reason; accuracy to date (live, else backtest holdout,
  labelled); per day the range and the calendar drivers with their past effect at that branch (unknown, never 0,
  without a past occurrence); i18n keys with ar / en templates. In-process only (C-007 pending).
- **Accuracy round 1 (engine 0.13.0), all off by default** (CHANGELOG "Accuracy round 1"). Every feature of a
  pooled training row uses only values up to that row's anchor (day − horizon), as the forecast rows do (test).
  - `BE_FORECAST_POOLED_HGROUPS=1`: a second pooled model for days 1-7 with same-weekday lags 7-28 and the 7-day mean
    ending at the anchor; days 8-14 unchanged. Failed (no better on Sandwich).
  - `BE_FORECAST_POOLED_ROLLING=1`: 28-day mean and spread, 7/28-day mean ratio, same-weekday mean of the last 4
    weeks, as of the anchor. Passed the bar on both benchmarks by a margin inside the noise.
  - `BE_FORECAST_BLEND=1` (`engines/forecast/blend.py`, with `BE_FORECAST_FOUNDATION_POINT=mean`): candidate
    `blend_pooled_foundation` = 0.5 × pooled + 0.5 × the mean of the foundation models, fixed weight, through the
    same backtest and gate. Needs the foundation extra. Passed the bar on both benchmarks.
- **Accuracy round 2 (engine 0.14.0), all off by default** (CHANGELOG "Accuracy round 2"; none passed the bar):
  - `BE_FORECAST_THIEF=1` (`engines/forecast/thief.py`): scales each forecast week of the served daily points toward a
    weekly forecast (a level of the last 1 or 4 weeks, chosen and weighted on the selection folds, capped to ±25%).
  - `BE_FORECAST_INTERVALS_SERVED=1`: conformal scores and the rolling check on the bias-corrected served points
    (each row with the factor known at its own origin). More intervals, coverage about the same.
  - `BE_FORECAST_INTERVALS_CALIBRATION_LEVEL=<0.80..0.95>`: the conformal rank of the 80% intervals (published level
    and acceptance unchanged). At 0.81: fewer intervals, coverage barely higher.
- **Targets orders and AOV (step 5b, C-002, engine 0.14.0), off by default** (`engines/forecast/targets.py`,
  `BE_FORECAST_TARGETS=net_sales,orders,aov`): one `ForecastResult` per target per run. Orders: the same pipeline on
  the daily order count (pooled and foundation models fitted on orders), unit `count`. AOV: forecast net_sales /
  forecast orders per branch-day, no interval and no backtest of its own (said in the branch). No order counts: only
  net_sales, with the reason. On once .NET stores one result per target (CONTRACTS_CHANGELOG).
- **Live accuracy published (C-005, C-006, engine 0.14.0)**: with `BE_FORECAST_ACCURACY=1` the engine reads its
  net_sales forecasts of the last 91 days back with filters (`GET /ai/results/forecasts?target=&issued_from=`) and
  publishes a `ForecastAccuracyResult` to `POST /ai/results/forecast-accuracy`; a failed post is a run warning.
- **Parallel branches (on by default since 21 Dec 2026, Mohamed)** (`engines/forecast/parallel.py`,
  `BE_FORECAST_WORKERS=auto|N`, default `auto`; `1` = serial): branches are forecast in N spawned worker processes. The pools
  are fitted first, once per origin on the weekly grids behind the branches' cutoffs: pooled LightGBM in the workers,
  the foundation models in the parent, loaded once per run and never in a worker. Each worker then runs the same
  `forecast_branch` with those fits and the run's switches. A foundation origin a worker was not given is redone in
  the parent. The published result is the serial run's, field for field (test); not in the config hash. Runs with
  fewer than 8 branches stay serial. `auto`: one core left to the parent, 3 GB for the parent, 0.5 GB per worker (about 0.3 GB measured),
  within the container's memory limit and CPU limit (cgroup v2 `cpu.max`, else v1 quota/period, rounded up; F15).
  A foundation model that fails while the parent redoes a branch sends every branch through the workers again
  without it (F4; it ran serially before). An optional target (orders, AOV) or the live-accuracy step that fails
  leaves the finished net-sales forecast published, with a warning (F5, F6).
- **A failing branch** (serial and parallel; parallel fixed on `fix/pre-launch-hardening`, review finding F1): an
  unexpected error in one branch excludes it with the reason `forecast failed: ...` and a warning; the other branches
  finish. Every branch failing fails the engine. **A dead worker** (killed, out of memory; F2): the branches it had not
  returned are forecast in the parent, each with the warning `a parallel worker stopped`. A pooled origin whose prefit
  fails is fitted on demand by the branch that needs it, as in the serial run.
- **Deterministic:** fixed search spaces chosen by AIC; LightGBM with a fixed seed, one thread,
  `deterministic=True`.
- **Calendar inputs follow the Calendar Context Service (decision 2, 22 Dec 2026):** the countries with Ramadan and Eid
  (Saudi Arabia official; Egypt, the UAE, Kuwait, Qatar, Bahrain, Oman, Jordan on the unverified Umm al-Qura fallback)
  and the announcements that apply (Saudi only, from their timestamp) come from `data/calendar_context.py`. Every model
  takes these inputs only with `BE_FORECAST_CALENDAR=1`, off by default (since 0.16.0, 26 Dec 2026: until 0.15.1
  the pooled model took them whatever the flag said). The points' `calendar_events` and `calendar_status` (C-027)
  are shown whatever it says.
- **Weekly schedules and closures (Task 11, C-017, off: `BE_FORECAST_WEEKLY_CLOSURES=0`):** the proposed .NET tables
  become dated declared closures (from the effective date, known from the publication), so the point-in-time closure
  rules apply unchanged; on synthetic data an undeclared closing day inflated the 14-day total by 16.9%.
- **Planned promotions (Task 10, C-018, off: `BE_FORECAST_PROMOTIONS=0`):** validated, point in time, known-future daily
  inputs; no model uses them yet (in-process only). Missing data is unknown, never "no promotion".
- **Cleaning (step 2b, off by default):** with `BE_FORECAST_CLEANING=1`, three kinds of day are flagged from canonical values and earlier days only, and left out of training:
  - outliers (robust z beyond 3.5 against the same weekday's previous 8 normal days, spread floored at 5%);
  - days before an abrupt, lasting level shift;
  - promotion days, when discounts are present.

  It failed the accuracy bar on the public development data, so it is off.
- **Failures:** a model that cannot forecast at an origin raises `ModelError`. It is counted in that model's
  `failed_folds`, which makes the model ineligible for selection on that branch. Too little regular history
  (`InsufficientHistory`, e.g. a weekday not yet seen at the start of the series) is a **skip**, exactly like a
  usable history under the model's minimum: not counted as failed. Skips happen at the earliest origins, or while a
  weekday first traded late is still new. If skips would leave fewer than 4 shared selection folds, the models that
  skipped are left out of the comparison so the others keep their folds. Any other exception is a bug and is not
  hidden.
- **Same folds:** models with the same history need are scored on exactly the same folds.
  `lightgbm_detrended` needs 98 days, so it has fewer selection folds; F3 must compare models on the folds they
  share.
- **Experimental** models are scored for comparison only and are never served in v1.

### F2 backtest results (demo data only, not a claim for any tenant)

Selection MASE (12 folds; LightGBM 6), then holdout WAPE % (3 folds). Lower is better; seasonal naive in bold.

| Model | Branch 3 sel MASE / hold WAPE | Branch 5 | Branch 8 |
|---|---|---|---|
| naive | 1.778 / 19.28 | 1.103 / 16.02 | 1.492 / 14.04 |
| **seasonal_naive** | **1.336 / 17.06** | **1.104 / 16.60** | **1.522 / 21.94** |
| rolling_average_7d | 1.188 / 13.38 | 0.915 / 11.70 | 1.392 / 19.39 |
| drift | 1.800 / 20.18 | 1.066 / 16.45 | 1.556 / 14.60 |
| weekday_mean_4w | 1.353 / 15.06 | 1.105 / 12.32 | 1.336 / 17.04 |
| auto_ets | 1.405 / 13.56 | 0.947 / 11.64 | 1.369 / 15.01 |
| theta | 1.375 / 14.04 | 0.890 / 11.22 | 1.379 / 15.05 |
| auto_arima | 1.156 / 13.94 | 0.924 / 10.23 | 1.243 / 14.00 |
| lightgbm_detrended | 1.311 / 18.99 | 1.013 / 15.84 | 1.058 / 16.35 |
| ridge_fourier | 1.180 / 13.82 | 0.907 / 9.78 | 1.269 / 15.27 |

On every branch, several models beat seasonal naive on the selection folds. F3 decides which one is served.
Three branches and six months of one public dataset prove nothing for production.

## F3 model selection (`engines/forecast/selection.py`, rule `shared_fold_mase.v1`)

Per branch and target. Deterministic. The final holdout never ranks any model: it is only a pass/fail gate
(CLAUDE.md rule 7). 0.7.8 used it to pick among the simple baselines; the 0.7.8 code review found that tunes on the
holdout and could serve an unstable baseline, so 0.7.9 went back to ranking on the selection folds.

1. **Eligible to serve:** kind `baseline` or `candidate` (experimental models are never served; a
   `short_history` branch allows baselines only), no failed selection fold.
2. **Score:** MASE on the selection rows that every eligible model has (same origins, same days).
3. **Stable:** at least as good as seasonal naive in at least 50% of the shared selection folds.
4. **Choose:** the lowest shared-fold MASE among stable models; ties broken by model name.
5. **Gate:** the chosen model is served only if its holdout MASE is **strictly below** seasonal naive's, on the
   holdout rows both have, with no failed holdout fold. Otherwise the best **stable** baseline on the selection
   folds (if it is not seasonal naive) faces the same gate. Otherwise seasonal naive (the reference) is served.

Fewer than 4 shared selection folds, or no backtest at all (short history): seasonal naive is served.
If the served model cannot fit the live history, seasonal naive is served (`decision: live_fit_failed`).

**Report** (`branch.selection`, contract `ForecastSelection`): the rule id, `decision` (`selected`,
`fallback_baseline`, `seasonal_naive`, `not_backtested`, `live_fit_failed`), the chosen and the served model,
shared fold counts, the holdout MASE of the chosen model and of seasonal naive, and one row per model:
eligibility and why, shared-fold selection MASE, share of folds at least as good as seasonal naive, stability,
rank, and its holdout MASE (reported only, never used to rank).

**Points:** seasonal-naive points keep their trace to a history day. Points from any other served model have
`method: model` (the model is `branch.model`, versioned in `branch.model_version`), and `declared_closed_weekday`
or `declared_closure` where those apply. `forecast_version` is the engine version (`forecast@0.5.0`).

### F3 results (demo data only, not a claim for any tenant)

| Branch | Chosen on selection folds (MASE) | Seasonal naive (selection MASE) | Holdout MASE: chosen vs seasonal naive | Served |
|---|---|---|---|---|
| 3 | auto_arima (1.156) | 1.336 | 1.249 vs 1.524 | auto_arima |
| 5 | theta (0.890) | 1.104 | 0.834 vs 1.238 | theta |
| 8 | auto_arima (1.243) | 1.522 | 1.181 vs 1.856 | auto_arima |

The multi-POS demo tenant has 28 days per branch: no backtest, so seasonal naive is served
(`decision: not_backtested`).

## F5 versioning and publishing (`engines/forecast/versioning.py`)

- **Training lifecycle (audited):** every run refits from scratch, and no fitted model is saved. Per branch:
  each model is fitted at every backtest origin on the data known then; the selected procedure is fitted once
  more on all usable history up to `training_cutoff`, then forecasts. A refit happens only when `.NET` calls
  `POST /internal/runs` (there is no scheduler in the AI service).
- **`training_cutoff`** is the last day the model learned from: the last usable or declared-closed day. When a
  branch's data lags the snapshot (for example `data_until` two days behind), its forecast starts the day after its
  own cutoff, so the days not yet received are forecast at horizons 1, 2, … and never filled in from earlier weeks.
  `training_data_hash` covers exactly the days up to that cutoff. A run warning names each lagging branch.
- **Stored with every result:** per branch `model`, `model_version`, `training_cutoff`, `training_data_hash`,
  every model's backtest metrics, the selection report and the interval report. Per result:
  - `provenance.config_hash`: sha256 of every rule and threshold (data checks, folds, model registry,
    selection rule, interval method);
  - `provenance.libraries`: numeric library versions;
  - `output_hash`: sha256 of `branches` + `points`.
- **Reproducible:** the same snapshot with the same `config_hash` and libraries gives the same `output_hash`
  (tested).
- **Published** by the orchestrator to `POST /ai/results/forecasts`, stored per tenant.
- **Labelled:** `data_origin` comes from capabilities (contract request, `DOTNET_INTEGRATION.md` §3.7). Demo or
  synthetic data gets `validation_label: "DEMO DATA — NOT PRODUCTION VALIDATED"`, also as the first run warning.
  Unknown origin gets its own label. `production_validated` is always `false`.
- **No LLM:** the forecast is computed with no language model. A test checks that importing the pipeline loads
  no LLM package and that no forecast module imports the agent.

## F4 prediction intervals (`engines/forecast/intervals.py`)

**Since engine 0.13.0 the default is `split_conformal_weekday.v2`** (step 6, `BE_FORECAST_INTERVALS_WEEKDAY`, on;
`=0` restores v1 below). The same calibration folds and relative scores, but keyed by (forecast week 1 or 2,
weekday), because a live horizon falls on a fixed weekday; an event segment (holiday week, Ramadan, Eid) gets its
own key with at least 20 scores, else `low_history` (its normal key at 95%: wider, never narrower; named in the
reason, left out of the coverage figure). Accepted after a rolling check on every backtest row of the served model
(none is a calibration row): coverage 70-90% and every weekday with 20+ rows at 60% or more. Same contract fields:
`quantiles` lists the quantile each live horizon gets. Dev results: CHANGELOG (engine 0.13.0).

v1, `split_conformal_relative.v1` (`BE_FORECAST_INTERVALS_WEEKDAY=0`):

For the model each branch actually serves:

1. **Calibration folds:** one origin 3 days before each selection origin, with at least 56 days of history.
   These origins are never used to select a model, and their whole 14-day window ends before the holdout.
   They share training history with the selection folds, so the holdout check below is the unbiased test.
2. **Score:** relative error |actual − forecast| / forecast. Relative, because sales trend upward: absolute
   errors from an older, lower level would make today's intervals too narrow. Forecasts of 0 are left out.
3. **Quantile per horizon:** the ⌈(n + 1) × 0.8⌉-th smallest score of that horizon (finite-sample split
   conformal). With 12 calibration folds that is the 11th of 12. Too few scores means no interval.
4. **Interval:** [max(0, point × (1 − q_h)), point × (1 + q_h)].
5. **Validation:** the same q_h on the served model's holdout forecasts. The holdout never calibrates anything.
6. **Acceptance (agreed tolerance):** holdout coverage within **70–90%** and at least 20 holdout days.
   Otherwise no point gets `lower` / `upper`, and `branch.intervals.reason` says why.

**Report** (`branch.intervals`, contract `ForecastIntervals`): method, level, tolerance, accepted, reason,
calibration folds, the quantile and score count per horizon, holdout days and coverage.

### F4 results (demo data only)

| Branch | Served | Calibration folds | Holdout days | Holdout coverage | Accepted |
|---|---|---|---|---|---|
| 3 | auto_arima | 12 | 42 | 97.6% | no: above 90% |
| 5 | theta | 12 | 42 | 92.9% | no: above 90% |
| 8 | auto_arima | 12 | 42 | 95.2% | no: above 90% |

The intervals are too wide on this data, so the gate rejects them and none are published. Likely causes: 12
scores per horizon make split conformal conservative (expected coverage 11/13 ≈ 85% even when perfectly
calibrated), and the models are relatively more accurate in the later months than in the calibration period.
The method was not changed after seeing the holdout result: doing so would make the holdout a tuning set. A
change (for example more calibration origins per horizon) needs new, unseen data to validate it.

## F1 backtest (`engines/forecast/backtest.py`)

- **Origins:** weekly. The first one has at least 56 days of training. Each training window is everything up
  to its origin (expanding).
- **Holdout:** 6 weekly folds (the last 49 days) when at least 8 selection folds remain before them, else 5
  (42 days) on the same condition, else 3 (the last 28 days at the default horizon, as before 0.7.8). The
  margin of 8 (0.7.9; 0.7.8 used 6) keeps a young branch of 150-165 days on the 3-fold holdout, so skipped folds
  don't drop it below 4 shared selection folds. Selection origins are placed so their whole 14-day window ends before the
  holdout. Holdout origins start the day before it. **F3 selects a model on selection-fold scores only**; the
  holdout is read once, afterwards, to confirm the winner beats seasonal naive. A test rewrites every holdout
  day and checks that no selection score changes.
- **Point in time:** a fold applies only closures declared by its origin.
- **Holdout isolation:** a selection origin whose window reaches the holdout raises an error.
- **Short folds:** an origin with fewer than 14 usable days is skipped. The fold counts reported are the folds
  actually scored. A backtest error in one branch becomes a warning, and the other branches still run.
- **No leakage:** at each origin the day classes are recomputed from data up to that origin. The forecaster
  receives only usable values at or before it, and a forecast dated at or before the origin raises an error.
- **Scoring:** only usable actual days (`normal`, `zero_sales`) are scored. A forecast day's horizon is its
  distance in days from the origin.
  - **WAPE** = Σ|error| / Σ|actual| × 100.
  - **MASE** = mean of |error| / scale. The scale is seasonal naive's in-sample error (pairs of usable days 7
    apart) in that fold's training data.
  - Both are reported per horizon, per split, per branch and per method.
- **Methods backtested:** every model in `models.CANDIDATES` (see F2). The served model is chosen by F3.

### First backtest results (demo data only, not a claim for any tenant)

Coffee chain demo, engine 0.7.7 and earlier: 12 selection folds + 3 holdout folds per branch, horizons 1–14.
Since 0.7.8 the same history gives 9 + 6 folds; holdout WAPE seasonal naive / weekday mean 4w: Astoria 16.63% /
14.93%, Lower Manhattan 16.71% / 14.90%, Hell's Kitchen 20.35% / 16.64%.

| Branch | Method | Selection WAPE | Selection MASE | Holdout WAPE | Holdout MASE |
|---|---|---|---|---|---|
| 3 Astoria | seasonal naive | 17.35% | 1.336 | 17.06% | 1.524 |
| 3 Astoria | weekday mean 4w | 17.56% | 1.353 | 15.06% | 1.349 |
| 5 Lower Manhattan | seasonal naive | 17.31% | 1.104 | 16.60% | 1.238 |
| 5 Lower Manhattan | weekday mean 4w | 17.45% | 1.105 | 12.32% | 0.915 |
| 8 Hell's Kitchen | seasonal naive | 21.35% | 1.522 | 21.94% | 1.856 |
| 8 Hell's Kitchen | weekday mean 4w | 18.84% | 1.336 | 17.04% | 1.439 |

Seasonal naive's ~17–21% matches notebook 03's 17.9%. MASE above 1 means the 14-day-ahead forecast is worse than
a one-week-ahead naive forecast on the training data. That is expected: the data trends upward and the horizon is
longer. The multi-POS demo tenant has 28 days per branch, too short to backtest, so it is `not_backtested`.
