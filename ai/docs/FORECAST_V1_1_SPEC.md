# Forecast engine V1.1: implementation specification

**Status: proposal for review. Nothing here is implemented.** Evidence: `eval/rossmann_stage2_report.md` and
`eval/rossmann_stage2_error_analysis.md`.

## 1. Goal and limits

The engine picks the forecasting approach that fits each branch, from measured performance. A simple baseline is the
default and a perfectly good result. A statistical model replaces it only on clear, lasting evidence.

| In scope | Out of scope |
|---|---|
| Baseline-first selection, reliable use of statistical models, closed days, weekday-aware intervals, steadier coverage check | New models, LightGBM / XGBoost / TimesFM work, promotion or holiday features, schedulers |

`lightgbm_detrended` and `ridge_fourier` stay as they are: scored for comparison, never served.

## 2. Where this fits in the five-stage architecture

| Stage | Today | This spec |
|---|---|---|
| 1. Scope & contracts | Branch × day, `net_sales` only; `forecast.v1` | Optional report fields only |
| 2. Ingestion & feature preparation | Snapshot, quality gate, marts, day classes, closures | Closed days in intervals |
| 3. Layered forecasting models | One model interface, 10 registered models | No change to the models |
| 4. Backtesting & intervals | Rolling backtest, selection, conformal intervals | **Main work** |
| 5. Serving, monitoring & retraining | Versioned publishing; refit on every run | Version bump; no monitoring yet |

**Gap: order count.** Distinct order count is a primary V1 target, but the engine forecasts revenue only. The input
exists (`branch_daily.orders`). The engine's target is fixed to `net_sales`, and the contract's unit is money with a
required currency. Rossmann cannot validate it either: it has customer counts, not orders. Proposal: a separate
phase after this one, so each target gets its own backtest on a stable selection rule.

## 3. What the evidence says

| Finding | Number | Consequence |
|---|---|---|
| Models replace the baseline on near-ties | median backtest lead 0.009 MASE | require a clear lead |
| Small leads do not last | up to 0.02: later gain -0.004, won 40% | same |
| Large leads can be real | over 0.05: won 64%, but one store only | more development stores needed |
| The 3-fold holdout does not predict | correlation -0.10 | do not rely on it as the main safeguard |
| A weekly closed day blocks all intervals | 72 of 90 runs | closed days must not need a quantile |
| Horizons calibrated on the wrong weekday | Monday coverage 50% (target 80%) | key scores by weekday |
| The coverage check is noisy | about 45% rejected with weekday matching | use more folds |

## 4. Design

Values marked **(D)** are chosen on development data from the short lists in section 6, then frozen. None is tuned on
Stage 2 results.

### 4.1 Baseline-first selection (rule `baseline_first.v1`)

1. **Default:** the stable baseline with the lowest MASE on the selection folds all eligible baselines share.
   "Stable" keeps today's meaning. Seasonal naive stays the reference and the last resort.
2. **Challenger:** each eligible statistical model is compared with the default, in pairs, on the folds both have.
3. **Switch:** the challenger is served only if it passes every test in 4.2. Otherwise the default is served.
4. **Holdout:** the default no longer has to beat seasonal naive on 3 folds. That gate replaced the baseline in 3
   Stage 2 runs, at an average cost of 0.07 MASE. For a challenger the holdout can only block: it must beat the
   *default* there. This only ever moves the choice towards the baseline.

Too few folds (fewer than 4, as today): seasonal naive.

### 4.2 Reliable statistical model selection

| Test | Rule | Why |
|---|---|---|
| Enough evidence | at least 26 shared folds | half a year of weekly origins |
| Size | mean MASE at least `MIN_GAIN` **(D)** below the default's, as a share of it | near-ties stay on the baseline |
| Confidence | paired t value at least `MIN_T` **(D)**, corrected for overlapping folds | a lead must exceed its own noise |
| Persistence | better in at least 3 of the last 4 blocks of 6 folds | the lead must still exist today |

If several challengers pass, the lowest shared-fold MASE wins, ties by name. `MIN_T` starts at 2.0 because three
challengers are tried per branch.

**Eligibility:** today one failed fold anywhere in the history removes a model. Proposed: no failed fold in the last
52 origins, with failures before that simply not shared. Pairwise comparison also means one model's gaps no longer
shrink another's folds.

