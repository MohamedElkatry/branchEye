# Pre-launch 3: report (branch `fix/pre-launch-3`, 26 Dec 2026)

**From** `de91b2a` (head of `fix/pre-launch-2`, engine 0.15.1). This answers the owner review of de91b2a: the A1 fix
was accepted, and three items were required before merge approval.

**Local commits only.** Nothing was pushed, merged or opened as a PR. `fix/pre-launch-2` is still `de91b2a`, and
every other branch and worktree is untouched. Only `ai/` changed. `BE_FORECAST_CALENDAR` is still off.

## Read first: flags

1. **Recruit holiday weeks are slightly worse after Phase B** (dev windows, the flag off as in production):
   - relative MASE 0.8414 → **0.8433** (+0.0019);
   - WAPE 39.69% → **39.81%** (+0.12 points).

   Under the existing checks ("relative MASE better, WAPE better", `FORECAST_FINAL_REPORT.md`), this segment fails
   both. Overall Recruit passes every check:
   - relative MASE 0.8189 → 0.8188;
   - WAPE unchanged at 36.85%;
   - |bias| +0.06 points;
   - coverage 0.7995 → 0.8008, inside 0.78-0.82.

   Sandwich is unchanged: not one served number differs. Details are in §B.4. As instructed, I flagged this and
   continued. Nothing was tuned: both dev windows are spent for tuning.
2. **One extra commit.** The full gate on the Phase C commit `7511aa2` gave **993 passed, 2 failed, 2 skipped**. The
   2 failures were existing tests that still asserted exception text Phase A now keeps out of results. They are fixed
   in their own commit `a0704e8` (tests only). I did not rewrite the Phase A commit, so that the SHAs cited in the
   benchmark and parity evidence stay valid.

   The Phase A commit itself was amended once, before Phase B was committed: `0269e63` → `02c2ec5`. That amend
   added a default in the worker initializer and updated one more test assertion.
3. **The report is a fifth commit**, as in pre-launch 2: it holds the evidence of the four commits before it.

## Commits (`git log --oneline de91b2a..fix/pre-launch-3`)

| # | Commit | Phase | What |
|---|---|---|---|
| 1 | `02c2ec5` | A | Failures go to .NET as `CODE: ExceptionType`, never the message or a traceback (C-029) |
| 2 | `e0605d6` | B | Engine 0.16.0: `BE_FORECAST_CALENDAR` gates the pooled model too |
| 3 | `7511aa2` | C | Dated corrections of miscounted test runs; rule 12 in `ai/CLAUDE.md` |
| 4 | `a0704e8` | A, follow-up | Two existing tests assert the code, not the message |
| 5 | this commit | report | This report |

Diff `de91b2a..a0704e8`: 40 files, all under `ai/`. Nothing changed outside `ai/` (`git diff --name-only | grep -vc
'^ai/'` gives 0).

---

## A. Error sanitization (P1)

### A.1 What was changed
- **Before:** results sent to .NET carried raw exception messages, and a failed engine's run report also carried a
  3-frame traceback (`orchestrator.py:171`).
- **New module:** `contracts/failures.py`.
  - Defines a closed set of 14 codes: `DATA_CHECK_FAILED`, `BRANCH_FORECAST_FAILED`, `ALL_BRANCHES_FAILED`,
    `BACKTEST_FAILED`, `MODEL_FIT_FAILED`, `FOUNDATION_FAILED`, `TARGET_FAILED`, `LIVE_ACCURACY_FAILED`,
    `CALENDAR_UNAVAILABLE`, `INPUT_ROW_INVALID`, `QUALITY_CHECK_FAILED`, `DEPENDENCY_MISSING`, `ENGINE_FAILED`,
    `PUBLISH_FAILED`.
  - `describe(code, exc, where)` returns `"<CODE>: <ExceptionType>"` for the outside. It logs the full message and
    traceback to `brancheye.failures` as one WARNING line that includes `tenant_id`, `run_id` and the branch or
    engine.
  - `run_context` sets the tenant and run in the parent (`app/main.py`, `Orchestrator.run`, `ForecastEngine.run`).
    `parallel._init` passes them on to every worker.
