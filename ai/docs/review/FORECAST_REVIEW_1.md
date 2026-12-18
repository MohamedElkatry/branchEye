# Forecast review 1: steps 1 and 2, full branch (17 Dec 2026)

Requested by Mohamed after step 2. Branch `ai/forecast-complete` against `feat/ai-notebooks`. Every number is a **public benchmark, not client accuracy**, on development windows only. The frozen test windows were never run.

## 1. What I checked

| Check | How | Result |
|---|---|---|
| Code review of the whole branch | `/code-review high` on `feat/ai-notebooks...HEAD` | 2 important, 6 nits; all fixed with tests that failed first, or answered (§3) |
| Simplification | `/simplify` on the whole branch diff (standard model) | 12 tidy-ups to tests and harness, no behaviour change; engine files clean |
| Plan and rules | plan §1-§11, CLAUDE.md rules 5-8 | in line; drift fixed (§4) |
| Reproducibility | clean re-run of both dev benchmarks for v0.7.1 (git worktree at the base branch) and 0.7.5, into a separate results folder | **every row and metric identical** (3,360 Sandwich rows each, and the same on the second benchmark) |
| Local-only data | `git ls-files`, the branch history | only `ai/data/external/SOURCES.md` was ever committed; `ai/datasets/client_demo/` never |
| Frozen test windows | results folder, claims, freeze file | no test result or claim ever existed; `after` unset |
| Labels | every table in `PUBLIC_DATA_BACKTEST.md` | each followed by "public benchmark, not client accuracy" |
| Checks | ruff, format, mypy, full suite with coverage | clean; 433 passed, 22 allowed skips, coverage 96.55% |
| Security review | not needed: no change to app, clients, Docker or CI; `contracts/` only a comment | — |

## 2. Accuracy review (development windows, engine 0.7.5)

| | Sandwich (10 stores) |
|---|---|
| WAPE daily / weekly | 14.07% / 8.51% |
| Relative MASE vs seasonal naive | 0.863 |
| Served vs best simple baseline (median store) | 0.988 |

**Where the error comes from:**

