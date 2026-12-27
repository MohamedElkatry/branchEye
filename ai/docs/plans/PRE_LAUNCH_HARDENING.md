# Pre-launch hardening (branch `fix/pre-launch-hardening`)

Status: in progress, 22 Dec 2026. Engine 0.15.0 on this branch (0.14.0 on `ai/main`). Approved scope: Mohamed's workflow "Production Hardening & Forecast Accuracy
Improvement" v3.2 (22 Dec 2026). Nothing here is pushed, merged or switched on without Mohamed's approval.

## Baseline
- Repository: `MohamedElkatry/branchEye` (git remote `brancheye`), production branch `ai/main`.
- `BASE_SHA` = `b14d8d3f5a15b53d519da4026e39d166b596c433` (engine 0.14.0). Worktree `../brancheye-ai-hardening`.
- Defaults left as they are: foundation + bias ON, weekday intervals ON, `BE_FORECAST_WORKERS=auto`,
  `BE_FORECAST_CALENDAR=0`, `BE_FORECAST_CLEANING=0`. Rule 7 is not changed on this branch.
- Experiments (tenant-wide Chronos-3, bias correction, weekly reconciliation) live on
  `feat/forecast-accuracy-experiments`, cut from this branch once the correctness fixes are in (`HARDENED_BASE_SHA`).

## Frozen holdout
The public test windows (Sandwich 2013-01-01..2013-03-17, Recruit 2017-01-01..2017-04-08) were opened on 19 Dec 2026
(engine 0.13.0) and are spent: `eval/benchmarks/test_freeze.json` lists both allowed keys and both have run;
`eval/forecast_benchmark.py` refuses a test run without `--final`, a key outside the freeze file, a reused key, or more
than two runs per dataset. Ordinary `pytest` never reads them (the benchmark tests use `tmp_path` fixtures). Any reuse
of those windows is labelled `CONTAMINATED_REUSE`. The final gate needs a new holdout that Mohamed approves.

## Test commands (from `ai/`)
- targeted: `pytest -o addopts="" -q tests/<file>.py`
- full suite, as CI: `pytest -o addopts="" -rs --timeout=300 --cov=app --cov=contracts --cov=clients --cov=data
  --cov=engines --cov=connect --cov=agent --cov-fail-under=90`
- lint and types: `ruff check .`, `ruff format --check .`, `mypy`
- security: `bandit -q -r app contracts clients data engines connect agent -ll`, pip-audit as in `.github/workflows/ai.yml`

## The 15 review findings (FORECAST_ANY_POS_PLAN.md §7, "Forecast engine optimization review", 22 Dec 2026)
Files in `engines/forecast/`, line numbers at b14d8d3. Each gets a failing test before its fix.

| ID | Location | Finding | Status |
|---|---|---|---|
| F1 | parallel.py:188 | one failing branch stops a tenant with 8+ branches | fixed, Task 1 (ea5b267) |
| F2 | parallel.py:302 | one killed worker loses the tenant's forecast | fixed, Task 1 (ea5b267) |
| F3 | foundation.py:127 | a broken torch install stops every forecast | fixed, Task 2b |
| F4 | engine.py:537 | a foundation failure makes a large tenant run twice, the second time serially | fixed, Task 2b |
| F5 | engine.py:569 | an optional target can discard a finished forecast | fixed, Task 2b |
| F6 | engine.py:663 | the live-accuracy step can discard a finished forecast | fixed, Task 2b |
| F7 | data_checks.py:350 | a branch that stopped selling months ago can publish a forecast for past dates | fixed, Task 2 (6589f21) |
| F8 | calendar_features.py:52 | Kuwait, Qatar, Bahrain, Oman, Jordan get no Ramadan or Eid | fixed with decision 2 (forecast on the calendar service, unverified fallback) |
| F9 | calendar_features.py:74 | a Saudi moon-sighting change also moves Egypt and the UAE | fixed, Task 2b (both call sites) |
| F10 | closures.py:115 | with two sales systems on one branch, half-received days can be trusted | fixed, Task 2 (6589f21) |
| F11 | engine.py:245 | the hourly split ignores Ramadan (hourly is gated off) | **not fixed: hourly forecasting is unsupported in 0.15.0** (off, never published, no consumer); conditions for support in `docs/FORECAST_ENGINE.md` |
| F12 | data_checks.py:165 | one sale just before opening can hide a day cut short | fixed, Task 2 (6589f21) |
| F13 | versioning.py:43 | torch/chronos versions are not in the config hash | fixed, Task 9 (`provenance.libraries`) |
| F14 | calendar_features.py:188 | calendar changes are not in the config hash | fixed, Task 2b (`calendar_tables`) |
| F15 | parallel.py:46 | a container CPU limit is ignored: too many workers | fixed, Task 2b |

## Tasks, in order
0 identity, baseline, holdout isolation · 1 parallel failure isolation · 2 closure-day states · 2b remaining findings +
Chronos-3 batch isolation · 3 POS parity tests · 9 provenance · interval diagnostics · 16 Calendar Context Service
(contract first, `docs/contracts/`) · 10/11 promotions and weekly closures behind OFF flags · .NET handoffs in
`docs/handoff/` · then the experiment branch. A checkpoint after each task is recorded in `CHANGELOG.md`.

## Promises made in handoffs (must be built or the handoff corrected)
- `docs/handoff/DURABLE_SYNC.md` §6: corrected (22 Dec): the backwards-`data_until` check is .NET's; the AI records
  each source's `data_until` in provenance (already done).
- `docs/handoff/POS_READINESS_L1_L8.md`, `CSV_EXCEL_FALLBACK.md`: `tests/test_pos_parity.py` (Task 3).
- `docs/contracts/CALENDAR_CONTEXT.md`: `data/calendar_context.py` and the `get_calendar_context` tool (Task 16).

## For the assistant branch (`feat/assistant-agents`), to rebase after Mohamed approves a merge
Nothing here is merged or pushed. Contract changes on this branch, all recorded in `docs/dotnet/CONTRACTS_CHANGELOG.md`:
- **C-015** `ForecastPoint.day_status`: the `get_forecast` tool passes it through, never sums `suspected_closure` or
  `declared_closed` days into totals, and says a `suspected_closure` day is not a reliable demand figure.
- **Engine 0.15.0** without schema change: `model_version` strings, config hash, per-source `provenance.sources`.
- **`calendar_context.v1`** (`docs/contracts/CALENDAR_CONTEXT.md`): the `get_calendar_context` tool schema; the
  service (`data/calendar_context.py`) is Task 16 on this branch. The tool wraps it and adds no date logic.
- **C-016 to C-019** proposed .NET requests (handoffs in `docs/handoff/`).
- **C-020** `provenance.calendar_version` (additive); live accuracy scores the originally issued forecast.
Files both branches may touch: `CHANGELOG.md` (this branch only adds the section "Engine 0.15.0, unreleased" at the
top), `docs/dotnet/CONTRACTS_CHANGELOG.md` (appends only), `contracts/results.py` (one optional field).

