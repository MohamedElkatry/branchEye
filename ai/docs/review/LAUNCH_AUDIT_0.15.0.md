# Launch audit: PR #2 at 9ddaa44 (engine 0.15.0)

**Date:** 24 Dec 2026. **Scope:** `fix/pre-launch-hardening` → `ai/main`, head `9ddaa44` (25 commits, 70 files),
AI side only (`ai/`, `.github/workflows/ai.yml`). **Read-only:** nothing on that branch was changed. Line numbers are
at `9ddaa44`. Fixes made afterwards are on `fix/pre-launch-2` (`docs/review/PRE_LAUNCH_2_REPORT.md`).

## Verdict

| Question | Answer |
|---|---|
| **Ready to merge** (PR #2 into `ai/main`)? | **Yes.** CI green on 9ddaa44, every review finding fixed with a test, the suite has 0 failed with the data linked (926 passed, 4 skipped, 0 failed; without the data 4 fail, see §1), forecast parity with 0.14.0 holds. Nothing below is a regression introduced by PR #2. |
| **Ready to launch** (AI side) on 9ddaa44 alone? | **No.** Four AI-side items block it (B1 to B4 below). They are fixed on `fix/pre-launch-2`, which is not reviewed or merged yet. Launch also waits on .NET (B5) and on two decisions for Mohamed (D1, D2). |

*Correction, 26 Dec 2026 (`fix/pre-launch-3`, owner review of de91b2a): the merge row first said "the suite
passes", which hid the 4 skipped tests (124 without the data) and the 4 failures of the data-free run.*

## 1. Branch state and CI
- `git fetch`: `fix/pre-launch-hardening` = `brancheye/fix/pre-launch-hardening` = **9ddaa44**. The worktree
  `../brancheye-ai-hardening` has no tracked change; one untracked file (`ai/docs/review/PR_DESCRIPTION_0.15.0.md`,
  the prepared PR text, not part of the PR).
- CI on 9ddaa44 (GitHub public API; `gh` is not installed here): `lint`, `types`, `test (3.11)`, `test (3.12)`,
  `security`, `image` all **success**; the Graphify check **neutral**. PR #2: open, `mergeable: true`,
  `mergeable_state: clean`.
- Full suite on 9ddaa44, run from a clean export with the git-ignored data linked (as on this machine):
  **926 passed, 4 skipped, 0 failed, coverage 96%** (the 4: 2 need the external benchmark files in the export, 2 saved Stage 2 results). Without the data (as CI): 802 passed, 124 skipped (102 of them for the absent coffee_chain
  demo files, see B4), 4 failed (they need a git checkout and the workflow file, which CI has).
  *Correction, 26 Dec 2026 (`fix/pre-launch-3`): this line first said "806 passed, 124 skipped, … 0 failed besides 4
  tests". 806 + 124 = 930, the whole suite, so the 4 failing tests were counted as passed. The same run reads 802
  passed, 124 skipped in `PRE_LAUNCH_2_REPORT.md` §2.*
- ruff, ruff format, mypy (115 files) clean; contract docs up to date.

## 2. One failing branch cannot fail the tenant (parallel.py)
**Holds for everything inside a branch's forecast, with one gap.**
- Workers run every branch through `engine.safe_forecast_branch` (`engines/forecast/parallel.py:225`); branches
  forecast in the parent (redo, lost worker) too (`parallel.py:321`); a dead worker is caught as `BrokenProcessPool`
  and its branches are forecast in the parent (`parallel.py:353`). `safe_forecast_branch`
  (`engines/forecast/engine.py:431-459`) turns any exception in `forecast_branch` into an `excluded` branch with
  the reason. Tests: `tests/test_forecast_parallel.py`, `tests/test_forecast_parallel_faults.py` (pass).
- **Gap (A1, medium, not a launch blocker):** the exception handler itself calls `check_branch` again
  (`engine.py:448`), and the parallel path calls `check_branch` for every branch before any isolation
  (`parallel.py:315`). If `check_branch` is what raises for one branch (malformed data the quality gate let through),
  the whole tenant's forecast fails. Reproduced on 9ddaa44 (a `check_branch` that raises for the second branch:
  "WHOLE TENANT FAILED: ValueError", serial run). Fix: guard both calls (on error, exclude the branch with the
  reason and empty checks). It matters only for data the quality gate let through; no test or benchmark
  run has hit it. Not in this task's list; recommended as the next small fix.