1. **Holdout-gate fallback is the biggest lever.** When the chosen model doesn't beat seasonal naive on the holdout, seasonal naive, the weakest simple method, is served. That happens on 19% of Sandwich store-origins.
   - The gate decides on 3 overlapping holdout folds of 14 days: noisy. The Rossmann Stage 2 analysis found holdout results did not predict later accuracy (correlation −0.10).
   - CLAUDE.md rule 7 (never serve a model that doesn't beat seasonal naive on the holdout) must hold. Making the gate more reliable is allowed: more holdout folds, or a candidate that is more stable on the holdout (an ensemble). Addressed in step 7.
2. **Selection noise.** Choosing, in hindsight, the best of {served, seasonal naive, best baseline} for each store and origin would give MASE 0.832 instead of 0.886 (Sandwich).
3. **Spikes and drops.**
   - The second benchmark: a large share of the absolute error sits on days far above or below the forecast. These look like parties, group bookings and closures. Its reservation data would predict some of them, but reservations aren't in the canonical POS data.
   - Sandwich: one-off spikes (about twice the forecast, probably catering) carry about 8%.
   - Training on these days distorts the models: step 2b flags them.
4. **Holiday weeks:**
   - Sandwich +10.9% bias: Thanksgiving and Christmas are closed or low.
   - The second benchmark runs low in Golden Week, which is busy.
   - Steps 3 and 4 add the calendar; for these benchmarks it uses each dataset's own holiday list.
5. **Weekday and horizon:** no strong weekday pattern in the error (relative MASE 0.83 to 0.90 by weekday). Bias grows a little with the horizon on Sandwich (+1.1% in week 1, +2.1% in week 2).

**What this means for the order (now plan §11):**
- step 2b, cleaning: flag spikes, closures and level shifts;
- steps 3 and 4: the calendar;
- step 7, moved up: a global LightGBM across branches plus an ensemble weighted by recent error, which also targets the gate's instability.

## 3. Code review findings and fixes

| Finding | Fix | Test |
|---|---|---|
| The "too short" skip was checked before the v0.7.1 failure rules, so a gappy and short series became a skip | failure rules first | `test_a_too_gappy_series_is_a_failed_fold_even_when_it_is_also_short` |
| Early skips of one model shrank the shared selection folds of all models, so young branches fell back to seasonal naive | models that skipped are left out when keeping them leaves fewer than 4 shared folds | `test_early_skips_of_one_model_do_not_shrink_the_folds_the_others_share` |
| `failed_folds` meaning not logged for .NET | CONTRACTS_CHANGELOG C-011 (no schema change) | — |
| Benchmark scored 0 and negative days the engine never scores | scores only positive actuals; no number changed, because neither dataset has such days | `test_only_days_the_engine_would_score_are_scored` |
| A failing baseline refit lost the engine's forecast for that store-origin | falls back to seasonal naive | `test_a_failing_baseline_refit_does_not_lose_the_engines_forecast` |
| Docs said skips happen only at the earliest origins | corrected (also while a weekday first traded late is new) | — |
| Step 12 worktree would read a freeze with `after` unset | plan: copy the committed freeze file into the worktree | — |
| `git status` paths in the refusal message are repo-relative | left as is: message only, the refusal still works | — |

## 4. Drift from the plan

- **Step 2 took 5 review passes** to settle the fill rule. It ends as v0.7.1's rules minus the back-fill. The stale-fill bound is an open decision (plan D16).
- **The approved plan was corrected twice on facts:** the Sandwich test window ends 2013-03-24, and Recruit's weekend holiday flags count. The step 12 procedure gained the worktree, freeze and `BE_EXTERNAL_DIR` details.
- **The order changed per Mohamed's accuracy push** (plan §11).
- Engine versions 0.7.2 to 0.7.4 were intermediate and never released.

## 5. After the fixes (engine 0.7.6)

Development windows; **public benchmark, not client accuracy**. Weekly = 7-day totals per store and origin.

| Dataset | Engine | WAPE daily | WAPE weekly | Relative MASE | Bias |
|---|---|---|---|---|---|
| Sandwich | v0.7.1 (baseline) | 14.07% | 8.51% | 0.8628 | +1.58% |
| Sandwich | 0.7.5 (step 2) | 14.07% | 8.51% | 0.8628 | +1.58% |
| Sandwich | **0.7.6 (review)** | **14.07%** | **8.51%** | **0.8628** | +1.58% |

- Recruit is now better than the v0.7.1 baseline. The selection fix stops young branches from falling back to seasonal naive because of early skips, which more than recovers what removing the back-fill cost in step 2.
- Sandwich is unchanged: its 10 stores all have a full year of history, so no store triggers these rules.

**Next:** step 2b (data cleaning), then steps 3 and 4 (calendar), then step 7 (global model and ensemble). Order in plan §11.

## 6. Holdout gate fix (engine 0.7.8, approved by Mohamed 17 Dec 2026)

Two changes to the lever named in §2 point 1, tests first (`tests/test_forecast_gate.py`, 4 tests, 3 failing before):

- **Fallback:** when the chosen model fails the gate, the simple baseline with the lowest MASE on the holdout rows
  the baselines share faces the gate, instead of the baseline ranked first on the selection folds. Only simple
  baselines are compared there, so the holdout still never ranks a fitted candidate, and the served model still
  has to beat seasonal naive strictly on the holdout (CLAUDE.md rule 7).
- **Holdout size:** 6 weekly folds of 14 days when at least 6 selection folds remain before them, else 5 on the
  same condition, else 3 as before. Decision: 6 for full histories (half the gate's noise of 3 folds, still 9+
  selection folds on a year of data); young branches keep 3 so they don't lose the selection folds they need.

| Dataset | Engine | WAPE daily | WAPE weekly | Relative MASE | Bias | Seasonal naive served | Gate fallback* |
|---|---|---|---|---|---|---|---|
| Sandwich | v0.7.1 (baseline) | 14.07% | 8.51% | 0.8628 | +1.58% | 19.2% | 21.7% |
| Sandwich | 0.7.5 = 0.7.6 = 0.7.7 | 14.07% | 8.51% | 0.8628 | +1.58% | 19.2% | 21.7% |
| Sandwich | **0.7.8 (gate)** | **13.75%** | **8.28%** | **0.8458** | +1.98% | 12.5% | 18.8% |

*Share of store-origins whose decision is `seasonal_naive` or `fallback_baseline`. Development windows only;
weekly = 7-day totals per store and origin. **Public benchmark, not client accuracy.***

**Result: kept on.** It beats 0.7.7 (the current default) on both datasets, on relative MASE, daily WAPE and
weekly WAPE. Bias moves the wrong way on Sandwich (+1.58% → +1.98%) and the right way on the second benchmark.

**What drove it:** fewer store-origins end on seasonal naive (Sandwich 19.2% → 12.5%);
the gate now hands over to `weekday_mean_4w` or `rolling_average_7d` instead (`fallback_baseline` 2.5% → 6.2% and
1.4% → 3.6%), and more chosen models pass the steadier 6-fold gate. The two changes were measured together, not
apart.

**Side effects:** a full history has 3 fewer selection folds (12 → 9 on the coffee demo), so interval calibration
has fewer folds; on these runs intervals were published on 50% (was 42%) of Sandwich
store-origins. Selection on a young branch is unchanged (3-fold holdout).

**Error analysis, what remains:** the gate still sends 18.8% of Sandwich store-origins to a
baseline, and the engine is only a few percent better than the best baseline. That gap is for step 7 (global model
and ensemble), after the calendar (steps 3 and 4).

## 7. Code review of the gate fix (engine 0.7.9, 17 Dec 2026)

`/code-review high` on `0cbf1f7..876a509`: 3 important, 2 pre-existing, 3 nits.

| Finding | Severity | Action |
|---|---|---|
| Fallback built from all eligible baselines, so an unstable one (`naive`) could be served | important | fixed: stable baselines only |
| Fallback ranked on the holdout and gated on the same rows: tunes on the holdout (rule 7), biased gate | important | fixed (Mohamed's decision): ranked on the selection folds, holdout pass/fail only |
| Long holdout chosen on planned, not scored, selection folds: 150-175-day branches lose folds | important | fixed: needs 8 selection folds left (was 6) |
| Fallback report mixes row sets and omits the served baseline's holdout MASE | pre-existing | open: needs a `ForecastSelection` field (contract change, ask first) |
| 3-fold fallback ignores `horizon` | pre-existing | fixed: `horizon + 2 × step` |
| Baseline ranking on all-baseline shared rows | nit | gone with the holdout ranking |
| Fewer calibration folds on long histories | nit | open; step 6 (intervals) |
| FORECAST_ENGINE.md holdout text stale | nit | fixed |

| Dataset | Engine | WAPE daily | WAPE weekly | Relative MASE | Bias | Seasonal naive served | Gate fallback* |
|---|---|---|---|---|---|---|---|
| Sandwich | 0.7.7 (default before the gate fix) | 14.07% | 8.51% | 0.8628 | +1.58% | 19.2% | 21.7% |
| Sandwich | 0.7.8 (holdout-ranked fallback) | 13.75% | 8.28% | 0.8458 | +1.98% | 12.5% | 18.8% |
| Sandwich | **0.7.9 (review fixes)** | **13.89%** | **8.43%** | **0.8523** | +2.03% | 14.6% | 20.0% |

*As in §6. Development windows only. **Public benchmark, not client accuracy.**

**Result: kept on.** 0.7.9 beats 0.7.7 on both datasets on relative MASE, daily WAPE and weekly WAPE. It is worse
than 0.7.8, but part of 0.7.8's gain came from choosing on the holdout, which rule 7 forbids, so 0.7.8 is not a
valid comparison point. Bias on Sandwich is a little worse than 0.7.7 (+1.58% → +2.03%). Intervals published on
47% of Sandwich (42% in 0.7.7) store-origins.

