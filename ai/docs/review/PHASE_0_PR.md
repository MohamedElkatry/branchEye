# Phase 0: build and prove

Base: `feat/ai-notebooks`. Plan: `ai/docs/plans/PHASE_0.md` (approved 16 Dec 2026).

## What changed
The image installs the `ml` extra from `uv.lock` and **really forecasts**. A missing or broken package can no longer look healthy. CI runs on every PR: lint, types, tests on 3.11 and 3.12 with a 90% coverage gate, dependency, code, secret and image scans, and both container smoke tests on the built image.

## Findings closed
| ID | How | Proof |
|---|---|---|
| F-01, N-01 | lock + `ml` in image, `libgomp1`, `MissingDependencyError`, health 503, run `outcome` | `tests/test_readiness.py`; `container_smoke` on the real image: ALL CHECKS PASSED (ready and not-ready) |
| F-21, N-08 | non-root (uid 10001), HEALTHCHECK, digest-pinned base, `.dockerignore` | smoke `--in-container` checks; healthcheck `healthy` (ml) / `unhealthy` (no ml) |
| F-02, N-05, N-07 | `ai.yml` rewritten: 5 jobs | this PR's checks |
| F-03 | `httpx2` declared in `dev` | `uv.lock` |
| N-02 | ruff 0.17.7 pinned, `ruff format --check` in CI | lint job |
| F-32 | `main` merged (Pages base path) | `beda8aa` |
| F-18 | README, ARCHITECTURE, LOCAL_MODELS, FORECAST_ENGINE, CLAUDE.md, CHANGELOG | diff |
| F-20 | notebook 03 output "89.71" cleared | `grep -c 89.71` = 0 |

Still open: **F-24** (Pages, D5) and **F-33** (branch protection, D4). Both need other people.

## Measured locally (16 Dec 2026, Mohamed's Mac)
- Tests: 355 passed / 20 skipped without Kaggle data (as in CI); 3.11: 353/20 before the last two tests were added; with data: 0 skipped. Coverage 96.41%.
- The 346/20 vs 361/2 question: the run couldn't see the git-ignored Kaggle files and the saved Stage 2 results. Reproduced exactly with `BE_ROSSMANN_DIR=/nonexistent`. No code regression. `tests/skip_guard.py` now fails CI on any skip other than those two reasons.
- ruff, ruff format, mypy (strict on app, contracts, clients, agent), hadolint, actionlint: clean.
- pip-audit: 0 known vulnerabilities. bandit (medium+): 0 after B324 (SHA-1 signal ids marked `usedforsecurity=False`, output pinned by a test). gitleaks (full history): 0 after allowlisting the README's two mock dev keys by fingerprint.
- trivy: fixable HIGH/CRITICAL **0** (Debian security updates applied in the image); 49 HIGH with no Debian fix, CRITICAL 0. Listed in CI, not blocking (D6).
- Demo forecast in the image: completed, 1 forecast published (demo data, not product accuracy).

## Reviews
- **/code-review (high):** 3 important, 1 pre-existing, 6 nits.
  - Fixed, each with a failing test first: `requires_package` now catches every import failure (a ValueError from a numpy ABI mismatch used to fall back to seasonal naive); the skip guard counts collection-time skips; `--frozen` → `--locked` (`--frozen` doesn't check the lock against pyproject; tested).
  - Nits fixed: healthcheck timeout, `.dockerignore` env files, smoke script exits early with the log when a server crashes.
  - Left, with reason:
    - `regular_series` back-fills weekday gaps (pre-existing, CLAUDE.md rule 6): Phase 1, with F-04.
    - Health 503 shows import error text without the key: a C-001 shape change; Phase 2 with F-11/F-13.
    - `outcome` is `completed` when every engine skipped, and the refuse flag checks all planned engines: contract semantics, raised with Mohamed and the .NET developer.
- **/security-review:** no vulnerability at confidence ≥ 8.

## Contract changes
C-001 (`outcome`, health 503) approved (D1). The 503 on runs stays off behind `BE_REFUSE_RUNS_WHEN_NOT_READY` until the .NET developer confirms.

🤖 Generated with [Claude Code](https://claude.com/claude-code)

https://claude.ai/code/session_013HrNw1MWVHE2R6BUx3UQD6
