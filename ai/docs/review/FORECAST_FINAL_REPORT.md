# Forecast engine: final report (engine 0.14.0, 20 Dec 2026)

Covers everything after the step 12 report (`FORECAST_REPORT.md`, engine 0.13.0): accuracy rounds 1 and 2, the
0.14.0 defaults, step 5b with the AI side of C-002 / C-005 / C-006, the production-readiness checks and the final
review. Every accuracy number here is a **public benchmark, not client accuracy**. The second public benchmark is
reported as pass / fail only (repo rule). All numbers come from **dev windows**. The frozen test window was spent at
step 12 and was not rerun, so the final engine has **no test-window number** of its own.

## 1. Accuracy: v0.7.1 vs 0.13.0 vs final (0.14.0)

Command: `python -m eval.forecast_benchmark run --dataset <d> --part dev`, default switches, run from a git worktree
pinned at each commit. Keys: `0.7.1-02aaef1f-812906e3`, `0.13.0-c0ceb7a2-500703a6`, `0.14.0-5ee897b8-d300e6ce`.

The final code (commit 9dfb961, after the review and simplify passes) was rerun on Sandwich dev from a fresh pinned
worktree. It gives the same rows as `0.14.0-5ee897b8-d300e6ce` (section 6).

**Sandwich, dev windows (public benchmark, not client accuracy)**

| | v0.7.1 | 0.13.0 | **final 0.14.0** |
|---|---|---|---|
| relative MASE vs seasonal naive (lower is better) | 0.8628 | 0.8516 | **0.8224** |
| WAPE % | 14.07 | 13.87 | **13.35** |
| bias % | +1.58 | +2.03 | **+1.02** |
| weekly WAPE % / ratio to seasonal naive's weekly WAPE | 8.51 / 1.028 | 8.42 / 1.018 | **7.80 / 0.942** |
| 80% interval coverage (target 0.78-0.82) | 0.775 | 0.761 | 0.777 |
| relative MASE, days 1-7 | 0.844 | 0.834 | **0.809** |
| relative MASE, days 8-14 | 0.882 | 0.869 | **0.836** |

**Second public benchmark, dev windows (pass / fail only)**

| check | final vs v0.7.1 | final vs 0.13.0 |
|---|---|---|
| relative MASE better | pass | pass |
| WAPE better | pass | pass |
| abs(bias) no worse by more than 0.5 points | pass | pass |
| weekly WAPE below seasonal naive's | pass | pass |
| 80% coverage in 0.78-0.82 | pass | pass |
| relative MASE better, days 1-7 and 8-14 | pass | pass |

Reading the tables:
- On Sandwich dev the final engine beats both earlier engines on every point metric and on both horizon halves.
- Week totals now beat seasonal naive on Sandwich dev (0.942). That was one of the two step 12 test-window
  failures. Whether it holds on a test window is unmeasured.
- The other step 12 failure was the Sandwich test-window bias (−5.7%). It is a level shift inside the test window
  and cannot be checked on dev. The dev bias is +1.02%.
- Sandwich interval coverage is 0.777, just under the 0.78-0.82 target. Section 4 covers it.

## 2. What is on by default, and why

| switch | default | why |
|---|---|---|
| Foundation candidates (`BE_FORECAST_FOUNDATION`, Chronos and TiRex) with the mean-of-quantiles point (`..._POINT=mean`) | **on** since 0.14.0 | Mohamed's decision after round 1 (B): the best single change on Sandwich, better on the second benchmark, abs(bias) within 0.5 points |
| Per-branch bias correction (`BE_FORECAST_BIAS`) | **on** since 0.14.0 | part of B (same decision) |
| Weekday intervals, pooled LightGBM and the other 0.13.0 defaults | on | unchanged from 0.13.0 (`FORECAST_REPORT.md`) |
| Round 1 A / C / D (`POOLED_HGROUPS`, `BLEND`, `POOLED_ROLLING`) | off | A fails; B + C + D does not beat B on Sandwich (0.8301 vs 0.8224) |
| Round 2 A, weekly reconciliation (`BE_FORECAST_THIEF`) | off | worse on both benchmarks |
| Round 2 B, intervals calibrated on the served points (`BE_FORECAST_INTERVALS_SERVED`) | off | coverage 0.774 on Sandwich (below 0.78; baseline 0.777), though it puts intervals on more days |
| Round 2 B2, calibration rank (`BE_FORECAST_INTERVALS_CALIBRATION_LEVEL`) | off | coverage 0.779 and a quarter fewer intervals on Sandwich |
| Cold start (`BE_FORECAST_COLD_START`) | off | 7-13 days of history: wins on Sandwich WAPE, but bias on the second benchmark is worse by more than 0.5 points; 14 days: loses on Sandwich |
| Targets `orders`, `aov` (`BE_FORECAST_TARGETS`) | off | built (C-002); turn on once .NET stores one result per target |
| Live accuracy publishing (`BE_FORECAST_ACCURACY`) | off | built (C-005 / C-006); turn on once .NET serves both endpoints |
| Hourly split | off | proof passes; no contract (C-004) |

