# Pre-launch 2: report (branch `fix/pre-launch-2`, 24 Dec 2026)

**From** `9ddaa44` (PR #2 head, engine 0.15.0). **Local commits only:** nothing pushed, no PR, nothing merged. PR #2
is untouched: Mohamed reviews and merges it. Only `ai/` and `.github/workflows/ai.yml` changed. No model downloaded.
No launch date is assumed, and nothing is tied to one; Ramadan and Eid stay supported for any year (Part 2
adds to that support). The launch dates in `DOTNET_INTEGRATION.md` are untouched.

## 1. Audit verdict for 9ddaa44
Full audit: `docs/review/LAUNCH_AUDIT_0.15.0.md`.
- **Ready to merge: yes.** CI green (6 of 6 jobs; Graphify neutral). All 19 Graphify findings from the three
  23 Dec reviews are fixed, each with a test. No leakage found. Forecast parity with 0.14.0 holds.
- **Ready to launch on 9ddaa44 alone: no.** Four AI-side blockers: insight ids shared across tenants; synchronous
  runs; parallel runs in one container; about 100 end-to-end tests never run on CI. All four are fixed on this
  branch. Launch also waits on .NET (section 4).

## 2. Commits on `fix/pre-launch-2`
Gates for every commit:
- ruff, ruff format and mypy;
- contract docs regenerated and diffed;
- the full suite on a clean export of the commit's own tree, with the git-ignored data linked as on this machine;
- coverage compared with the base;
- a code, security and simplify review of the diff (findings and fixes below).

Commits 8, 11 and 12 change documentation only. Their trees are covered by the next code commit's gate (c9 holds
c8) and by the final data-free run of the head.

