# Phase 0 plan: build and prove

Status: **approved by Mohamed on 16 Dec 2026 (15:25 Cairo)**. Decisions: D1 approved with a condition (see 1d); D2 uv; D3 3.11 and 3.12; D4 and D5 Mohamed is asking the org admin and the frontend owner; D6 approved with a **90%** coverage gate; D7 PR #2 merged; the branch is cut from `feat/ai-notebooks` at `0a112d2` (PR #1 merge `f606bb1`, PR #2 merge `0a112d2`).
Written 16 Dec 2026, after PR #1 (ruff format) was merged into `feat/ai-notebooks`. Inputs: `ai/docs/review/BASELINE.md` §8 (Mohamed's decisions of 16 Dec) and the 10/10 prompt, section 8 Phase 0.
Deadline in the prompt: 31 Dec 2026. Estimate: about 2 working days of agent time, plus review rounds.

## 1. Objective

A reproducible image that really forecasts, and CI that proves it on every PR. F-01 comes first.

**Done when:**
1. On a PR, CI is green with every job below. That includes a container smoke test on the **built image** that requires `forecast == "completed"` and at least one forecast published (not HTTP 200).
2. The image installs from a lock file, fails the build on any install error, runs as non-root, has a healthcheck, and contains no `.venv`, caches or Kaggle data.
3. A missing ML package can never again look healthy: `/internal/health` and `POST /internal/runs` answer 503 with the missing package named, and the forecast engine can't quietly fall back to seasonal naive.

## 2. Findings this phase closes

| ID | Source | How |
|---|---|---|
| **F-01** | audit (confirmed on the real image) | item 1 |
| **N-01** | baseline | item 1 |
| **N-08** | baseline | item 1 (`.dockerignore`) |
| F-21 | audit | item 1 (non-root, healthcheck, lock, pinned base) |
| F-02 | audit | item 2 |
| F-03 | audit (downgraded) | item 2: declare `httpx2` in `dev` |
| N-02 | baseline | item 2: ruff pinned at 0.17.7, `ruff format --check` in CI |
| F-24 | audit | item 3 (depends on D5) |
| F-32 | audit | item 3: merge `main` |
| F-33 | audit | item 3: PRs with required checks (needs an admin, D4) |
| F-18 | audit | item 4: docs drift |
| F-20 | audit (partly fixed) | item 4: clear notebook 03's saved "89.71" output |
| N-05, N-07 | baseline | item 2 (CI installs `ml`; mypy in CI) |

Not in Phase 0: F-05 (on hold), and everything listed for Phase 1 and later.

## 3. Work items, in order

Each item starts with a test that fails on today's code (rule 3), then the fix.

### Item 1: F-01, a deployment that really forecasts (first, as decided)

**1a. Lock file.** `uv lock` produces a committed, universal `ai/uv.lock` (resolves for linux/amd64, linux/arm64 and macOS). `requires-python` stays `>=3.11`. Ruff is pinned `ruff==0.17.7` in `dev`. ADR-0001 records the choice of uv over pip-tools.

**1b. Dockerfile** (`ai/Dockerfile`):
- base `python:3.12-slim` pinned by digest `sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016` (multi-arch index, read on Mohamed's Mac on 16 Dec: Docker registries are blocked from the agent's shell); `uv` 0.13.9 copied from `ghcr.io/astral-sh/uv` (the same version that writes `uv.lock`);
- `uv sync --frozen --no-dev --extra ml`: no `|| true`, so the build fails if the lock and pyproject disagree or any install fails;
- a non-root `app` user; `HEALTHCHECK` calling `/internal/health`; `EXPOSE 8000` and the same `CMD`.

**1c. `.dockerignore`** (N-08): `.venv`, `**/__pycache__`, `.mypy_cache`, `.ruff_cache`, `.pytest_cache`, `.cache`, `datasets/rossmann/`, `notebooks/outputs/`, `*.egg-info`, `.env`.