Round 2 big-miss analysis (D, nothing changed): Sandwich's days missed by 50% or more sit on holidays and around
closures. The second benchmark's are spread evenly across day types. The next accuracy lever is
closure-neighbourhood and holiday handling, not more models (CHANGELOG, round 2).

## 3. Runtime (192 synthetic branches)

`python -m eval.runtime_scale --branches N --days 730` uses seeded synthetic sales lines and runs the whole engine
with the 0.14.0 defaults.

| where | branches | wall time | per branch | peak memory |
|---|---|---|---|---|
| host (Apple M5 Pro, 18 cores) | 2 | 145 s | 72 s | 1.8 GB |
| host | 8 | 509 s | 64 s | 1.8 GB |
| image, `--network none` (Docker VM: 18 CPUs, 7.7 GiB) | 192 | **not finished after 4 h**; stopped | | 1.9 GiB, flat |

- Time grows linearly with branches, about **1 minute per branch with 2 years of history**. Memory stays flat.
- On the host, 192 branches would take about 3.4 h. In the Docker VM the run had not finished after 4 h.
- One branch's time, profiled (2 branches):

  | step | seconds per branch |
  |---|---|
  | pooled LightGBM fits, power choice per origin | about 24 |
  | auto_arima's state-space fits | about 18 |
  | Chronos inference, every backtest origin | about 12 |
  | conformal calibration | about 10 |

- Serially, branches run one after another. Each step's cost is model work on every backtest origin.

### Parallel branches (`BE_FORECAST_WORKERS`, built 21 Dec 2026, on by default: `auto`)

`python -m eval.runtime_scale --branches N --days 730 --workers W` in the image, `--network none` (Docker VM: 18 CPUs,
7.7 GiB; `auto` gives 9 workers there). Synthetic data, so these are runtime numbers only, not accuracy.

| branches | workers | wall time | per branch | container memory peak | output_hash |
|---|---|---|---|---|---|
| 4 | 1 (under 8 branches always serial) | 248 s | 62 s | 1.5 GB | |
| 24 | 1 | 1460 s | 60.8 s | 1.8 GB | `3c90e0c6…` |
| 24 | auto (9) | **587 s** | 24.5 s | 3.5 GB | `3c90e0c6…` (identical) |
| 192 | auto (9) | **not finished at the 90-minute cap**; stopped | | 4.7 GB, below the 7.7 GiB limit | |

- 24 branches: 2.5 times faster, identical output. Of the 587 s, 462 s were the foundation models in the parent; the
  branches in the workers took 120 s.
- **What limits 192:** Chronos inference. It runs in one process (the parent, 8 torch threads) at about 0.1 s per
  branch per origin, over about 205 weekly origins. For 192 branches that is over an hour before any branch is
  forecast, and more workers do not shorten it. The run was still in that phase at 70 minutes; the branch phase
  (192 branches on 9 workers, about 15-20 minutes from the 24-branch rate) comes after it.
- **Decision (Mohamed, 21 Dec 2026): accepted.** Over 90 minutes for 192 branches is acceptable for the nightly
  run; the 192 timing is not rerun. Speeding up Chronos is a **post-launch item**: split the foundation origins
  across processes. That moves torch into the workers
  (more memory per worker) and must keep Chronos's output identical when it runs with fewer threads, which is not
  yet checked. Other options are fewer foundation origins (a product change: it changes the backtest) or a GPU.
