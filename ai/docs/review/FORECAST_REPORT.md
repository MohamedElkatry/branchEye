# Forecast engine: final report (FORECAST_COMPLETE.md §11, step 12, engine 0.13.0)

**Every number here is a public benchmark, not client accuracy.** Sandwich Analytics Part II (CC BY 4.0, 10 stores)
is the only dataset with numbers here. For the second benchmark (Recruit, Kaggle competition data, internal
evaluation only) this report gives pass/fail only: no figures, no store ids. Nothing here is evidence about a
BranchEye client. Live accuracy on a real tenant (step 10) does not exist yet.

## 1. Frozen test window (run once per key)

The keys are in `eval/benchmarks/test_freeze.json`: `before` = v0.7.1 `0.7.1-02aaef1f-812906e3`, `after` = the final
engine `0.13.0-c0ceb7a2-500703a6` (default switches). Each key ran once per dataset, from a pinned worktree at
that key:

    python -m eval.forecast_benchmark run --dataset sandwich --part test --final
    python -m eval.forecast_benchmark run --dataset recruit  --part test --final
    python -m eval.final_suite        # the checks below; results file data/external/results/final/suite.{json,md} (git-ignored)

No tuning happened after the freeze. The numbers below are reported as they came out.

### Sandwich, test window, branch-day level (public benchmark, not client accuracy)

Baseline: seasonal naive on the same rows (relative MASE below 1 = better). 10 stores, 100 store-origins, 1,400
scored days; 95% bootstrap over stores.

| engine | relative MASE | WAPE % | bias % | weekly WAPE % | holiday-week rel. MASE | 80% coverage | intervals published |
|---|---|---|---|---|---|---|---|
| v0.7.1 (before) | 0.8478 [0.806, 0.898] | 14.43 | −5.85 | 10.55 | 0.788 | 0.732 | 57% of days |
| 0.13.0 (after) | **0.8349** [0.790, 0.897] | **14.18** | −5.69 | 10.41 | 0.779 | 0.724 | **100% of days** |

### Sandwich, levels x grains, 0.13.0 (public benchmark, not client accuracy)

The chain level is the sum of the 10 stores per day. The week grain is the day 1-7 and day 8-14 totals of each
forecast. Ratio = |error| of the engine / |error| of seasonal naive on the same rows.

| level x grain | n | WAPE % | bias % | ratio vs seasonal naive |
|---|---|---|---|---|
| branch x day | 1,400 | 14.18 | −5.69 | 0.846 |
| branch x week | 200 | 10.41 | −5.69 | **1.164** |
| chain x day | 140 | 8.40 | −5.69 | 0.865 |
| chain x week | 20 | 7.15 | −5.69 | **1.289** |

## 2. Final suite: pass / fail

| check | Sandwich | second benchmark |
|---|---|---|
| A1 relative MASE < 1 (branch-day) | PASS | PASS |
| A2 most stores beat seasonal naive | PASS (9 of 10) | PASS |
| A3 chain-day **and** branch-week below seasonal naive | **FAIL** (chain-day passes, branch-week 1.164) | PASS |
| A4 \|bias\| ≤ 5% (branch-day) | **FAIL** (−5.69%) | PASS |
| A5 80% coverage within 70-90% | PASS (0.724) | PASS |
| A6 no worse than v0.7.1 on the same window | PASS | PASS |
| A7 dev: default forecasts equal 0.11.0 (max point difference 0.0) | PASS | PASS |
| E1 frozen keys, test window run once per key | PASS | PASS |
| E2 no failed store-origin | PASS (0 of 100) | PASS |
| L1 every scored day after its origin, inside its window | PASS | PASS |
| L2 live re-run with post-origin data x10 leaves the forecast unchanged (3 samples) | PASS | PASS |

L2 was checked against a planted leak during development: it caught it (commit 2bae650).

### What the two failures mean

- **Bias (A4).** On the Sandwich test window both engines under-forecast by about 5.7-5.9%. v0.7.1 shows the same
  bias, so it comes from the window's level being above the recent history, not from a 0.13.0 change. The bias was
  +2.0% on the dev windows. The per-branch bias correction (`BE_FORECAST_BIAS`, step 7c) stays off: it cost relative
  MASE everywhere on dev. Live accuracy (step 10) is what should drive a bias decision on a real tenant.