**1d. A missing package fails loudly, never silently.** Today `ImportError` escapes the forecast candidates. Note: the audit's suggestion to turn it into `ModelError` would be *wrong* here. `engines/forecast/engine.py` line 170 serves seasonal naive on `ModelError`, so a broken image would quietly serve the baseline everywhere. Instead:
- `engines/forecast/candidates.py`: an `ImportError` becomes a new `MissingDependencyError` (never a `ModelError`). The backtest and engine let it propagate, and the orchestrator marks the engine `failed` with "missing package: statsmodels".
- A new `app/readiness.py` lists the packages each engine needs and checks them once at startup.
- `GET /internal/health`: **200** `{"status": "ok"}` when ready; **503** `{"status": "not_ready", "missing": ["statsmodels", ...]}` otherwise. The Docker healthcheck then fails too.
- `POST /internal/runs`: **503** `{"detail": "deployment error: missing packages [...]"}` before any work when an engine that would run lacks its packages. The chat endpoint keeps working, since it needs none of them. That's why I'd answer 503 rather than crash at startup: a crash would also take the assistant down.
- The run response gets a top-level `outcome`: `completed` (no engine failed), `partial` (at least one failed, others completed) or `failed` (the quality gate blocked, or every engine failed). The per-engine `status` stays as it is.
- **Contract change (D1, decided 16 Dec):** the `outcome` field and the 503 from `/internal/health` are approved. **The 503 on `POST /internal/runs` needs the .NET developer's confirmation before it ships**, so it's built behind `BE_REFUSE_RUNS_WHEN_NOT_READY`, **off by default**. With it off, a run with missing packages still answers 200, but the forecast engine is `failed` with "missing package: …" and `outcome` is not `completed`. The full change goes into a new `ai/docs/dotnet/CONTRACTS_CHANGELOG.md` and into `DOTNET_INTEGRATION.md` §7 and §8, with the runs-503 marked "pending .NET confirmation".

**1e. Container smoke test in CI.** `ai/scripts/container_smoke.py`, grown from Phase A's `container_check.py`, exits non-zero unless all of these hold:
- the ML packages import;
- health is 200 `ok`;
- the demo run returns 200 with `outcome == "completed"`, `status.forecast == "completed"` and at least 1 forecast published;
- the process runs as uid ≠ 0;
- `/srv/.venv` and `/srv/datasets/rossmann` don't exist in the image.

A negative test builds an image variant *without* `ml` and expects health 503 and runs 503. That proves the guard works, not just the happy path.

Tests written first, each failing today:
- `test_readiness.py`: health 503 and runs 503 with a simulated missing `statsmodels` (import monkeypatched); 200 when present.
- `test_forecast_missing_dependency.py`: a missing package raises `MissingDependencyError` and is **not** served as seasonal naive.
- `test_run_outcome.py`: `outcome` is `partial` when one engine fails, `completed` when none do, `failed` when the gate blocks.
- The container smoke test above (in CI).

### Item 2: CI that runs and means something (F-02, F-03, N-02)

`ai.yml` rewritten:
- **Triggers:** `pull_request` into any branch, and `push` to `main` and `feat/ai-notebooks`, both with the `ai/**` and workflow path filters; plus `workflow_dispatch`.
- **Actions** pinned by commit SHA, at the latest major that runs on Node 24 (fixes the deprecation warning). Exact versions are checked when implementing.
- **Jobs:**
  1. `lint`: `ruff check`, `ruff format --check` (ruff 0.17.7 from the lock), and `hadolint ai/Dockerfile`.
  2. `types`: mypy over every package. The 28 errors measured today get fixed; `--strict` applies to `contracts`, `agent`, `app` and `clients` (3 errors today). Strict mode for `data` and `engines` (48 errors) moves to Phase 1, where that code changes anyway. Any type fix that would change behaviour stops for review.
  3. `test`: matrix Python 3.11 and 3.12, `uv sync --frozen --extra dev --extra ml`, `pytest` with `pytest-cov` and `pytest-timeout`, `--cov-fail-under=90` (D6; 96% measured today). The contracts drift check stays.
  4. `security`: `pip-audit` on the lock, `bandit` (medium severity and up), `gitleaks` on the full history.
  5. `image`: `docker build`, `trivy` on the image (fail on fixable HIGH/CRITICAL), then the container smoke test and the negative test from 1e.
- **F-03:** `httpx2>=2,<3` declared in `dev`, since `tests/test_anthropic_llm.py` imports it directly.
- **`pre-commit`** config committed (`ai/.pre-commit-config.yaml`): ruff check, ruff format, gitleaks, hadolint. This replaces Claude Code hooks, because `.claude/` is git-ignored.

### Item 3: repository hygiene (F-32, F-24, F-33)