| # | Commit | What changed | Tests (new) | Suite (passed / skipped / failed, coverage) |
|---|---|---|---|---|
| base | `9ddaa44` | none | none | 926 / 4 / 0, 96% |
| 1 | `2859d56` | **C-023.** `Insight.tenant_id` (required) is now part of the `insight_id` digest. New `InsightsResult` = `EngineRun` envelope + items, which refuses an item of another tenant. The insight builder sends it (version 0.2.0). Contracts exported. | 3 | 929 / 4 / 0, 96% |
| 2 | `8a79a5b` | The anomaly engine picks, per branch and day, the forecast with the **latest `training_cutoff` before the day**. A rerun with the same cutoff goes to the later `created_at`, then the `run_id`; read order no longer matters. Version 0.1.1. | 2 (both fail on 9ddaa44's function) | 931 / 4 / 0, 96% |
| 3 | `ecbc6dc` | **C-024.** `POST /internal/runs` answers `202` with `run_id`, `status_url` and `Location`. New `GET /internal/runs/{run_id}?tenant_id=` returns `queued`, `running`, `finished` (report) or `failed` (`{code, http_status, detail}`). Errors that need no .NET call (400/409/503) are answered at once. Runs live in memory (404 after a restart); the last 500 ended runs are kept. The internal error detail never carries the exception text. `DOTNET_INTEGRATION.md` §7 rewritten; the container smoke test polls. | 6, plus the run API tests in multitenancy and readiness, which now poll | 937 / 4 / 0, 96% |
| 4 | `b87e7b4` | **C-025.** Outcome `no_forecast`: the forecast engine ran and skipped (no branch had enough history) while nothing failed. `failed` and `partial` take precedence, and it is never folded into `nothing_to_do`. The forecast engine is untouched. | 3 (the end-to-end case reads `completed` on 9ddaa44) | 944 / 4 / 0, 96% |
| 5 | `60d4ac2` | With the demo files absent, `tests/conftest.py` serves a **seeded synthetic stand-in** (`tests/synthetic_coffee_chain.py`): the same 13 files and branch ids, every number generated. On a data-free run, coffee skips fall from 102 to 16. The 16 are 10 reference-metrics comparisons and 6 tests of the real file's exact facts (marked `needs_real_demo_data`); they run wherever the data is. New CI job `test-foundation`: `--extra foundation`, Hugging Face offline, the same strict skips and the 90% gate. | 2 | 946 / 4 / 0, 96% |
| 6 | `5ec848d` | **C-021** written in full: `forecast_shadow.v1` endpoint, fields, isolation, idempotency, retention and acceptance tests. Handoff `docs/handoff/FORECAST_SHADOW.md` copied from `feat/chronos3-shadow`. Documentation only. | none | 946 / 4 / 0, 96% |
| 7 | `77e4f69` | **C-026.** One run at a time per container: a process-wide slot (`RUN_SLOT`) besides the queue's single worker. At most `BE_MAX_QUEUED_RUNS` (50) wait; one more gets `429` with `Retry-After: 600`. The image starts `uvicorn --workers 1`. | 4 (the slot test fails without the slot) | 950 / 4 / 0, 96% |
| 8 | `8b5ee99` | `LAUNCH_AUDIT_0.15.0.md`; also corrects a count in the CHANGELOG (86 of the 102 tests now run without data, not 92) | none | docs only |
| **Part 2** | | **Ramadan and Eid, any year (addendum, 24 Dec)** | | |
| 9 | `12f40c0` | **C-027, forecast 0.15.1.** Every point carries `calendar_events` (`ramadan`, `last_10_nights`, `eid_al_fitr_eve`, `eid_al_fitr` days 1-7, `eid_al_adha_eve` = Arafah, `eid_al_adha` days 1-7) and `calendar_status` (`expected` = Umm al-Qura, `confirmed` = announced). Computed as known when the run is issued, for any year, Hijri countries only; a Saudi sighting moves Saudi branches only. The policy (what adjusts the number on those days, what only flags it) is in `docs/CALENDAR.md`. Numbers unchanged: the version is bumped only because the points carry new fields. | 7 (years 1448, 1455, 1470; end to end SA vs US: flags differ, points identical) | 957 / 4 / 0, 96% |
| 10 | `96f9f7d` | **C-028.** Moon-sighting overrides from config: `BE_CALENDAR_OVERRIDES` names a mounted file, read after the bundled table; the latest announcement of a month wins; point in time. Every row is checked (`python -m data.calendar check FILE`); a missing or invalid file never feeds a forecast and makes `/internal/health` answer 503. `calendar_version` hashes it. Checked rows are cached per file identity. Runbook: `docs/runbooks/MOON_SIGHTING.md`. | 11 | 968 / 4 / 0, 96% |
| 11 | `4402674` | `BE_FORECAST_CALENDAR`: **recommend keeping it off**, with dev-window evidence (`docs/review/CALENDAR_DEFAULT.md`). Not flipped. | none | docs only |
| 12 | `7db2440` | `PRE_LAUNCH_2_REPORT.md` | none | docs only |
| **26 Dec** | | **After the 24 Dec stop was lifted** | | |
| 13 | this commit | **A1 fixed:** a data check (`check_branch`) that crashes on one branch now excludes only that branch, in the serial loop, the parallel path's pre-check and `safe_forecast_branch`'s handler alike (`data_checks.safe_check_branch`). The reason is `forecast failed: data check failed: <error>`. The other branches' points are identical to a run without the fault, and a crash on every branch still fails the run visibly. No forecast number changes. This report is updated in the same commit. | 3 (serial 7 branches; parallel 9 branches, 2 workers; every branch); all 3 fail on the parent, but only the parallel one for the defect (see the correction below) | 971 / 4 / 0, 96% |

*Correction, 26 Dec 2026 (`fix/pre-launch-3`, owner review of de91b2a), row 13:* it first said the 3 new tests were
"all failing before the fix". All 3 do fail on the parent (`7db2440`), but only the **parallel** test failed because of
the defect (the branch whose pre-check crashed was not excluded: `assert 'forecast' == 'excluded'`). The **serial**
test failed for a test-side reason: its fault hook did not reach the parent's engine, which imported `check_branch`
itself, so the crash was raised from the hook, not observed as an exclusion. The **every-branch** test failed on an
`ImportError` of `CHECK_FAILED`, a name added by the fix. The serial defect itself is real: a probe on the parent
(no test hook) shows the whole run raising `ValueError` for one crashed branch. Row 13's reason text
(`data check failed: <error>`) was replaced in pre-launch 3 by `forecast failed: DATA_CHECK_FAILED: <ExceptionType>`
(C-029).

Data-free run (no datasets, `BE_STRICT_SKIPS=1`, as CI): **934 passed, 38 skipped, 0 failed, coverage 96%** (9ddaa44:
802 passed, 124 skipped, 4 failed). *Correction, 26 Dec 2026: this line first said "of the final head"; it was
measured at commit 12 (`7db2440`), not repeated for commit 13 (`de91b2a`, 3 more tests); and the 9ddaa44 figure
left out its 4 failures (tests that need a git checkout and the workflow file, `LAUNCH_AUDIT_0.15.0.md` §1).* The 38: 18 Rossmann (Kaggle files), 10 coffee reference-metrics comparisons, 6 coffee
real-data facts, 2 external benchmark files, 2 saved Stage 2 results. All are allowed reasons under strict skips.
The new `test-foundation` CI job could not be run here: it runs on GitHub once the branch is pushed.

**Parity.**
- Forecast engine sources (`engines/forecast`, `engines/base.py`, `contracts/results.py`, `contracts/data.py`,
  `contracts/common.py`, `data/snapshot.py`): **0 changed lines** from 9ddaa44 to commit 7. The benchmark engine key
  stays `0.15.0-a99a0923-754b91ac` and the forecast version stays 0.15.0.
- Two test tenants (numeric parity script, one worker, foundation off), compared with the 0.15.0 reference:
  `synthetic_9x200` **126/126** points and `coffee_demo` **42/42** points, **identical**.
- Sandwich benchmark (dev), run at 9ddaa44 and at commit 7 from separate exports: `rows.parquet` (every forecast
  and actual of the 240 branch-origins) and `quality.json` **byte-identical**. Only timings differ (wall 102.2 s vs
  100.5 s; `branches.parquet` differs in `runtime_s` only).
- Part 2 (commits 9 and 10), which does change engine sources (`contracts/results.py`, `calendar_features.py`,
  `engine.py`): the parity script again gives 126/126 and 42/42 identical points. Sandwich dev at 0.15.1 with the
  calendar off has `rows.parquet` and `quality.json` byte-identical to 0.15.0's. Only the new point fields, the
  version and the engine key differ (`0.15.1-a99a0923-b31a2813`).
- Commit 13 (A1): parity script again 126/126 and 42/42 points identical; no forecast number changes (only a branch
  whose check crashes is affected, and none does on this data). One existing test (`test_forecast_cold_start.py`)
  patched `engine.check_branch`, a name the engine no longer imports; it now patches `data_checks.check_branch`,
  which `safe_check_branch` calls, with the same assertion.
- Leakage (Part 2): the flags are not model inputs. A config announcement counts only from its `announced_at`
  (test: an origin the day before keeps Umm al-Qura), as the bundled table always did.
- Outputs that change on purpose:
  - `insight_id` values (they now include the tenant; insight builder 0.2.0);
  - the insights result shape (C-023);
  - which forecast the anomaly engine compares with, when several runs exist (anomaly 0.1.1);
  - forecast points carry `calendar_events` and `calendar_status` (forecast 0.15.1, C-027).
  - None of these changes a forecast number.

**Review findings fixed before the commits:**
- A GET could see `finished` before the result was set. State is now read under the lock, and fields are set
  before the status.
- A test wrote into `ai/.cache`. It now uses `tmp_path`.
- The container smoke docstring had duplicated lines (removed).
- The test file was formatted (ruff E501).
- Six synthetic-data failures were real-data facts, not bugs; they are marked, not weakened.

Part 2 review findings, fixed before the commits:
- Validation first refused an `announced_at` without a UTC offset. That reversed a deliberate earlier rule (such a
  row is Riyadh time, so it never stops a forecast); the rule is kept.
- The override table was read and checked on every `features_for` call, thousands per backtest. Checked rows are now
  cached per (path, mtime, size), so a changed file is still read again.
- A comment edit in `engines/forecast` was reverted, because it would have changed the benchmark key of the runs
  cited in `CALENDAR_DEFAULT.md`.
- The interval line of the policy was made exact (per-segment widths only with the flag on).

No security finding remained:
- run state is read only with its own tenant (another tenant gets 404);
- the internal key is still required;
- the error detail of an unexpected failure is generic;
- the stand-in data is synthetic and written to a temp folder, never committed;
- the overrides path comes only from the operator's environment;
- health shows the reason for a bad overrides file on the internal endpoint only, as it already does for a broken
  package.

## 3. Contract changes and what .NET must do
| Id | Change | .NET |
|---|---|---|
| C-021 | `forecast_shadow.v1` storage (proposed; Mohamed decided 23 Dec that .NET owns it) | build `POST`/`GET /ai/results/forecast-shadow`, a separate table, isolation, idempotency on (tenant, run), 13 months; acceptance tests in the entry |
| C-022 | `Idempotency-Key` on every result POST (from PR #2) | store a result once per key; answer a repeat with the stored answer |
| C-023 | `Insight.tenant_id`; ids differ per tenant; `InsightsResult` with `run` | upsert insights by (`tenant_id`, `id`); read `run` like the other results; refuse a payload whose items name another tenant |
| C-024 | async runs: `202` + poll `GET /internal/runs/{id}?tenant_id=` | scheduler polls up to 3 h; service token valid that long; alert on `failed` or outcome ≠ `completed`; restart on `404` |
| C-025 | outcome `no_forecast` | alert and tell the tenant admin the forecast starts once branches have history; accept unknown outcomes |
| C-026 | one run at a time per container; `429` + `Retry-After` | retry later or on another container; pin each tenant to one replica |
| C-027 | `calendar_events`, `calendar_status` on every forecast point (optional, forecast.v1) | store them with the point; show "Eid" / "last ten nights" and "expected date" while `expected` |
| C-028 | overrides from config; health 503 with `errors.calendar_overrides` | nothing to build; treat 503 as unhealthy; re-run the forecasts the AI lists after a sighting moves a date |

## 4. What still blocks launch, and whose it is
| Blocker | Owner |
|---|---|
| Review and merge PR #2, then this branch (both local or open; nothing merged) | Mohamed |
| .NET: results storage and reads (C-002, C-005, C-006), Idempotency-Key (C-022), calendar fields and schedules (C-016, C-017), insights by tenant (C-023), the async scheduler (C-024, C-026), outcomes (C-025) | .NET developer |
| Live accuracy on a real tenant: none yet; demo labels stay on | Mohamed (a real tenant's data) |

Not blockers, open for scheduling:
- ~~A1: a `check_branch` error fails the whole tenant (audit §2).~~ Fixed in commit 13 (26 Dec).
- The assistant issues found while auditing, all on `feat/assistant-agents`:
  - a .NET error body reaches the model;
  - page context goes to the prompt unchecked;
  - `get_forecast` allows 28 days.
- On `feat/chronos3-shadow`, the payload reads the incumbent `run_id` and `engine_version` at the wrong level.

## 5. Decisions for Mohamed
1. **`no_forecast` on by default** (as built), or behind a flag like `nothing_to_do`.
2. **Run model:** one run at a time per container with a 50-run queue (C-026), until runs move to a job queue.
3. **The 16 real-data tests** stay skipped on CI. The other option is a private CI secret with the demo files.
4. **`BE_FORECAST_CALENDAR`:** keep off (recommended: it fails §11.2 again on 0.15.1, and there are no public Ramadan
   or Eid days). The other options are turning it on now, or deciding per tenant once a Saudi tenant has 13 months
   of history; that needs a small per-tenant switch.
5. **Who maintains `BE_CALENDAR_OVERRIDES`** on announcement nights (runbook owner), and whether .NET should send
   announcements later (D11).