## 3. No leakage (nothing after the training cutoff)
**Holds.** Read and tested:
- Features, baselines and folds: `tests/test_forecast_backtest.py::test_future_data_cannot_change_a_fold`,
  `tests/test_forecast_engine.py::test_baselines_never_look_past_the_cutoff`,
  `tests/test_forecast_cutoff.py::test_the_final_fit_sees_nothing_after_training_cutoff`, `tests/test_final_suite.py::test_leakage_rules`.
- Pooled model: `tests/test_forecast_pooled.py::test_no_leakage_future_data_does_not_change_a_fit` and the `until`
  guard. Foundation models: a forecast asked past the allowed origin raises (`engines/forecast/foundation.py:271`).
- Bias correction: only backtest windows whose last day is on or before the cutoff (`engines/forecast/bias.py:65`).
- Gate and holdout: the 28-day holdout lies before the cutoff and is used as a gate (Rule 7), a known, documented
  mild optimism (memory of 15 Dec audit; CLAUDE.md rule 7), not leakage of future data.
- Hourly split, cold start, calendar features (point in time from the snapshot's end): their own cutoff tests pass.

## 4. Tenant isolation (cache, files, models, results)
**Holds for storage and models; one gap in result ids.**
- Files: every tenant's snapshots and Signal Store under `<cache>/tenants/<tenant>/` with a validated id
  (`app/tenancy.py:30-40`); one run per tenant (`app/tenancy.py:48`). The Signal Store queries by tenant.
- Data: `build_snapshot(..., expected_tenant=tenant)` refuses another tenant's capabilities (`TenantMismatch`);
  the mock refuses a result whose `run.tenant_id` is another tenant (`mock_dotnet/main.py:153`).
- In-process caches: `calendar_features` (`lru_cache`, keyed by every input, public calendar data, returns copies),
  the tool-schema validator and the LLM client cache hold no tenant data. Foundation predictors are loaded per run
  (`FoundationForecasts.cache` is the run's dict) and their per-origin fits live on per-run objects; worker state
  (`parallel._STATE`) lives in spawned processes of one run. Nothing crosses tenants.
- **Gap (B1):** `insight_id` hashes kind, title, scope and period only (`contracts/signals.py:77`): two tenants with
  the same finding (branch ids like `br1` repeat across tenants) get the same id, and the insights result carries no
  tenant (`connect/insight_builder.py:283`, `{"run_id", "items"}`, no `EngineRun`). An upsert by id that is not also
  keyed by tenant on the .NET side would overwrite one tenant's insight with another's.

## 5. Review findings: every one fixed, each with a test
Graphify reviewed PR #2 three times on 23 Dec (19 inline findings; its summary review on b303152 at 13:20 is the
"Dec 23 GitHub review"). All are fixed in code at 9ddaa44, each with a test that passes there. Six threads never got
an "Addressed" reply from the bot (marked \*): Graphify's code graph was out of date (its own note); the code and
tests show them fixed.

| # | Finding (file at the time) | Fixed in | Test (at 9ddaa44) |
|---|---|---|---|
| 1 | Custom event removed from a branch still shows there (`data/calendar_context.py`) | 71b7fbf | `tests/test_pr2_review.py:51` |
| 2 | "Rp 1.500,00" misread (`eval/holdout_run.py`) | 71b7fbf | `test_pr2_review.py:157` |
| 3 | "(500)" read as +500 (`eval/holdout_run.py`) | 71b7fbf | `test_pr2_review.py:168` |
| 4 | Up to 0.1% unparseable amounts dropped silently | 71b7fbf | `test_pr2_review.py:157` |
| 5 | Promotion inputs for days not requested (`engines/forecast/promotions.py`) | 71b7fbf | `test_pr2_review.py:131` |
| 6\* | One-off open/closed on one date decided by row order (`engines/forecast/schedules.py:169`) | 71b7fbf | `test_pr2_review.py:117` |
| 7 | Two simultaneous final holdout runs (`eval/holdout.py`) | 71b7fbf | `test_pr2_review.py:181`, `:203` |
| 8 | Open exception erases closures from earlier backtests (`schedules.py:165`) | 71b7fbf | `test_pr2_review.py:103` |
| 9\* | Cancelled events active on their days (`calendar_context.py:558`) | 71b7fbf | `test_pr2_review.py:66` |
| 10\* | Zero forecast that sold left out of coverage (`engines/forecast/interval_diagnostics.py:74`) | 71b7fbf | `test_pr2_review.py:214` |
| 11\* | P1 timed-out publish stored twice (`connect/orchestrator.py:94`) | a4a8be2 | `tests/test_service_hardening.py:127`, `:135`, `:149` |
| 12 | P2 429 treated as permanent (`clients/dotnet_client.py`) | a4a8be2 | `test_service_hardening.py:89` (429, 408 retryable) |
| 13\* | P2 retry publishes twice (`orchestrator.py:92`) | a4a8be2 | as 11 |
| 14\* | P2 retry stores twice (`dotnet_client.py:96`) | a4a8be2 | as 11 |
| 15 | P3 image smoke in dev mode (`ai.yml:144`) | a4a8be2 | `test_service_hardening.py:158` |
| 16 | P1 concurrent POSTs with one Idempotency-Key (`mock_dotnet/main.py:154`) | 9ddaa44 | `test_service_hardening.py:174` |
| 17 | P1 502/504 retried (`dotnet_client.py:21`) | 9ddaa44 | `test_service_hardening.py:89` (502, 504 not retryable) |
| 18 | P2 gateway timeout stored twice | 9ddaa44 | as 17 |
| 19 | P3 smoke test deletes BE_INTERNAL_API_KEY (`tests/test_service_hardening.py:169`) | 9ddaa44 | `test_service_hardening.py:158` |

The earlier in-session code review (10 findings, b303152) and independent review (7 findings, 54c1c61) are fixed with
tests in `tests/test_hardening_code_review.py` and `tests/test_hardening_review_fixes.py` (pass).

## 6. What blocks launch, and whose it is
| # | Blocker | Where (9ddaa44) | Owner | State |
|---|---|---|---|---|
| B1 | Insight ids shared across tenants; insights result without the run envelope | `contracts/signals.py:77`, `connect/insight_builder.py:283` | AI | fixed on `fix/pre-launch-2` (C-023) |
| B2 | `/internal/runs` is synchronous: a large tenant's run (192 branches, over 90 minutes) outlives any HTTP timeout; the guide says 10 minutes | `app/main.py:79-113`, `DOTNET_INTEGRATION.md:408` | AI, then .NET's scheduler | fixed on `fix/pre-launch-2` (C-024) |
| B3 | Several forecast runs can run at once in one container (one lock per tenant only; the sync endpoint runs in FastAPI's thread pool), each spawning `auto` workers: memory and CPU oversubscription | `app/tenancy.py:48`, `app/main.py:90` | AI | fixed on `fix/pre-launch-2` (one run at a time, C-026) |
| B4 | About 100 end-to-end tests never run on CI (no demo data in the public repo), and the foundation extra is never tested on CI | `tests/conftest.py`, `.github/workflows/ai.yml` | AI | fixed on `fix/pre-launch-2` |
| B5 | .NET: results storage and reads (C-002, C-005, C-006), Idempotency-Key (C-022), calendar fields and schedules (C-016, C-017), and the async scheduler (C-024) | `CONTRACTS_CHANGELOG.md` | .NET | not built (handoffs ready) |

Not blockers but wrong today, also fixed on `fix/pre-launch-2`: the anomaly engine takes the last forecast read,
not the latest cutoff (`engines/anomaly/engine.py:57-72`); a tenant with sales and no forecast point reports
`completed` (`connect/orchestrator.py:44-53`, `engines/forecast/engine.py:489`).

Open and not fixed (outside this task's list; for Mohamed to schedule):
- A1 (§2): `check_branch` errors are not isolated per branch.
- Assistant (seen while auditing, not in this task's list): a .NET error body (up to 300 characters,
  `clients/dotnet_client.py:96`) reaches the model through `agent/tool_gateway.py:102`; page context is passed
  unchecked into the system prompt (`agent/loop.py:47`); `get_forecast` allows 28 days (`agent/tools/catalog.py:95`)
  although forecasts have 14. The assistant branch (`feat/assistant-agents`) changes these files; fix there or after
  its merge.
- C-021 (shadow storage) was only a table row on `feat/chronos3-shadow`: now written in full on `fix/pre-launch-2`.

Decisions for Mohamed: **D1** whether `no_forecast` (C-025) ships on by default (it is: .NET already alerts on any
outcome other than `completed`) or behind a flag like `nothing_to_do`; **D2** the per-container run model (one run at
a time, queued, C-026) until runs move to a job queue.
