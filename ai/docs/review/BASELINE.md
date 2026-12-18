# Phase A baseline

Repository `BranchEye-DT/brancheye`, branch `feat/ai-notebooks` at **`5695136`** (16 Dec 2026). That's one commit after the audited `bdc640d`. "Forecast: Rossmann out-of-sample evaluation" changes 15 files: 3 test files, `mock_dotnet/rossmann.py` and `main.py`, 2 eval scripts, a config and 2 reports for Stage 2, `FORECAST_V1_1_SPEC.md`, `FORECAST_ENGINE.md`, notebook 03 and its README, and `.gitignore`.
Measured on 16 Dec 2026 in a Linux aarch64 VM on Mohamed's Mac. No code was changed. Raw evidence is in `evidence/phase-a/`. The analysis used `env-image`, which installs exactly what the Dockerfile installs. The real image was then built on Mohamed's Mac and confirmed F-01 (§4a). The audit uses IDs up to F-33; F-22, F-25 to F-27, F-29 and F-30 don't exist in the audit.

## 1. Summary

- **The code is healthier than its CI.** With the `ml` extra installed, the full suite passes: **344 passed, 2 skipped** on Python 3.12 and on 3.11. Ruff lint is clean, there are no known vulnerable dependencies, and the contract docs show no drift.
- **CI would fail the first time it runs.** With what `ai.yml` installs (`.[dev]`, no `ml`), **22 tests fail and 7 error**, all `ModuleNotFoundError` (statsmodels, lightgbm, sklearn). CI has never run because it triggers only on pushes to `main` and on PRs, and neither has happened for the AI work.
- **F-01 is worse than reported.** With exactly the packages the Docker image installs, the demo tenant's forecast **fails** (it doesn't fall back to baselines) and nothing is published. `POST /internal/runs` still answers 200 and `/internal/health` still answers "ok" (new finding N-01).
- Of the 28 audit findings: **25 confirmed** (F-05 narrower than described, F-09 broader), **1 changed** (F-01, see above), **1 downgraded** (F-03: `httpx2` is legitimate) and **1 partly fixed** (F-20: fixed in the README by `5695136`; notebook 03's saved output still prints 89.71). 8 new findings, none above MEDIUM.

## 2. Environments

All built with `uv` from the tracked tree (`git archive HEAD ai`), outside the repo. `uv pip` resolves from PyPI the same way `pip` does.

| Env | Python | Install | Same as | Packages |
|---|---|---|---|---|
| env-image | 3.12.16 | `-e .` | `ai/Dockerfile` | 35 |
| env-ci | 3.12.16 | `-e ".[dev]"` | `.github/workflows/ai.yml` | 48 |
| env-full | 3.12.16 | `-e ".[dev,ml]"` | what the code needs | 60 |
| env-full311 | 3.11.18 | `-e ".[dev,ml]"` | declared minimum | 60 |

Key versions (env-full): pandas 3.1.2, numpy 2.5.5, pydantic 2.14.4, fastapi 0.168.1, statsmodels 0.15.0, lightgbm 4.7.0, scikit-learn 1.10.0, anthropic 2.21.0, pytest 9.2.0, ruff 0.17.7. No lock file exists, so these are whatever PyPI served today (see F-21).

## 3. Lint, tests, scans

| Check | Result |
|---|---|
| `ruff check .` | **clean** |
| `ruff format --check .` | 77 of 116 files would be reformatted. Not enforced today (N-02) |
| Collection | 346 items from 23 files (264 test functions), no collection errors in any env |
| pytest, env-ci, no Rossmann data (= CI today) | **297 passed, 22 failed, 7 errors, 20 skipped**, 33 s |
| pytest, env-full, no Rossmann data (= CI after the `ml` fix) | **326 passed, 20 skipped**, 76 s |
| pytest, env-full, with Rossmann data (local) | **344 passed, 2 skipped**, 78 s |
| pytest, env-full311, with Rossmann data | **344 passed, 2 skipped**, 80 s |
| `scripts.export_contracts` drift check (the CI step) | no drift |
| `pip-audit` (env-full) | no known vulnerabilities |

All 29 CI failures and errors are in `test_forecast_models.py` (22 failed, 3 errors) and `test_forecast_selection.py` (4 errors). Every one is `ModuleNotFoundError`. Root cause: `ml` is missing from the install; there is no code bug.
Skips: without the Kaggle files, all 18 Rossmann data tests skip. 2 more tests need saved Stage 2 results and skip even locally (N-04).

## 4. End to end on the mock

`mock_dotnet` on :8001, API on :8000, LLM off. Then `scripts.run_metrics` and one `POST /internal/runs` per demo tenant.

| | env-full | env-image |
|---|---|---|
| `run_metrics` vs `consistency_check.csv` | max abs diff: net_sales 0.00, cogs 0.004, operating_profit 0.45, margin 0.045 pp | same |
| demo-coffee-chain run | 200, 11.6 s; metrics, forecast, insight_builder completed; 9 engines skipped | 200, 1.7 s; **forecast failed** (`ModuleNotFoundError: statsmodels`); nothing published |
| Served models (branches 3, 5, 8) | auto_arima, theta, auto_arima (matches the audit) | none |
| Intervals | rejected on all 3 branches (holdout coverage 98%, 93%, 95%) | none |
| demo-multi-pos run (28 days) | 200; seasonal naive (short history) | 200; same. Short history uses baselines only, so the missing packages don't matter here |

## 4a. Confirming F-01 on the real image (Mohamed's Mac, Docker Desktop running)

Build from a clean export of the branch, not from the working copy (N-08):
```
cd ~/Desktop/brancheye
rm -rf /tmp/be-build && mkdir /tmp/be-build
git archive ai/phase-a-baseline ai | tar -x -C /tmp/be-build
cd /tmp/be-build/ai
docker build -t brancheye-ai:baseline .
docker run --rm brancheye-ai:baseline python docs/review/evidence/phase-a/container_check.py
```
`container_check.py` checks the ML packages, starts the mock and the API inside the container, runs the demo tenant and prints a verdict. Tested 16 Dec in env-image (prints "F-01 CONFIRMED") and in env-full as a control (prints "NOT reproduced").

**Result on the real image (16 Dec 2026, Mohamed's MacBook Pro, Docker Desktop, image `brancheye-ai:baseline`):**
```
1) ML packages:
   statsmodels: MISSING
   lightgbm: MISSING
   sklearn: MISSING
2) /internal/health: {'status': 'ok'}
3) POST /internal/runs demo-coffee-chain: HTTP 200, forecast engine = failed
4) forecasts published to the mock: 0
   last API error: ModuleNotFoundError: No module named 'statsmodels'

VERDICT: F-01 CONFIRMED on the real image (forecast fails, run still returns 200)
```

## 5. Audit findings

Verdicts: **confirmed**; **changed** (real but different from the audit); **downgraded**; **fixed**; **pending** (needs evidence I couldn't get).
Line numbers are at `5695136`.

| ID | Audit sev. | Verdict | Evidence | Notes for the fix |
|---|---|---|---|---|
| F-00 | CRITICAL | confirmed | `docs/dotnet/DOTNET_INTEGRATION.md` lines 31-36: contracts 1 Jan, data 26 Feb, results 12 Mar, tools 2 Apr, chat 23 Apr, scheduler 14 May 2027 | Scope decision, not a code bug |
| F-01 | HIGH | **changed, more severe; confirmed on the real Docker image** (§4a) | Dockerfile line 4 `\|\| true` is only a cache layer; line 6 installs again **without** it, so install errors are not hidden. But `ml` is never installed, and `candidates.py` lines 58-61 don't catch `ImportError`, so the forecast engine **fails** for every tenant with ≥56 days of history (e2e table above). The run still returns 200 | Install `ml` from a lock; turn `ImportError` into `ModelError` (or fail at startup); readiness check (N-01) |
| F-02 | HIGH | confirmed | Actions (16 Dec, signed in as M12803): 3 runs in total, all "Deploy to GitHub Pages" on `main`, all failed; the "AI service" workflow isn't even listed, because `ai.yml` has never been on `main`. Triggers: push to `main` only and `pull_request`, both filtered to `ai/**` (ai.yml lines 6, 8), plus `workflow_dispatch`; installs `.[dev]`. Reproduced: 22 failed + 7 errors without `ml` | Install `.[dev,ml]`; the first PR runs it |
| F-03 | MEDIUM | **downgraded to INFO** | `httpx2` 2.18.1 is a declared dependency of `anthropic` 2.21.0, the version resolved today (`Requires-Dist: httpx2<3,>=2.0.0`; 2.20.x, also allowed by `anthropic>=2.20`, not checked), project `github.com/pydantic/httpx2`, BSD-3, maintained by Pydantic Services. The test collects and passes in env-ci and env-full | Declare `httpx2` in the `dev` extra, since the test imports it directly |
| F-04 | HIGH | confirmed | `marts.py` line 40 `.bfill()`: an item first priced 1 Mar gets that price on 1 Jan. Line 50: a blank `unit_cost` becomes 0, which matters only for products without a recipe (line 57 `base.update(cost)` overwrites it for recipe products; the demo has none without one). Line 56: a recipe item with no price becomes 0. Line 209: unknown cost becomes 0. Demo: blanking the best seller's cost **and its recipe** (3% of sales) moved mean cost_of_sales_pct from 23.74 to 22.91; removing one recipe item's prices (PK05) gave 22.82; no NaN anywhere. The demo itself has 0 back-filled items. All 15 `fillna` calls are classified in §5a | Keep NaN; coverage share; forward-fill only |
| F-05 | MEDIUM | confirmed, narrower | Untracked waste is already NaN with `waste_tracked` (tested: `test_untracked_waste_is_unknown_not_zero`). But these still count it as 0, by a documented choice (marts.py line 256 and lines 350-351): `branch_month.cost_of_sales_pct` (DXB: 29.9), `branch_daily.gross_profit` and `gross_margin_pct` (marts.py line 258; non-null on all 26 DXB trading days of 28 rows), and the **published** metrics engine `cost_of_sales_pct` at day and month grain (`engines/metrics/engine.py` lines 33-35: 26 of 26 daily DXB rows, 1 of 1 monthly). Latent: `operating_profit` and `operating_margin_pct` (marts.py lines 345, 347) would do the same for a branch with expenses but no waste source (not the case in the demo) | **On hold** (16 Dec): Mohamed is confirming the metric definition with the .NET developer |
| F-06 | HIGH | confirmed | `marts.py` line 179. On demo-multi-pos (RUH, JED in SA): Friday `is_weekend` = False, Sunday = True. The calendar is per tenant, not per branch | Per-branch calendar from the country |
| F-07 | CRITICAL | confirmed | No `ramadan`, `hijri`, `eid`, `payday` anywhere in production code (0 files). Declared closures exist in the forecast (tested with a 9-day Eid closure), but no endpoint supplies them | Phase 1 calendar layer |
| F-08 | HIGH | confirmed | `Branch` without timezone/currency gives UTC/USD; `Capabilities` gives USD/UTC with `reporting_currency` None. `SalesLine` has no tax, VAT, void or refund field; `net_amount` is `float` | Contract change: ask first |
| F-09 | MEDIUM | confirmed, with detail | Branch open 06:00-02:00: all **149,116** lines flagged "outside opening hours". The check is a **warning**, so it doesn't block, but the gate is noise for overnight cafes. Duplicate-key checks cover 6 tables; **7** have none (expenses, labour-hours, waste, purchases, stock-counts, item-prices, bom). One duplicated expense row passes the gate and adds 8,322.00 to opex. A negative qty is a warning only | Time-aware check; keys for all tables |
| F-10 | MEDIUM | confirmed | `branch_month` has no `is_final` or partial flag. Effect measured on the demo (`evidence/phase-a/f10-partial-month.txt`): with June sales cut at 15 June and June expenses already booked, operating margin reads **−22.1% / −17.8% / −9.8%** on branches 3 / 5 / 8, against +30.6% / +31.8% / +31.6% for the full month. Related: marts.py lines 342, 344 turn a month with no expense rows into opex 0 | `is_final`; hide or label margins for open months |
| F-11 | MEDIUM | confirmed | `app/main.py` line 35 `!=` | `hmac.compare_digest` |
| F-12 | MEDIUM | confirmed | `Settings(environment="prod", internal_api_key=40 chars)` is accepted with `dotnet_service_token="dev-service-token"`. `main.py` falls back to it when a run has no token | |
| F-13 | MEDIUM | confirmed | A mocked .NET 500 with a fake connection string and "IGNORE PREVIOUS INSTRUCTIONS" reaches the tool result verbatim, up to 300 characters (`evidence/phase-a/f13-check.txt`; path: `dotnet_client.py` lines 42/48, `tool_gateway.py` lines 96-97, `loop.py` lines 89-91). The loop wraps it as JSON data, which limits but doesn't remove the risk | Fixed codes; log the body server-side |
| F-14 | MEDIUM | confirmed | `app/tenancy.py` lines 42-51 `threading.Lock`; `connect/signal_store.py` line 38 `check_same_thread=False`; `connect/orchestrator.py` line 88 `except Exception`; no timeout anywhere in the orchestrator | Phase 2 |
| F-15 | MEDIUM | confirmed | `llm_timeout_s` 120, `llm_max_retries` 1, `MAX_TOOL_ROUNDS` 6. Worst case 6 LLM calls (`loop.py` line 72; no final call after round 6) × 2 attempts (`local_llm.py` line 120) × 120 s = **1,440 s** of LLM wait against the 60 s gateway (`DOTNET_INTEGRATION.md` line 373). This is not a hard ceiling: the 120 s timeout applies per httpx operation, and .NET tool calls add up to 60 s each. No deadline in `agent/loop.py` | |
| F-16 | MEDIUM | confirmed | `get_forecast`: "Sales/orders forecast", `horizon_days` max 28; engine `HORIZON_DAYS` = 14, net sales only | |
| F-17 | HIGH | confirmed | 9 of the 12 registered engines (`engines/registry.py`) are `PlannedEngine`. `engines/` holds 11 packages; the 12th engine is `connect/insight_builder.py` | Phase 4+ |
| F-18 | LOW | confirmed | `ai/README.md` line 29 says "23 test" (346 today); `ARCHITECTURE.md` lines 109-119 list forecast as "planned"; `docs/LOCAL_MODELS.md` line 106 points to a PR description that doesn't exist | |
| F-19 | INFO | confirmed | Intervals rejected on branches 3, 5, 8 (coverage 98%, 93%, 95%) | |
| F-20 | INFO | **partly fixed** by `5695136` | `notebooks/README.md` line 28 now marks the 10.3% WAPE "not an independent out-of-sample result" and points to Rossmann Stage 2; "89.7%" is gone from the README. But notebook 03's saved output (cell 11) still prints `accuracy_%` 89.71 for LightGBM; the caveat is only in markdown cell 26 | Clear or annotate that output |
| F-21 | LOW | confirmed | Dockerfile: no `USER`, no `HEALTHCHECK`, no lock file; base `python:3.12-slim` is not pinned by digest | |
| F-23 | MEDIUM | confirmed | `eval/agent_cases.json` has 12 cases. `eval/agent_eval.py` line 213 always allows 0-10, and rounding to 0-2 decimals is accepted. No committed results | |
| F-24 | LOW | confirmed | Run #3 (`710d5f9`, run 48577290175): "Failed to create deployment (status: 404) ... Ensure GitHub Pages has been enabled", 3 errors and 1 warning ("Node.js 20 is deprecated"). The build step itself passes. The README's live demo points to `mohamedelkatry.github.io/branchEye/`, so Pages is served from another repo | Enable Pages here, or remove `pages.yml` (frontend team) |
| F-28 | MEDIUM | confirmed | The forecast targets daily net sales per branch only | |
| F-31 | INFO | confirmed | Anthropic adapter present; off by default (`llm_provider="local"`, `llm_fallbacks=False`) | |
| F-32 | LOW | confirmed | This branch: `vite.config.js` line 5 `"/branchEye/"`. `origin/main` `710d5f9` (10 Dec): `` `/${repo}/` `` | Merge main |
| F-33 | LOW | confirmed | PR list: 0 open, 0 closed. 39 commits on all branches, 3 merge commits; the only PR merge is #1 from the frontend's earlier repo. Branch protection can't be read with M12803 (settings pages return 404, so no admin rights) | Repo admin turns on protection for `main` |

## 5a. Every `fillna` in `data/marts.py` (15 calls)

| Line | What it fills | Verdict |
|---|---|---|
| 50 | product `unit_cost` missing → 0 | **bug** (F-04), for products without a recipe |
| 56 | recipe item without a price → 0 | **bug** (F-04) |
| 94 | inventory window parts (count variances etc.) with no rows → 0 | probably a true zero (no movement); re-check in Phase 1 |
| 209 | sales line cost not found → 0 | **bug** (F-04) |
| 210, 297 | `master_product_id` falls back to the product's own id | fine (not a zero) |
| 236 | daily waste with no record → 0 | true zero for tracked branches; untracked branches are reset to NaN by `_untracked` |
| 256 | untracked waste → 0 in gross profit | **choice to revisit** (F-05) |
| 283 | hourly net_sales/orders with no sales → 0 | true zero on trading days |
| 295 | product × day with no sales → 0 qty/sales/cost | true zero by design (`_activity_grid` starts each pair at first possible activity) |
| 314 | empty `order_type` → "" | fine |
| 321 | item × day movements with no rows → 0 | true zero for movements; check untracked waste in Phase 1 |
| 338 | monthly waste with no record → 0 | true zero for tracked branches; untracked reset to NaN |
| 342, 344 | month with no expense rows → opex and labour 0 | **risk**: a month whose expenses aren't booked yet shows full profit (see F-10) |

## 6. New findings

| ID | Sev. | Where | Finding | Suggested fix |
|---|---|---|---|---|
| N-01 | MEDIUM | `app/main.py` lines 53-54 (health), 57-77 (`run_engines`) | A broken deployment looks healthy: `/internal/health` always returns "ok", and `POST /internal/runs` returns 200 while the forecast engine has failed. .NET must read `status.forecast` to notice | A readiness check that imports the ml packages; a top-level run outcome (`ok` / `partial` / `failed`) |
| N-02 | LOW | repo-wide | `ruff format` isn't enforced: 77 of 116 files would change | Decide: one formatting-only PR, or leave format out of CI. Never mix it into a feature PR |
| N-03 | LOW | `data/quality.py` lines 95-108 | The per-row Pydantic check samples the first 200 rows per table. Base types are checked on every row (`check_types`), but enum (`Literal`) values beyond row 200 aren't | Vectorised enum check |
| N-04 | INFO | `tests/test_rossmann_*.py` | Without the Kaggle files (as in CI), all 18 Rossmann data tests skip, so the Rossmann adapter never runs in CI. 2 tests need saved Stage 2 results and skip even locally | A tiny synthetic Rossmann-shaped fixture for CI |
| N-05 | INFO | `ai/pyproject.toml` | `dev` pulls in the `anthropic` SDK (free to install; only API use costs money); `ml` isn't in `dev` | Phase 0: `dev` includes `ml`, or CI installs `.[dev,ml]` |
| N-06 | INFO | tooling | The GitHub plugin (account M12803) gets 404 on `BranchEye-DT/brancheye`: the app isn't granted to the org | Grant the GitHub app access to the org, or keep using the browser |
| N-08 | MEDIUM | `ai/` (no `.dockerignore`) | `docker build` from a working copy sends everything under `ai/` and `COPY . .` keeps it: today that's an 829 MB `.venv`, `.mypy_cache`, and the Kaggle Rossmann files, which must not be redistributed. Not seen in CI only because CI doesn't build the image | Add `.dockerignore` (venvs, caches, `datasets/rossmann/`, notebooks outputs) in Phase 0 |
| N-07 | INFO | local tree | The working copy has `ai/.mypy_cache`, so mypy has been run locally, but it isn't in CI | Phase 0 type checker |

## 7. GitHub state (16 Dec 2026, read in the built-in browser as M12803)

| Item | State |
|---|---|
| Repo | `BranchEye-DT/brancheye`, private |
| Branches | `main` (default), `feat/ai-notebooks`, `feat/ai-service`, `fix/hardening`. `origin/main` is 1 commit ahead of this branch (`710d5f9`, Pages base path); this branch is 17 commits ahead of `origin/main` |
| Pull requests | 0 open, 0 closed |
| Actions | 3 runs, all "Deploy to GitHub Pages" on `main`, all failed at "create deployment (404)"; Node.js 20 deprecation warning. The "AI service" workflow has never run and isn't listed |
| Branch protection | Not readable: settings pages return 404 for M12803, so this account has no admin rights. Turning on protection for `main` needs a repo or org admin (possibly MohamedElkatry) |
| GitHub plugin | 404 on this repo (N-06) |

## 8. Phase 0 inputs (decided by Mohamed, 16 Dec 2026)

1. **Order.** The format-only PR (`ai/format-ruff`) merges first. Every Phase 0 branch is cut from `feat/ai-notebooks` after that merge.
2. **F-01 is the first item of Phase 0:** install the `ml` extra from a lock file; the build fails on any install error; `ImportError` in an engine becomes a failed run status, not HTTP 200 with "ok" (this also closes N-01); `evidence/phase-a/container_check.py` (or its successor) runs in CI against the built image.
3. **Pin ruff 0.17.7** in the `dev` dependencies so CI and local formatting match, then turn on `ruff format --check` in CI.
4. **N-08** (`.dockerignore`) is in Phase 0.
5. **F-05 is on hold** until the metric definition is confirmed with the .NET developer.
6. From this baseline: F-03 becomes a one-line `pyproject` change (declare `httpx2`); F-20 shrinks to clearing one notebook output; CI installs `.[dev,ml]` (expected green apart from the 20 Rossmann skips, N-04); the image acceptance test checks `status.forecast == "completed"`, not HTTP 200.
7. Branch protection on `main` needs an org or repo admin; M12803 has no admin rights. Find out who that is, because "required checks" is part of the Phase 0 acceptance.