- **Every path that put exception text into a result or report now goes through it:**
  - the data check (`safe_check_branch`, reason `forecast failed: DATA_CHECK_FAILED: <Type>`);
  - a branch forecast, backtest, live fit and cold start;
  - foundation models, targets and live accuracy;
  - promotion, schedule and closure rows;
  - the anomaly calendar;
  - the quality gate;
  - the orchestrator's engine failure, which is the all-branches-fail path: `engine forecast failed:
    ALL_BRANCHES_FAILED: AllBranchesFailed`, with no traceback;
  - publish failures: `PUBLISH_FAILED: DotNetError (HTTP 422)`, the status only and never .NET's body.
- **Docs:**
  - `CONTRACTS_CHANGELOG.md` C-029 has the code table;
  - `DOTNET_INTEGRATION.md` §7 tells .NET to read failures by code;
  - the CHANGELOG has the entry.
- **No contract schema change:** the contract export shows no diff.

**Not changed, so you know where text still goes out:**
- `RunFailure.detail` for a .NET error during a run (`app/main.py`, `".NET backend: {exc}"`, the .NET body): this goes
  back to .NET's own caller.
- `/internal/health` and readiness messages (`f"{type}: {exc}"[:300]`), which can include a library path.
- `calendar.py` override-file errors on `/internal/health`.

These are internal endpoints, not published results, and changing them was outside this item. Say if you want them
done too.

### A.2 Tests (`tests/test_pre_launch_3.py`, 13)
The injected value is `CUSTOMER-VALUE-7741.25`. The fault messages also carry a fake path,
`/Users/someone/brancheye/ai/engines/forecast/secret_module.py:42`, through `BE_TEST_FAULT_MESSAGE`. Every test checks
that none of these appear: the value, `"/Users/"`, `".py:"`, `"Traceback"`, `'File "'`.

```
$ BE_STRICT_SKIPS=1 BE_TEST_DUMP_SENT=<scratch>/sent_dump uv run --frozen --no-sync pytest -o addopts="" -p no:cacheprovider -v --timeout=600 tests/test_pre_launch_3.py
(HEAD 7511aa2)
test_describe_sends_the_code_and_type_and_logs_the_rest PASSED
test_the_codes_are_a_closed_set PASSED
test_one_branch_whose_data_check_crashes_sends_only_the_code[3-1] PASSED
test_one_branch_whose_data_check_crashes_sends_only_the_code[9-2] PASSED
test_one_branch_whose_forecast_raises_sends_only_the_code[3-1] PASSED
test_one_branch_whose_forecast_raises_sends_only_the_code[9-2] PASSED
test_every_branch_failing_reports_a_code_without_a_traceback[BE_TEST_FAIL_CHECKS] PASSED
test_every_branch_failing_reports_a_code_without_a_traceback[BE_TEST_FAIL_BRANCHES] PASSED
test_an_engine_that_raises_reports_its_code_only PASSED
test_a_result_dotnet_refuses_reports_the_status_not_the_body PASSED
test_end_to_end_a_crashed_check_reaches_dotnet_as_a_code_only PASSED
test_end_to_end_every_branch_failing_reaches_dotnet_without_a_traceback PASSED
test_end_to_end_a_crashed_quality_check_reaches_dotnet_as_a_code_only PASSED
13 passed, 0 failed, 0 skipped in 27.99s
```

The parameters `[3-1]` and `[9-2]` are branches and workers: serial with 3 branches, and parallel with 9 branches on
2 workers. The three end-to-end tests go through the real API (`POST /internal/runs`, then poll). A recording wrapper
around the mock .NET keeps every body the service sends.

### A.3 Grep of everything sent to .NET
- **What was dumped:** the 9 tests that publish or build results wrote every body they sent: 9 JSON files, 2.1 MB.
- **Covered:** the one-branch tests (check and forecast, serial and parallel), the two all-branch tests and the three
  end-to-end runs.

```
pattern 'traceback': 0 hits
pattern '/Users/': 0 hits
pattern '.py:': 0 hits
pattern 'CUSTOMER-VALUE-7741.25': 0 hits
pattern 'File "': 0 hits
pattern 'injected': 0 hits
codes found in the same files (positive control):
   3 ALL_BRANCHES_FAILED: AllBranchesFailed
   6 BRANCH_FORECAST_FAILED: RuntimeError
   9 DATA_CHECK_FAILED: ValueError
   4 QUALITY_CHECK_FAILED: RuntimeError
