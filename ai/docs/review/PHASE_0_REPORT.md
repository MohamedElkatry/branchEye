# Phase 0 report: build and prove

PR #3 (`ai/phase-0-build`) merged into `feat/ai-notebooks` as **`9e0418a`** on 16 Dec 2026 by Mohamed. Plan: `docs/plans/PHASE_0.md`. PR description with the review details: `PHASE_0_PR.md`.

## What changed
The Docker image now installs the `ml` extra from a committed `uv.lock` (checked with `--locked`), runs as a non-root user with a healthcheck, and **really forecasts**. A missing or broken ML package can no longer look healthy: the engine is marked failed, the run carries `outcome`, and `/internal/health` answers 503 (C-001). CI was rewritten and ran green on the PR. It runs:
- lint, format and Dockerfile lint;
- mypy;
- tests on Python 3.11 and 3.12 with a 90% coverage gate and a skip guard;
- dependency, code, secret and image scans;
- both container smoke tests on the built image.

## CI on PR #3 (reported by Mohamed)

| Job | Result | Time |
|---|---|---|
| image (build ×2, trivy, smoke, negative smoke, healthcheck) | passed | 5 min |
| lint (ruff check, ruff format, hadolint) | passed | 30 s |
| security (pip-audit, bandit, gitleaks) | passed | 29 s |
| test, Python 3.11 | passed | 4 min |
| test, Python 3.12 | passed | 4 min |
| types (mypy) | passed | 40 s |

## Findings closed

| ID | Proof |
|---|---|
| F-01, N-01 | `tests/test_readiness.py` (missing package → health 503, forecast `failed`, `outcome` not `completed`; native-library and any import failure → `MissingDependencyError`, never seasonal naive); CI `image` job: `container_smoke` ALL CHECKS PASSED with and without `ml` |
| F-21, N-08 | smoke `--in-container`: uid 10001, nothing writable but `.cache`, no `.venv`, Kaggle data or notebooks in the image; healthcheck `healthy` / `unhealthy` |
| F-02, N-05, N-07 | `.github/workflows/ai.yml`, 6 checks green on PR #3 |
| F-03 | `httpx2` declared in `dev` |
| N-02 | ruff 0.17.7 pinned; `ruff format --check` in CI |
| F-32 | `main` merged (`beda8aa`) |
| F-18 | README, ARCHITECTURE, LOCAL_MODELS, FORECAST_ENGINE, CLAUDE.md, new CHANGELOG |
| F-20 | notebook 03's "89.71" output cleared |
| (new) | test count drop explained (Kaggle files not visible); `tests/skip_guard.py` fails CI on any other skip, including collection-time skips |

**Still open:** F-24 (GitHub Pages, D5) and F-33 (branch protection, D4), both waiting on other people.

## Tests and coverage

| | Before (baseline, `5695136`) | After (`9e0418a`) |
|---|---|---|
| CI install | `.[dev]`, no `ml`: 22 failed, 7 errors | `--locked` dev + ml: green |
| Suite without Kaggle data | 326 passed, 20 skipped | 355 passed, 20 skipped (allowed reasons only) |
| Suite with Kaggle data (local) | 344 passed, 2 skipped | 370 passed, 0 skipped (measured at `6a45431`; not re-run with the data after the last 5 tests were added) |
| Coverage (app, contracts, clients, data, engines, connect, agent) | 96% (measured, not gated) | **96.41%**, gate 90% |
| mypy | 28 errors, not in CI | 0; strict on app, contracts, clients, agent |

## Scans (HIGH / CRITICAL)

| Scanner | Result |
|---|---|
| pip-audit (locked runtime deps) | 0 known vulnerabilities |
| bandit (medium+) | 0, after B324 (SHA-1 signal ids marked `usedforsecurity=False`, output pinned by a test) |
| gitleaks (full history) | 0, after allowlisting the README's two mock dev keys by fingerprint |
| trivy (image) | **fixable HIGH/CRITICAL: 0** (Debian security updates applied in the image). 49 HIGH with no Debian fix yet, 0 CRITICAL: listed in CI, not blocking (D6) |
| hadolint, actionlint + shellcheck | clean |

## Metrics measured
- Demo forecast inside the image: completed, 1 forecast published to the mock. **Demo data, not product accuracy.**
- No forecast, eval or performance measurement was in Phase 0's scope.

## Tools and skills used

| Tool / skill | What it found or changed |
|---|---|
| `/code-review high` | 3 important findings, all fixed with failing tests first:<br>• `--frozen` does not check the lock (now `--locked`)<br>• non-ImportError import failures fell back to seasonal naive<br>• collection-time skips escaped the guard<br>Plus 6 nits (3 fixed, 3 deferred with reasons) and 1 pre-existing (back-fill in `regular_series`, now forecast step 2) |
| `/security-review` | no vulnerability at confidence ≥ 8; optional hardening (health error text without the key) deferred to Phase 2 |
| uv 0.13.9, ruff 0.17.7, mypy 2.4.1, pytest-cov, pytest-timeout | lock, lint, types, coverage gate, timeouts |
| pip-audit 2.10.1, bandit 1.9.4, gitleaks 8.30.1, trivy 0.77.0, hadolint 2.16.1, actionlint | scans, all pinned by version and image digest |
| pre-commit | ruff, gitleaks, hadolint hooks (repo root, scoped to `ai/`) |

## Scorecard (audit section 4; my judgement against the evidence listed)

| Area | Audit | Now | Evidence / what keeps it below 10 |
|---|---|---|---|
| Architecture | 7.5 | 7.5 | unchanged; queue, Postgres, timeouts are Phase 2 |
| Code quality | 7.5 | **8** | ruff and mypy in CI; strict on 4 packages. data and engines not strict yet (Phase 1) |
| Data engineering | 6 | 6 | unchanged; F-04, F-09, F-10 in Phase 1 |
| Business logic | 6 | 6 | unchanged; F-08 and reconciliation in Phase 1 |
| Forecasting | 6.5 | 6.5 | the image now forecasts, but no calendar, targets or live accuracy yet (forecast plan) |
| Anomaly detection | 2 | 2 | Phase 4 |
| Insights | 2.5 | 2.5 | Phase 4 |
| AI assistant | 7 | 7 | Phases 2 and 3 |
| Testing | 5.5 | **7.5** | full suite green in CI with `ml`, 96.41% coverage gated at 90%, container smoke test. No property tests or scheduled eval yet |
| Security | 6.5 | **7** | non-root image, 4 scanners in CI, 0 fixable HIGH/CRITICAL. F-11, F-12, F-13 open (Phase 2) |
| Performance | 4 | 4 | Phase 2 |
| Production readiness | 3 | **4** | reproducible image, healthcheck, smoke test in CI. No runbook, alerts, rollback or backup yet |

## Risks and decisions
- **Branch protection (D4)** is still off, so a direct push to `main` or `feat/ai-notebooks` is still possible. An org admin must turn on "require PR + the 6 checks".
- 49 unfixed HIGH Debian CVEs in the base image. Re-check when Debian ships fixes; CI lists them on every run.
- Pending .NET confirmation: the 503 on `POST /internal/runs` (C-001 part 3), and C-002 to C-010.