- **F-32:** merge `origin/main` into the Phase 0 branch. It's clean: `main` changes only `frontend/vite.config.js`, which this branch hasn't touched since they split. This is the only frontend change, and it's the frontend team's own commit.
- **F-24:** per D5. Either Pages gets enabled for this repo by an admin, or `pages.yml` is removed (the live demo is served from `mohamedelkatry.github.io/branchEye/`). That workflow is the frontend team's, so it stays untouched without their yes.
- **F-33:** after this PR is green, an admin turns on protection for `main` and `feat/ai-notebooks`: PRs required, the 5 CI jobs required, no force push (D4). M12803 can't do this.

### Item 4: docs (F-18, F-20)

- `ai/README.md` (test count, commands with uv), `ARCHITECTURE.md` (engine table: forecast implemented), `docs/LOCAL_MODELS.md` line 106 (remove "results in the PR description"), `docs/FORECAST_ENGINE.md` (image and install notes), `CLAUDE.md` (commands, known state), and a new `ai/CHANGELOG.md`.
- F-20: clear the saved outputs of `notebooks/03_forecast.ipynb` cell 11 with `nbformat` (no code change), so "89.71" no longer appears.

## 4. Order and branch

- One branch, `ai/phase-0-build`, cut from `origin/feat/ai-notebooks` after your PR #1 merge.
- Commits in item order, so the PR can be reviewed commit by commit: merge main, then 1a-1e, then 2, then 4.
- One PR into `feat/ai-notebooks`. I don't merge it.
- **Recommended first:** merge PR #2 (Phase A docs) before I cut the branch. Phase 0 edits `CLAUDE.md` and points to `BASELINE.md`, which only exist on PR #2.

## 5. Reviews before the PR goes to you

- `engineering:code-review` (Anthropic Engineering plugin, now installed; its SKILL.md is read before first use) on the full diff, plus a security review of `app/`, the Dockerfile and CI.
- One independent reviewer agent that hasn't seen the work checks the "done when" list against CI logs and the diff.
- ADRs in `ai/docs/adr/`: 0001 uv lock file; 0002 the deployment-error contract (503 + `outcome`).
- Then `PHASE_0_REPORT.md` with the section 11 contents and an updated scorecard with evidence.

## 6. Decisions needed from you

- **D1. The run and health contract (stop-and-ask: .NET consumes it).** Approve: 503 on `/internal/health` and `/internal/runs` when ML packages are missing, plus a new top-level `outcome` on run responses. It's additive apart from the new 503. The alternative is to keep HTTP 200 and only add `outcome`, which is weaker: a broken image would still pass health checks.
- **D2. Lock tool:** uv with `uv.lock` (recommended; already used locally), or pip-tools with hashed requirements.
- **D3. Python versions in CI:** 3.11 and 3.12 (recommended, matching `requires-python`), or 3.12 only.
- **D4. Branch protection:** who administers `BranchEye-DT` (MohamedElkatry?) and can turn it on after this PR?
- **D5. F-24 Pages:** ask the frontend owner whether to enable Pages here or remove `pages.yml`. Until they answer, Phase 0 leaves it alone and F-24 stays open.
- **D6. Gates:** coverage ≥95% overall; mypy strict now only on `contracts`, `agent`, `app` and `clients`; trivy fails on fixable HIGH/CRITICAL only (unfixable base-image CVEs are reported, not blocking). Approve, or name other thresholds.
- **D7. PR #2 first:** merge the Phase A PR before I cut the Phase 0 branch (recommended), or cut now and resolve `CLAUDE.md` later.

## 7. Risks

- Type fixes could touch engine code. Every fix keeps tests green and no output may change; a fix that would change an output stops for review.
- Trivy may flag base-image CVEs with no fix available. Handled by D6 (report, don't block).
- `bandit` may be noisy (e.g. `assert` in tests, subprocess in the smoke script). Tests are excluded; each suppression in production code carries a reason.
- uv on the runner and in Docker must agree with the lock. CI uses `--frozen`, so any drift fails the build instead of resolving silently.
  - **Correction (16 Dec 2026, during implementation):** `--frozen` does *not* check the lock against `pyproject.toml`; `--locked` does. CI and the Dockerfile use `--locked` (code review finding; tested in a scratch copy, see ADR-0001).
- `git fetch` doesn't work from my shell (no GitHub credentials), so you'll need to run one `git fetch` before I cut the branch, and push it at the end.

## 8. Not in Phase 0

F-05 (on hold), F-04/F-06/F-07/F-08/F-09/F-10 (Phase 1), F-11 to F-15 (Phase 2), the job queue and Postgres, and any model or forecasting change.