- **Weekly totals (A3).** Daily errors beat seasonal naive. Over a 7-day total, though, seasonal naive's daily errors
  largely cancel, while the engine's under-forecast adds up. So at the week grain the engine loses on Sandwich
  (branch 1.16, chain 1.29). This holds on 10 stores, 100 store-origins and 20 chain weeks; the second benchmark
  passes at every level. A user who plans by week totals should not rely on the Sandwich evidence alone.

Neither failure was fixed: the test window is spent and rule 7 forbids tuning on it.

## 3. Development windows (where every decision was made)

The 0.11.0 reference is `sandwich_dev_net_sales_0.11.0-77daf9bc-9601c5b4`: rel. MASE 0.8516 [0.8345, 0.8700],
WAPE 13.87, bias +2.03, coverage 0.769. Commands and the full tables are in the CHANGELOG, one entry per part. A
change stays on by default only if it beats 0.11.0 on both datasets (§11.2), or if Mohamed decided otherwise.

| change | switch | Sandwich dev (public benchmark, not client accuracy) | second benchmark | default |
|---|---|---|---|---|
| Foundation median / +bias / mean of quantiles | `BE_FORECAST_FOUNDATION`, `BE_FORECAST_BIAS`, `BE_FORECAST_FOUNDATION_POINT` | rel. MASE 0.8236 / 0.8279 / 0.8194 | better rel. MASE, worse bias | **off** (Mohamed) |
| Weather (observed: an upper bound) | `BE_FORECAST_WEATHER` | 0.8516 → 0.8523 | no weather data | **off** |
| Step 6 weekday intervals | `BE_FORECAST_INTERVALS_WEEKDAY` | points identical; intervals published 47.0% → 66.0%, coverage 0.769 → 0.761 | better | **on** (Mohamed) |
| Step 8 cold start | `BE_FORECAST_COLD_START` | beats the weekday mean only at 7 days (0.940); beats seasonal naive at every length | same pattern | **off** |
| Step 9 hourly split | `BE_FORECAST_HOURLY` | 14 of 14 trading hours beat seasonal naive; WAPE 33.99 vs 43.38 | no sale times | **off** (no contract, C-004) |
| Step 10 live accuracy, drift signals | `BE_FORECAST_ACCURACY` | mock only | n/a | **off** (C-005, C-006) |
| Step 11 explanations (ar/en keys) | `BE_FORECAST_EXPLAIN` | mock only | n/a | **off** (C-007) |

## 4. Trust and evidence

- Tests: 630 passed, coverage 95.44%. *(Note, 26 Dec 2026: the skipped and failed counts of this run were not
  recorded, here or in commit `0aa0fed`, so they are unknown, not zero.)* ruff, ruff format and mypy are clean. A security review of the diff since 0.11.0
  found no high-confidence issue. One open dependency: .NET must enforce the tenant scope on
  `GET /ai/results/{kind}` (C-006).
- The benchmark key is version, config hash and source fingerprint. A source change during a run voids it. Test
  claims sit in `data/external/results/.claim-*` (git-ignored).
- The harness reproduces the saved v0.7.1 dev rows exactly, so "before" is the real v0.7.1 engine.
- Ramadan and Eid handling (calendar, hourly Ramadan/Eid shares) is **proven only on synthetic data**: neither
  public dataset is Saudi.

## 5. Not done, or waiting on others

- **5b** (publish orders and AOV, C-002): held for a .NET decision.
- Contracts C-002 … C-007: pending with .NET. Hourly points, live accuracy and explanations stay in-process until then.
- Docker: the image was not rebuilt and the in-image smoke test was not re-run for 0.13.0 ("ask before Docker changes").
- Cold start: gated against seasonal naive, not the best baseline. Branches with 7-13 days of history are excluded
  (Mohamed's decision).
- `get_forecast` horizon: the tool schema still says ≤ 28 days, as `DOTNET_INTEGRATION.md` does. Changing it is a
  contract change for .NET.