**Consequence to accept:** a branch with under about nine months of data always gets a baseline.

### 4.3 Closed-day handling

| Case | Point | Interval | Effect on the other days |
|---|---|---|---|
| Declared weekly closed day | 0 (as today) | [0, 0], no quantile needed | none |
| Declared closure date | 0 (as today) | [0, 0] | none |
| Weekday never usable, **not** declared | as today | none for that day, reason reported | none |
| Any other open day without a quantile | as today | none for the branch (as today) | all rejected |

- The third case is the current production reality: .NET does not send closures yet (`DOTNET_INTEGRATION.md` §3.6).
  The engine still never infers a closure. The existing `possibly_closed_weekdays` warning stays.
- `forecast_points` looks a quantile up for every horizon today, so it must accept days without one.
- **Backend dependency:** points on undeclared closed days stay wrong until .NET declares them. Reading §3.6 is a
  separate, small work package once that contract is agreed. A start date for `closed_weekdays` should be added to
  the request: today a weekly closure is assumed for the whole history.

### 4.4 Weekday-aware calibration (method `split_conformal_relative.v2`)

- Keep the dedicated calibration origins, 3 days before each selection origin.
- Group scores by **(forecast week 1 or 2, weekday of the target day)** instead of by horizon. Each live day looks up
  its own week and weekday.
- Keep the relative score, the finite-sample quantile and the 80% level.
- The report still lists one quantile per `horizon_days`, so the contract does not change.

Checked on development data with the existing scores: Monday coverage goes from 50% to 83%, and every weekday lands
between 74% and 83%. Known compromise: the lead time of a score can differ by a few days from the live one.

### 4.5 More reliable coverage evaluation

Replace the single 3-fold check by a **rolling check** over past origins. At each one, quantiles use only calibration
days already finished, then score that origin's 14 days.

| Rule | Value |
|---|---|
| Folds evaluated | the latest `COVERAGE_FOLDS` **(D)**, holdout folds included |
| Calibration before the first one | at least 12 folds |
| Overall coverage | 70% to 90%: the band you already agreed |
| Each weekday | at least 60%, where it has 20 or more scored days |
| Not enough folds | no intervals, with the reason |

- The weekday floor matters: average coverage of about 73% hid Mondays at 50%.
- The holdout coverage is still reported on its own, as information.
- **Caveat:** these folds also helped select the model, so coverage may look slightly too good. The new frozen
  evaluation measures the real figure.
- **Consequence to accept:** with 13 evaluated folds a branch needs about 8 months of data, with 26 about 11.

## 5. Modules

| Module | Reuse | Change |
|---|---|---|
| `baselines.py`, `candidates.py`, `models.py`, `metrics.py` | as is | none |
| `data_checks.py`, `closures.py` | as is | none (§3.6 reader later) |
| `backtest.py` | fold plan, leak-free scoring, holdout | none expected |
| `selection.py` | eligibility, shared folds, report | **new rule:** default, pairwise tests, block-only holdout |
| `intervals.py` | calibration origins, conformal quantile, scores | **weekday key, closed days, rolling check** |
| `engine.py` | orchestration | pass closed days and folds to calibration; points without a quantile; version 0.8.0 |
| `versioning.py` | hashing | add the new constants to `config()` |
| `contracts/results.py` | `forecast.v1` | optional fields only (below), then regenerate the exports |
| `data/`, `engines/metrics`, publishing | as is | none |
| `eval/rossmann_error_analysis.py` | paired t value, walk-forward and rolling coverage logic | stays as the record; shared logic moves into the engine with tests |
| `eval/forecast_rossmann.py` | scoring and fingerprints | **must not change**; the new evaluation gets its own runner |

**Optional contract fields:** on the selection report, `default_baseline` and per candidate `gain`, `t_value`,
`recent_blocks_won`; on the interval report, `coverage_folds`, `rolling_coverage` and `weekday_coverage`. One new
`decision` value, `baseline_default`. All are allowed within `forecast.v1`; .NET must ignore unknown ones.

**Freeze side effect:** any engine change makes the Stage 2 freeze check fail, which is its job. Notebook Part C calls
that check, so it must first be changed to show the saved fingerprint instead. Commit (and ideally tag) Stage 2 before
the first engine change.