```

The failures did reach the dumped bodies, and only as codes. The tests also check that the injected message and path
appear in the internal log (`caplog`, logger `brancheye.failures`), together with `tenant_id` and `run_id`.

### A.4 Handoff: the assistant's tool gateway (not changed here)
Read-only, on `feat/assistant-agents` at `7284de5`.
- **Already done:** `agent/tool_gateway.py` maps a `DotNetError` to a fixed `ErrorCode` and the status. Its log line
  carries the code and status, not the body, and `for_llm` sends `{code, message}` with a fixed sentence.
- **Still to do on that branch:**
  1. **Branch reasons go to the model as text.** `agent/tools/shaping.py:92-93` copies up to 3 branch `reasons` into
     tool data, and `agent/evidence.py:43` treats `reasons` as free text.
     - From engine 0.16.0 on, a failure reason is `... <CODE>: <Type>`.
     - Results published before C-029 (engine ≤ 0.15.1, still in .NET's store) can hold raw exception text.
     - The gateway should pass a reason only if it is a known non-failure reason or matches the C-029 form, which
       is a code from `contracts.failures.FAILURE_CODES` followed by an exception type. Any other text becomes
       "failed (details withheld)".
  2. **Never put `run.warnings`, a run report's `warnings` / `quality_errors`, or any exception text into a prompt.**
     Today no tool passes them; keep it that way, and add a test like A.3 over the tool messages.
  3. **Local tool errors:** `_call_local` passes up to 200 characters of a local handler's `error.message` for
     `INVALID_ARGUMENTS`. That is fine while the message is written by the service, about the model's own
     arguments. It must never be `str(exc)`.

---

## B. Calendar feature flag (P1)

### B.1 What was changed (engine 0.16.0)
- **Before:** the pooled LightGBM took the Ramadan, last-ten-nights, Eid, payday and public-holiday dummies whatever
  `BE_FORECAST_CALENDAR` said. This came from `features_for(..., force=True)`, at `calendar_features.py:84-91` and
  `pooled.py:353`.
- **Now:** the `force` parameter is gone, and the flag is the one gate for every model.
  - **Flag off:** the pooled model's event columns are NaN, as for a branch whose calendar is unknown. The columns
    stay, so a branch without a calendar is forecast exactly as before. Its Hijri-lag and distance inputs, both off
    by default, are gated too. `explain`'s drivers and `applies_calendar` follow the flag.
  - **Model selection logic is unchanged.**
  - **Points still carry `calendar_events` and `calendar_status`** (C-027), whatever the flag says. They come from
    `day_flags`, which never read the flag. The config hash still covers the calendar tables because of these
    fields.
- **Docs:**
  - `CALENDAR.md` and `FORECAST_ENGINE.md` are updated;
  - dated correction notes in `CALENDAR_DEFAULT.md` and `CONTRACTS_CHANGELOG.md` (the C-020 `calendar_version`
    paragraph);
  - the CHANGELOG has the entry.
- `BE_FORECAST_CALENDAR` was **not** enabled.

### B.2 Regression tests (`tests/test_forecast_calendar_gate.py`, 9)
- **Data:** synthetic Saudi branches with a planted Ramadan dip and Eid jump.
- **How dates are moved:** by Saudi moon-sighting announcements in a config file (`BE_CALENDAR_OVERRIDES`, C-028).
  Ramadan 1447 starts 2 days later and Eid al-Fitr 1 day later. Spawned workers read the file too.

| Test | Flag | Model | Result at `a0704e8` | Result at `de91b2a` |
|---|---|---|---|---|
| the announcements really move Ramadan and Eid | – | – | pass | pass |
| flag off: moving the dates changes no forecast value | off | per-branch (naive, seasonal naive, ETS, Theta) | pass | pass |
| same | off | pooled | pass | **fail** (points differ) |
| flag off, pooled, in 2 spawned workers | off | pooled | pass | **fail** (points differ) |
| flag off: the pooled design has no calendar values | off | pooled | pass | **fail** (dummies present) |
| flag on: the same move reaches the model's backtest | on | ETS | pass | pass |
| same | on | Theta | pass | pass |
| same | on | pooled | pass | pass |
| baselines never see the calendar | on | naive, seasonal naive | pass | pass |

**What the flag-off tests compare:** every field of every point except `calendar_events` and `calendar_status`, so
point, interval, method and day status. They also compare every branch record: backtests, selection and interval
report. Each test also asserts that the points' `calendar_events` did change, which proves the move took effect.

```
$ (fix/pre-launch-3) BE_STRICT_SKIPS=1 pytest -o addopts="" -q --timeout=900 tests/test_forecast_calendar_gate.py
9 passed, 0 failed, 0 skipped in 18.92s
$ (git archive of de91b2a + this test file) same command
FAILED tests/test_forecast_calendar_gate.py::test_with_the_flag_off_moving_ramadan_and_eid_changes_no_forecast_value[pooled]
FAILED tests/test_forecast_calendar_gate.py::test_with_the_flag_off_the_pooled_model_in_the_workers_ignores_the_move
FAILED tests/test_forecast_calendar_gate.py::test_with_the_flag_off_the_pooled_design_has_no_calendar_values
3 failed, 6 passed, 0 skipped in 19.10s
```

**Existing tests affected.** Five tests read calendar inputs with the flag off and relied on the bypass. They now
switch the flag on themselves:
- `test_calendar_context.py` (2);
- `test_forecast_explain.py` (2): one of them now expects `applies_calendar("pooled_lightgbm") is False` with the
  flag off;
- `test_forecast_pooled.py::test_distance_features_point_in_time`.

`test_forecast_review_findings.py::test_saudi_moon_sightings…` also switches it on.

### B.3 Benchmark before and after (same data, same machine)
- **Before:** a clean `git archive` of `de91b2a`, run in its own scratch git repo (the engine key needs git), with a
  fresh results folder and a copy of the foundation cache.
- **After:** the same set-up from `e0605d6`.
- **Command:** `python -m eval.forecast_benchmark run --dataset {sandwich|recruit} --part dev`, with
  `BE_FORECAST_CALENDAR` unset.
- **Existing result files were not edited.** All outputs are in the scratch exports.
- **Reproducibility check:** the before-run's `rows.parquet` equals the existing default-config 0.15.1 results row for
  row, for both datasets: `sandwich_dev_net_sales_0.15.1-a99a0923-b31a2813` and
  `recruit_dev_orders_0.15.1-a99a0923-b31a2813` (`DataFrame.equals` gives True).

| Run | Engine key | Wall time |
|---|---|---|
| Sandwich before | `0.15.1-a99a0923-8169874a` | 81.5 s |
| Sandwich after | `0.16.0-a99a0923-4c5acd62` | 85.9 s |
| Recruit before | `0.15.1-a99a0923-8169874a` | 1349 s |
| Recruit after | `0.16.0-a99a0923-4c5acd62` | 1403 s |

**Rows that changed (same branch, origin and date rows on both sides):**

| | Sandwich (3,360 rows) | Recruit (58,730 rows) |
|---|---|---|
| served `point` | 0 | 4,863 |
| `lower` / `upper` | 0 / 0 | 3,729 / 3,950 |
| `pooled_point` (the pooled model's own forecast) | 3,360 | 58,660 |
| `seasonal_naive` | 0 | 0 |

On Sandwich the pooled model is never served, before or after. The counts of served models per store-origin are
identical: chronos3 152, tirex2 31, seasonal naive 30, weekday mean 12, theta 7, auto_arima 4, auto_ets 4. So its
changed forecasts change nothing served.

**Metrics** (`eval.forecast_benchmark.metrics`; the holiday week is the ISO week holding a public holiday, from
`common.holiday_weeks`):

| Dataset | Scope | n | Relative MASE | WAPE % | Bias % | 80% coverage |
|---|---|---|---|---|---|---|
| Sandwich | all | 3336 | 0.8224 → 0.8224 | 13.35 → 13.35 | +1.02 → +1.02 | 0.7766 → 0.7766 |
| Sandwich | holiday weeks | 626 | 0.8059 → 0.8059 | 17.09 → 17.09 | +8.95 → +8.95 | 0.7099 → 0.7099 |
| Sandwich | normal weeks | 2710 | 0.8269 → 0.8269 | 12.61 → 12.61 | −0.54 → −0.54 | 0.7943 → 0.7943 |
| Recruit | all | 51038 | 0.8189 → **0.8188** | 36.85 → 36.85 | −1.18 → −1.24 | 0.7995 → 0.8008 |
| Recruit | holiday weeks | 15371 | 0.8414 → **0.8433** | 39.69 → **39.81** | −4.50 → −4.77 | 0.7687 → 0.7690 |
| Recruit | normal weeks | 35667 | 0.8080 → **0.8070** | 35.56 → 35.51 | +0.32 → +0.36 | 0.8137 → 0.8153 |

Intervals published on Recruit: 38,275 → 38,095 rows, 180 fewer. On Sandwich: 2,314 both times.

**Against the existing checks** (`FORECAST_FINAL_REPORT.md`):
- relative MASE better;
- WAPE better;
- |bias| no worse by more than 0.5 points;
- 80% coverage in 0.78-0.82.

| Dataset and scope | Result |
|---|---|
| Overall, both datasets | Every check passes or is unchanged. Sandwich coverage 0.777 was already below 0.78 before; it is unchanged. |
| Recruit holiday weeks | Relative MASE and WAPE worse: the flag at the top. Coverage was already outside the band and stays there. |
| Recruit normal weeks | Better on relative MASE and WAPE. |

**Reading:** with the flag off, the pooled model loses the public-holiday and payday dummies it used to take through
the bypass. On Recruit's holiday weeks that costs a little, and on normal weeks it helps a little. This is the
expected cost of making the flag mean what it says. If you want the holiday dummies back without the Hijri ones,
that is a policy change, not part of this fix.

---

## C. Audit report corrections
Each correction is a dated note next to the changed text. The original wording is quoted in the note, so the history
stays visible.

| File | What was wrong | Correction |
|---|---|---|
| `LAUNCH_AUDIT_0.15.0.md` §1 (was line 22) | "806 passed, 124 skipped, … 0 failed besides 4 tests". 806 + 124 = 930, the whole suite, so the 4 failures were counted as passed. | **802 passed, 124 skipped, 4 failed** (they need a git checkout and the workflow file, which CI has). |
| `LAUNCH_AUDIT_0.15.0.md` verdict (was line 11) | "the suite passes" | "0 failed with the data linked (926 passed, 4 skipped, 0 failed; without the data 4 fail)", with a note below the table. |
| `PRE_LAUNCH_2_REPORT.md` row 13 | "3, all failing before the fix" | All 3 fail on the parent `7db2440`, but only the **parallel** test failed because of the defect (`assert 'forecast' == 'excluded'`). The **serial** test failed because its fault hook did not reach the parent's engine. The **every-branch** test failed on an `ImportError` of `CHECK_FAILED`. The serial defect is real: a probe on the parent without the hook shows the whole run raising `ValueError`. The note also points to the new reason text (C-029). |
| `PRE_LAUNCH_2_REPORT.md` data-free line | "of the final head: 934 passed, 38 skipped" (9ddaa44: "802 passed, 124 skipped") | It was measured at commit 12, not at `de91b2a`, and the 9ddaa44 figure had left out its 4 failures. |
| `FORECAST_REPORT.md` §4 | "630 passed" | Skipped and failed counts were not recorded at the time, here or in `0aa0fed`, so they are unknown, not zero. |
| `CHANGELOG.md` A1 entry | The reason text changed. The de91b2a commit message says "All three failed before the fix". | A note gives the new reason text and the same qualification as row 13. The de91b2a commit itself is not amended. |
| `RESUME_PRE_LAUNCH_2.md:11` (untracked, in the `fix/pre-launch-2` worktree) | "gate 971 passed, 0 failed, 96%" leaves out the 4 skipped. | Not edited: that worktree must not change. The correction is in `RESUME_PRE_LAUNCH_3.md` (below) and here: **971 passed, 4 skipped, 0 failed, 96%**. |

**New rule: `ai/CLAUDE.md` rule 12.** Every report, commit message and note states a test run as passed, failed and
skipped, each as its own number, with where it ran. Corrections are dated notes. Every count in this report follows
the rule.

**Not changed: PR #2's description** ("884 passed, 22 skipped"). It states its skips, but it predates the last
review fixes (head: 903 passed, 22 skipped, 0 failed, `CHANGELOG.md`). Editing it means writing to GitHub, which is
yours.

---

## Evidence after implementation

### 1. Full suite, lint, types, contracts (final head `a0704e8`, in its worktree, data linked)
**Result: 995 passed, 0 failed, 2 skipped; coverage 95.67%.** ruff, ruff format, mypy (117 files) and the
contract export (no diff) are all clean.

**Totals:**
- The suite has 997 tests: de91b2a's 975, plus 13 (A) and 9 (B).
- de91b2a's gate (in the `fix/pre-launch-2` worktree) was 975 passed, 0 failed, 0 skipped, 95.74%.
- The 2 skips here are the saved Stage 2 Rossmann results, which exist only in that other worktree. They are allowed
  under strict skips.

**Earlier gate:** on `7511aa2` it gave 993 passed, **2 failed**, 2 skipped. Those 2 failures were fixed in `a0704e8`
(flag 2).

Commands (`<scratch>/gate3.sh`: the CI commands, plus `DYLD_LIBRARY_PATH` for torch on macOS):

```
HEAD a0704e8c5e19e8c3056fd8a91e287dac85b8c8f3
$ uv run --frozen --no-sync ruff check .
All checks passed!                                    exit 0
$ uv run --frozen --no-sync ruff format --check .
253 files already formatted                           exit 0
$ uv run --frozen --no-sync mypy
Success: no issues found in 117 source files          exit 0
$ uv run --frozen --no-sync python -m scripts.export_contracts && git diff --exit-code -- docs/dotnet
(no diff)                                             exit 0
$ BE_STRICT_SKIPS=1 uv run --frozen --no-sync pytest -o addopts="" -rs --timeout=300 --durations=25 --cov=app --cov=contracts --cov=clients --cov=data --cov=engines --cov=connect --cov=agent --cov-report=term:skip-covered --cov-report=xml:coverage.xml --cov-fail-under=90
TOTAL  6561 statements, 284 missed: 96%. Required test coverage of 90% reached. Total coverage: 95.67%
SKIPPED [1] tests/test_rossmann_error_analysis.py:178: saved Stage 2 results not found
SKIPPED [1] tests/test_rossmann_error_analysis.py:193: saved Stage 2 results not found
995 passed, 0 failed, 2 skipped in 941.66s        exit 0
```

### 2. Parity: 18 scenarios, after Phase A and after Phase C
- **Script:** 9 synthetic branches × 200 days, production models, foundation off.
- **Scenarios:** a clean run, then each branch's data check crashed in turn. This is done serially and in parallel
  (2 workers), for 18 crash runs.
- **Pass condition:** the other branches' points and records must equal the clean run's.
- **Across commits:** the clean runs of each commit are also compared with `de91b2a`'s.

| Commit | 18 scenarios | Reason on the crashed branch | Clean run vs de91b2a |
|---|---|---|---|
| `de91b2a` | 18/18 OK | `forecast failed: data check failed: ValueError: injected data-check failure in br008` (the leak) | – |
| `02c2ec5` (A) | 18/18 OK | `forecast failed: DATA_CHECK_FAILED: ValueError` | serial 126/126 points identical, branch records identical; parallel the same |
| `7511aa2` (C) | 18/18 OK | `forecast failed: DATA_CHECK_FAILED: ValueError` | serial and parallel 126/126 points identical. Branch records are identical except `model_version` (9 of 9 per mode, e.g. `theta@0.15.1` → `theta@0.16.0`): the engine version bump of Phase B, a label and not a number |

The parity tenant has no country and no declared holidays, so Phase B cannot change its numbers. Identical numbers
after C are therefore the expected result, not a coincidence of the data. Commit `a0704e8` changes tests only.

### 3. Phase A sanitization tests
§A.2 and §A.3: 13 passed, 0 failed, 0 skipped. Every one of the 6 patterns has 0 hits.

### 4. Phase B pooled calendar flag tests
§B.2: 9 passed, 0 failed, 0 skipped on the branch. On de91b2a, 3 failed (the three pooled flag-off tests) and 6
passed.

### 5. Grep of everything sent to .NET
§A.3: 0 hits for `traceback`, `/Users/`, `.py:` and the injected value.

### 6. Diff review (`git diff de91b2a..a0704e8`)
- **Scope:** only `ai/`. No `force=` remains in `engines/`. `import traceback` is gone from the orchestrator.
- **Failure paths:** every path that formatted an exception into a result now uses `failures.describe`.
- **Workers:** they get the run context. `state.pop("run", (None, None))` keeps a worker started without one
  working.
- **Pooled design:** same column count with the flag off (NaN), so the model input shape does not change.
- **Selection:** the selection code is untouched.
- **Found in this review, and fixed:** the two stale test assertions (commit 4). Nothing else.

## State
- **Worktree:** `/Users/mohamedfouda/Desktop/brancheye-ai-prelaunch3`, branch `fix/pre-launch-3`. Nothing is in
  progress.
- **Untracked:** the `ai/datasets` link (to the git-ignored data) and `RESUME_PRE_LAUNCH_3.md` at the worktree root.
- **Other branches:** `fix/pre-launch-2` is still `de91b2a`, and its worktree has no change from this work.
- **Waiting for:** owner approval. Not pushed, no PR, not merged.