- A bug found while measuring, fixed with a test: the workers' one-thread limit was set before scipy and LightGBM
  loaded, so on Linux each worker still ran 18 BLAS threads and 24 branches did not finish in 90 minutes. On the
  Mac host the same run took 370 s with 12 workers, because scipy uses Apple's own maths library there.
- Today: with `BE_FORECAST_WORKERS=auto`, 24 branches take under 10 minutes and 192 branches take over 90 minutes,
  which Mohamed accepted for the nightly run.

## 4. Intervals with the final served model

- **Sandwich dev:** 80% coverage 0.777, intervals on 69.4% of scored days. This misses the 0.78-0.82 target by
  0.003.
- **Second benchmark:** coverage is in the band (pass).
- Round 2 tried two calibration fixes (B and B2). Neither reached 0.78 on Sandwich without losing intervals. The
  under-coverage is on later days: a shift between the calibration and forecast periods, not a too-low rank.
- On the Sandwich test window at step 12, 0.13.0's coverage was 0.724. Under a level shift the intervals
  under-cover.
- The rolling check keeps intervals off days where recent coverage fell outside 0.70-0.90, and every branch says
  why. This limits the harm but does not fix it.

## 5. Failure modes and the day-one ladder (step 3)

Tests: `tests/test_forecast_failure_modes.py`, `tests/test_forecast_review_r2.py`.

| case | behaviour |
|---|---|
| foundation weights missing or corrupt, or a model failing mid-run | a failed candidate, not a failed run. It is never retried; the run warns once by name; branches forecast before the failure are redone without it, so no branch serves a model the run reports as unused |
| no `foundation` extra installed | warning; the two candidates are skipped |
| `business_date` with a time or a UTC offset | rejected at the contract |
| duplicate dates, gaps, a closed weekday, an unconfirmed all-zero branch | handled and reported per branch (tests) |
| a failed post of an extra result (orders, AOV, accuracy) | a run warning; the main forecast stays published |
| a broken accuracy build | a run warning; the forecast is unaffected |
| data without order counts and `orders` asked for | net_sales only, with the reason |

**Day-one ladder** (days of history at the snapshot end):

| days | what the branch gets |
|---|---|
| 0-13 | excluded, with the reason (no forecast) |
| 14-55 | `short_history`: served by a baseline (seasonal naive), **no interval**, with the reason |
| 56 or more | the full pipeline: backtest, selection, holdout gate, intervals once calibrated |

A new branch gets no forecast for its first two weeks. Cold start would cover days 7-13 but did not pass the bar,
so that stays a product gap (section 8).

## 6. Final review and release gate

- **`/code-review` (high)** on everything since 0.13.0: 10 findings, all fixed, each with a test written first
  (`tests/test_forecast_review_r2.py`, commit 65665db).
- **`/simplify`:** shared per-run model cache, rerun only up to a failed branch, smaller helpers. No behaviour
  change (commit 9dfb961).
- **Security review:** no vulnerabilities found. One hardening note was added to C-006: a user-token read must stay
  within the user's branches.
- **Sandwich dev reproduced at the final commit:** see the gate table.
- **Release gate** (commit 9dfb961):