## 6. Development protocol

| Data | Use |
|---|---|
| Rossmann 2015-06-20 to 07-31, any store | **spent: never used again** |
| 15 Stage 2 stores + 30 new development stores (10 of them open 7 days), up to 2014-12-31 | development |
| Unseen stores, 2015-01-02 to 2015-06-15 | reserved for the new frozen evaluation |

More seven-day stores are needed because the only large, lasting lead came from one of them.

Selection and interval rules run on saved fold errors, so variants can be compared without refitting any model. At
each past date a rule sees only finished folds, then is scored on the next 14 days.

| Choice | Options compared, no others |
|---|---|
| Selection | current rule · always the best baseline · baseline-first |
| `MIN_GAIN` | 2%, 5% |
| `MIN_T` | 2.0, 2.5 |
| `COVERAGE_FOLDS` | 13, 26 |

**Decision rules, fixed now:**
- Baseline-first is adopted only if it beats "always the best baseline" on average **and** wins at least 60% of the
  runs where it switches. If not, V1.1 serves the best baseline and statistical models stay comparison-only.
- If two settings are within 0.002 MASE, take the stricter one.
- `COVERAGE_FOLDS`: the option that rejects fewer checks in simulations where true coverage is 80%; if within 5
  points, take 13, because branches get intervals sooner.

## 7. New frozen evaluation

| Item | Proposal |
|---|---|
| Stores | 60 unseen: 45 with a weekly closed day, 15 open 7 days (915 unseen stores have complete data) |
| Origins | 11, every 15 days from 2015-01-02 to 2015-06-01: windows do not overlap and every weekday is an origin |
| Runs | 660 engine runs, about 75 minutes of computing at Stage 2 speed |
| Freeze | same fingerprints as Stage 2, before any result exists; run once |

| Declared in advance | Pass |
|---|---|
| Engine vs best baseline | upper end of the 95% interval (stores resampled) at most +0.01 MASE |
| Published intervals | overall coverage 70% to 90%, every weekday at least 60% |
| Interval availability | reported; target at least half of the runs |

Results are weighted to the real share of seven-day stores, and shown for both groups.

**How independent is it?** The stores are new. The dates are not fully new: the error analysis looked at the 15
development stores through 2015-06-19, and all stores share one promotion calendar. It is good evidence about the
rules, not a production claim. Only a second retailer, or a real BranchEye tenant, can support that.

## 8. Implementation plan

Each step is verified and shown to you before the next. Nothing is committed without your approval.

| Step | Work | Done when |
|---|---|---|
| 0 | Commit Stage 1 and 2; make notebook Part C independent of the live engine | notebook runs; Stage 2 results unchanged |
| 1 | Development folds for the 45 stores and the rule comparison harness | replaying today's rule matches the engine's own choices |
| 2 | Closed-day handling | a closed Sunday no longer blocks the other 12 days |
| 3 | Weekday-aware calibration | synthetic Monday-error test passes; horizon-only version fails it |
| 4 | Rolling coverage check | no future day can change a past check |
| 5 | Baseline-first selection and its four tests | near-tie stays on the baseline; clear lasting lead switches |
| 6 | Choose the **(D)** values by section 6; contracts, docs, version 0.8.0 | full checks pass; choices documented |
| 7 | Freeze, then run the new evaluation once | report shown to you |

**Tests to keep:** every leakage, determinism, tenant isolation and no-LLM test. Tests that describe the old gate or the
per-horizon quantile change together with the rule, and will be listed in the step's diff.

**Risks**

| Risk | Handling |
|---|---|
| Baseline-first never switches | acceptable, by your principle; reported as such |
| Fewer branches qualify for intervals | reasons and counts are reported; section 4.5 states the history needed |
| Rules fitted to one retailer | short option lists, decision rules fixed here, second dataset before any production claim |

## 9. Decisions needed from you

1. **Holdout:** may the default baseline skip the 3-fold holdout gate (4.1)?
2. **Coverage:** may the rolling check replace the 3-fold check, keeping your 70% to 90% band (4.5)?
3. **Evaluation data:** are unseen Rossmann stores enough for V1.1, or should we wait for a second retailer (7)?
4. **Order count:** a separate phase after V1.1 (2)?
