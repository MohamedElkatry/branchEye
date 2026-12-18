# Phase A plan: baseline

Status: **approved by Mohamed on 16 Dec 2026 (14:16 Cairo)** with the recommended defaults for D1-D6: docs in `ai/docs/`, baseline at 5695136, image checked by an image-equivalent environment, git delete permission granted, run in the Claude app with independent reviewer agents, skills shortlist approved.
Written 16 Dec 2026. Branch on disk: `feat/ai-notebooks`, clean, up to date with origin.

## 1. Objective

Establish the real starting point before any fix. That means test results from clean environments, a verdict on each audit finding (confirmed, rejected or changed) with evidence, and any new findings. Deliverable: `BASELINE.md` (location: see decision D1).

## 2. What I already checked (read-only, 16 Dec)

These checks sharpen the plan. They are not the baseline.

| Item | What I saw | Effect on the plan |
|---|---|---|
| HEAD | `5695136` (16 Dec, "Rossmann out-of-sample evaluation"), one commit after the audited `bdc640d`. It adds 15 files, including 3 test files, `mock_dotnet/rossmann.py` and `FORECAST_V1_1_SPEC.md` | The baseline runs at **5695136** and covers the new commit too (D2) |
| F-01 Dockerfile | Line 4 `pip install -e . \|\| true` is a cache layer. **Line 6 installs again without `\|\| true`**, so a broken core install would still fail the build. The `ml` extra is never installed | F-01 looks **changed**: "install errors hidden" is overstated; "models missing from the image" stands. To be proven in A6 |
| F-01 candidates.py | Lazy imports at lines 66, 82, 95, 122, 149. Lines 58–61 catch only `ValueError`, `ArithmeticError` and `LinAlgError` | Matches the audit |
| F-02 ai.yml | Triggers: push to **main only** (paths `ai/**`), `pull_request`, `workflow_dispatch`. Installs `.[dev]` only | Explains why CI never ran: no PRs, and the AI work never reached main |
| F-03 | `import httpx2` at test_anthropic_llm.py line 10, used at lines 73, 74, 195, 196. A `.pyc` for Python 3.12 / pytest 9.2.0 exists in `tests/__pycache__`, so the suite was run locally at some point | Collection behaviour gets checked in A3 |
| F-04 / F-05 / F-06 | `marts.py`: `bfill` line 40; `fillna(0.0)` lines 50, 56, 209, 236, 256; `is_weekend = dow >= 5` line 179. Other `fillna(0)` calls at lines 94, 283, 295, 321, 338, 342, 344 still need classifying (some are true zeros) | A5 classifies every zero-fill |
| F-09 | `quality.py` lines 189–194 compare times as strings | Matches; reproduced in A5 |
| F-11 / F-12 | `main.py` line 34 uses `!=`; the `settings.py` prod validator checks only `internal_api_key` | Matches |
| Rossmann data | The Kaggle files **are present locally** in `ai/datasets/rossmann/` (git-ignored). Without them the Rossmann tests skip | Tests here will run more than CI would. I'll report both: with the data and with it hidden |
| `.gitignore` | `/docs/` and `/.claude/` are ignored at the repo root | `docs/plans` and `docs/review` **can never be committed**, and Claude Code hooks in `.claude/settings.json` can't be shared (D1, D5) |
| Machine | The shell is a Linux VM (aarch64) on your Mac. Python 3.10, `uv` installed, PyPI and GitHub reachable. **No Docker, no `gh`** | Environments come from `uv` with Python 3.12 (as CI uses) and 3.11 (the minimum). The image build needs D3 |
| GitHub | The GitHub plugin is enabled on your account (the audit's connector had failed) | I read Actions and PR history through it, read-only |

## 3. Tasks

All commands run in throwaway `uv` virtual environments **outside the repo** (`$HOME/venvs/` in the VM). Nothing runs against production or real tenant data. The only files I write in the repo are listed in section 5.

**A0. Branch and git access.** Cut `ai/phase-a-baseline` from `feat/ai-notebooks`. On this connection git cannot delete its own lock files, so `git branch` and `git commit` leave `.lock` files behind. I will ask once for delete permission on the `brancheye` folder, used only by git (D4).

**A1. CLAUDE.md** at the repo root, about 60 lines: section 3 rules of the prompt (shortened), folder map, ownership boundary, commands (`uv venv`, `pip install -e ".[dev,ml]"`, `ruff check .`, `pytest`, `make contracts`, `make mock`), "unknown is never zero", and the stop-and-ask list. Kept current each phase.

**A2. Three clean installs**, each recorded with `pip freeze`:
- `env-image`: `pip install -e .`, exactly what the Docker image gets;
- `env-ci`: `pip install -e ".[dev]"`, exactly what ai.yml gets;
- `env-full`: `pip install -e ".[dev,ml]"`, what the code needs.
Run on Python 3.12, plus `env-full` on 3.11 for the declared minimum.

**A3. Lint and tests**
- `ruff check .` and `ruff format --check .` (the format check is informational; it is not enforced today).
- `pytest -p no:cacheprovider --junitxml=... --durations=25` in `env-ci` and `env-full`, run once with the Rossmann data present and once on a copy of the tree without it (what CI sees). Collection errors are recorded separately from failures.
- Every failure is grouped by root cause: missing extra, `httpx2`, real bug, or environment.
- Real test count compared with the audit's "about 235" (plus the 3 new Rossmann files).

**A4. GitHub state** (read-only through the GitHub plugin): Actions runs per workflow, PR list, branch protection on main, differences between the 4 branches and `feat/ai-notebooks` (`git log --left-right`), and the Pages base-path drift (F-32).

**A5. Finding verification.** One small script per finding where a test can't show it. Scripts live in the VM, never in the repo.
- F-04 / F-05: build the marts on the demo tenant with one product cost blanked, and show the margin shift. Count lines priced by back-fill. Classify all 12 `fillna` calls as unknown-to-zero (bug) or true zero (fine).
- F-06: the weekend flag for a Riyadh branch on the multi-POS mock.
- F-08: build `Branch` and `Capabilities` without timezone and currency, and show the silent UTC and USD.
- F-09: an overnight branch (16:00–02:00) through the quality gate; a duplicated expense row through the gate.
- F-10: the current-month margin with half a month of sales and a full month of expenses.
- F-11 / F-12: settings with `environment=prod` and the default service token (expected to pass, which would be the bug).
- F-13: a mocked .NET 500 with a body, then check what the tool error passed to the LLM contains.
- F-15: config values and a timing sketch (120 s × 2 attempts × up to 6 rounds against 60 s).
- F-16: catalog schema compared with the engine output.
- F-14, F-17, F-18, F-19, F-20, F-23, F-28, F-31, F-33: static evidence (file and line) only.
- F-00 and F-07: confirmed from docs and code. These are scope findings, not bugs.

**A6. End to end on the mock.** In `env-full`: start `mock_dotnet` on :8001 and the API on :8000, run `scripts.run_metrics`, then trigger one `POST /internal/runs` for the demo tenant. Record engine statuses, wall time per stage (from logs), and whether a forecast is served. Then repeat **in `env-image`**. This is the direct test of F-01 without Docker: the same packages the image installs.

**A7. Image (D3).** No Docker in this shell. Either you run the two commands below on your Mac and paste the output, or A6's `env-image` run stands as the evidence and the real image build moves to Phase 0 CI.
```
cd ai && docker build -t brancheye-ai:baseline .
docker run --rm brancheye-ai:baseline python -c "import statsmodels" ; echo "exit=$?"
```

**A8. Write BASELINE.md**: environment table; lint and test results per environment; failures by root cause; one row per finding (verdict, evidence, test or script, notes); new findings; recommended changes to the Phase 0 scope.

## 4. Review at the end of Phase A

- An independent reviewer (a separate agent that has not seen my work) checks every "confirmed" and "rejected" verdict in BASELINE.md against the code and the logs.
- The phase report (`PHASE_A_REPORT.md`) covers what was run, tools and skills used, and an unchanged scorecard (Phase A changes no code, so no score moves).
- PR from `ai/phase-a-baseline` into `feat/ai-notebooks` carrying CLAUDE.md and the review docs. **I don't merge it.** This would also be the repo's first PR, so ai.yml runs for the first time; its result goes into the report as more F-02 evidence.

## 5. Files this phase writes in the repo

`CLAUDE.md`, and either `ai/docs/plans/PHASE_A.md`, `ai/docs/review/BASELINE.md`, `ai/docs/review/PHASE_A_REPORT.md` and `ai/docs/review/SKILLS.md`, or the same paths under root `docs/` if you un-ignore it (D1). Nothing in `app/`, `data/`, `engines/`, `agent/`, `clients/`, `contracts/`, `tests/` or CI. No test is deleted, skipped or edited.

## 6. Skills and tools shortlist (step zero)

Searched: skills on your account (none matched), the Anthropic plugin directory, and your enabled plugins. I have **not installed anything**. Before using any of these I'll read its SKILL.md and scripts.

| Candidate | What it does | Publisher | Updated | Helps | My view |
|---|---|---|---|---|---|
| GitHub MCP | PRs, Actions runs, branches, code search | GitHub (official), **already enabled** | n/a | A4 and every PR | Use |
| Engineering plugin | code-review, architecture (ADRs), testing-strategy, deploy-checklist, tech-debt skills | Anthropic (knowledge-work-plugins) | 14 Dec 2026 | Reviews every phase, ADRs, release checklist | Recommend |
| code-review | Multi-agent PR review with confidence scores (the `/code-review` the prompt names) | Anthropic (claude-plugins-official) | 28 Oct 2026 | Every PR | Recommend; it is a Claude Code command, see D5 |
| finecomb | Read-only checklist for exhaustive code and security audits | community (lian-yue) | 10 Oct 2026 | Security review, Phases 0 and 2 | Optional; read before use |
| Agentic AI Engineering Framework | Checks that agent limits and permissions are enforced in code | community (raoulbia-ai) | 12 Dec 2026 | Tool Gateway and turn deadline, Phase 2 | Optional |
| claude-code-review-council | 6 reviewer agents plus a PreToolUse hook | community (Vandal337) | 29 Sep 2026 | Reviews | **Skip**: privileged reach with a hook; overlaps the Anthropic plugins |
| Senior Engineering Partner, Code Review (16urls), code-review-harness | General review skills | community | Sep–Oct 2026 | Reviews | Skip: overlap |

Engineering tools for Phase A: `uv`, `ruff`, `pytest` (with junitxml and durations). The scanners (pip-audit, bandit, gitleaks, hadolint, trivy) start in Phase 0; I'll run `pip-audit` once in A2 for information only.

## 7. Decisions needed from you

- **D1. Where review docs live.** Root `docs/` is git-ignored. Recommendation: `ai/docs/plans/` and `ai/docs/review/` (already tracked, inside the AI scope). The alternative is to un-ignore `docs/plans` and `docs/review`.
- **D2. Baseline commit.** Recommendation: HEAD `5695136`, not `bdc640d`, since your newest work should be covered.
- **D3. Image build.** You run the 2 Docker commands on your Mac, or I rely on the `env-image` simulation.
- **D4. Git delete permission** on the `brancheye` folder, so git can clean up its lock files. Without it I can still do everything except branch and commit; you would commit by hand.
- **D5. Where this runs.** The prompt was written for Claude Code. Here, `/code-review`, `/security-review`, `/simplify` and hooks aren't available. I'd use independent reviewer agents and the approved review skills instead, and move the hooks into a committed `pre-commit` config in Phase 0 (`.claude/` is git-ignored anyway). If you'd rather run the phases in Claude Code on your Mac, this plan works there unchanged.
- **D6. Skills.** Approve, edit or reject the shortlist in section 6.

## 8. Effort and risks

- About 1 working day of agent time. The main unknown is how many tests fail once the full suite runs in clean environments.
- Risk: the `ml` extras (LightGBM on aarch64) fail to install in the VM. Fallback: use conda-forge wheels, or record it as an environment issue and test on x86 CI in Phase 0.
- Risk: local test results differ from CI because the Rossmann data is present. Handled by running both ways (A3).