| gate | command | result |
|---|---|---|
| tests (strict skips, as in CI) | `BE_STRICT_SKIPS=1 pytest` | 681 passed, 0 failed |
| coverage gate 90% (CI's packages) | `pytest --cov=app --cov=contracts ... --cov-fail-under=90` | 95.6% |
| lint, format | `ruff check .`, `ruff format --check .` | pass |
| types | `mypy` | no issues in 105 files |
| image, offline | `docker build`; `docker run --network none ... scripts.container_smoke --in-container` | 17 / 17 checks pass; both foundation models load and serve offline (`eval.runtime_scale` in the image); image 3.81 GB |
| after the parallel branches (21 Dec 2026, image `par3`) | the same commands | 688 passed, 0 failed, 0 skipped; coverage 94.95%; ruff and mypy (106 files) clean; offline smoke test: all checks pass |
| reproducibility | Sandwich dev at commit 9dfb961 (fresh worktree) vs `0.14.0-5ee897b8-d300e6ce` | identical rows (3,360) |

## 7. .NET: what to build (".NET adapts", Mohamed, 19 Dec 2026)

All of this is additive: `forecast.v1` is unchanged. Each part stays behind a switch, off, until .NET serves it.
The exact contract is in `docs/dotnet/CONTRACTS_CHANGELOG.md` ("C-002, C-005, C-006 built on the AI side"), with the
schemas in `contracts.schema.json` and `DATA_CONTRACTS.md`.

| item | .NET must | AI switch to turn on afterwards |
|---|---|---|
| C-002 targets | store forecasts keyed by (`run.run_id`, `target`), not by `run_id` alone; accept `unit` `count`; show orders as a count and AOV as money; expect no intervals on AOV | `BE_FORECAST_TARGETS=net_sales,orders,aov` |
| C-005 live accuracy | add `POST /ai/results/forecast-accuracy` (service token, tenant from the token); store the latest per tenant and target; show `validation_label` with the numbers | `BE_FORECAST_ACCURACY=1` |
| C-006 read back | add `GET /ai/results/forecasts?target=&branch_id=&issued_from=&issued_to=` returning the payloads unchanged, oldest first, to the service token; for a user token, trim them to the caller's branches | needed by C-005 |
| C-001 §3 | confirm the 503 on `POST /internal/runs` before any work when not ready | none |
| C-003, C-004, C-007, C-008 | still proposals: segment scores and interval report fields; hourly points; drivers and explanations; calendar inputs (branch city, payday rule, overrides). Each needs a .NET yes before the AI side publishes it | none yet |

## 8. Production-readiness verdict

**The AI side of the forecast is built, tested and reproducible, and its gates pass. The product is not ready to
sell on forecast accuracy yet.** The blockers below are plain, and none is hidden by a number above.

Launch blockers:
1. **Client accuracy is unknown.** Every number here comes from public data, so none is a promise to a client. Live
   accuracy (C-005 / C-006) is built but needs .NET's endpoints and several weeks of a real tenant's sales before it
   reports anything. Until then the product must keep the demo / benchmark label (repo rule 8).
2. **The .NET endpoints are not built.** C-002 storage per target, C-005 and C-006 are missing. Until they exist
   only net_sales is published and no live accuracy is measured.
3. **Runtime for large tenants.** Serially about 1 minute per branch with 2 years of history. The parallel branch
   loop is built (`BE_FORECAST_WORKERS=auto`, on by default since 21 Dec 2026, Mohamed's decision): 24 branches
   in 587 s instead of 1460 s, same output. A 192-branch tenant takes over 90 minutes (stopped at the cap, still in
   the Chronos phase), because Chronos inference runs in one process (section 3). **Accepted for the nightly run
   (Mohamed, 21 Dec 2026)**, so this is no longer a launch blocker; splitting Chronos across processes is a
   post-launch speed item.
4. **New branches get nothing for 14 days, and only a baseline with no interval until day 56.** This is a product
   decision for Mohamed. Cold start for days 7-13 is built but did not pass the bar.

Known weaknesses to state to clients:
- 80% intervals cover slightly less than 80% on Sandwich dev (0.777). On the Sandwich test window under a level
  shift they covered 0.724. The rolling check removes intervals on days where recent coverage fell outside the band,
  but intervals can still be too narrow when sales shift.
- Level shifts: on the Sandwich test window both v0.7.1 and 0.13.0 under-forecast by about 5.7%. The 0.14.0 bias
  correction is fit on the past and is not proven on that window, which is spent.
- Holidays and days around closures carry a large share of Sandwich's big misses (round 2, D).

Known item (CI, 22 Dec 2026): the security job's pip-audit step ignores CVE-2026-92786 (lightgbm 4.7.0, a crafted
model file during SHAP prediction; no fixed release yet). The engine trains LightGBM in memory and never loads model
files or computes SHAP, so it is not reachable. Approved by Mohamed as temporary: **remove the ignore when LightGBM
ships a fix.**

Process notes:
- `ai/CLAUDE.md` rule 2 says every change lands through a PR. This work was pushed to `ai/main` directly on
  Mohamed's explicit instruction for these sessions (no force push, no merge). A PR review of `ai/main` → `main` is
  still owed before release.
- `eval/final_suite.py` check A7 ("defaults equal 0.11.0") now reports a delta, as intended: 0.14.0 changed the
  defaults by decision.
- The Rossmann replica eval models no bias correction, so engine tests run with it off (`tests/conftest.py`). The
  bias correction is tested in its own files.
