# Phase A report: baseline

16 Dec 2026 · branch `ai/phase-a-baseline` from `feat/ai-notebooks` at `5695136` · plan: `ai/docs/plans/PHASE_A.md`

## 1. What changed

No application code changed. Phase A measured the real starting point. It built four clean environments (image, CI, full on 3.12, full on 3.11) and ran lint, the full suite, a dependency audit and the contracts drift check in each. It ran the service end to end against the mock backend for both demo tenants, re-checked all 28 audit findings with tests, scripts or file evidence, and read the GitHub state. Files added: `CLAUDE.md`, `ai/docs/plans/PHASE_A.md`, `ai/docs/review/BASELINE.md`, `SKILLS.md`, this report and `evidence/phase-a/`.

## 2. Findings

Phase A closes no finding; it settles which findings are real. Details in `BASELINE.md` §5 and §6.
- Confirmed: 25. Changed: F-01, more severe, and confirmed on the real Docker image: in the image the forecast **fails** for every tenant with ≥56 days of history, rather than falling back to baselines. Downgraded: F-03 (`httpx2` is a legitimate `anthropic` dependency). Partly fixed: F-20 (README fixed by `5695136`; one notebook output still shows 89.71).
- New: N-01 MEDIUM (a broken deployment reports healthy), N-08 MEDIUM (no `.dockerignore`: a local build copies `.venv` and the Kaggle data into the image), N-02 LOW (format not enforced), N-03 LOW (enum values sampled), N-04 to N-07 INFO.

## 3. Tests and coverage

| | Before Phase A (audit) | Measured now |
|---|---|---|
| Test items | "about 235 functions" | 346 items, 264 functions, 23 files |
| CI as configured (`.[dev]`) | never run | **297 passed, 22 failed, 7 errors**, 20 skipped |
| With `ml` (CI after the Phase 0 fix) | unknown | **326 passed**, 20 skipped |
| With `ml` + Rossmann data (local) | unknown | **344 passed, 2 skipped** (3.12 and 3.11) |
| Coverage | none | not measured (pytest-cov arrives in Phase 0) |

**First CI runs (16 Dec, the first runs of `ai.yml` ever).** PR #1 (format): Lint passed, Tests failed, as predicted (F-02). PR #2 (this phase): **failed at Lint** with 13 errors in `evidence/phase-a/container_check.py`. That was my mistake: the script sits inside `ai/`, so ruff checks it, and I hadn't run ruff on it. The script was rewritten so `ruff check` and `ruff format --check` pass; it still prints CONFIRMED in env-image and NOT reproduced in env-full. After this fix, PR #2 should fail at Tests like PR #1.

## 4. Scans

`pip-audit`: 0 known vulnerabilities (60 packages). No other scanner ran; bandit, gitleaks, hadolint and trivy arrive in Phase 0. HIGH/CRITICAL open from scans: 0 (one scanner).

## 5. Metrics measured (all demo data, not production accuracy)

- Metrics engine vs `consistency_check.csv`: max abs diff net_sales 0.00, cogs 0.004, operating_profit 0.45.
- Forecast, demo-coffee-chain: served auto_arima, theta, auto_arima on branches 3, 5, 8 (matches the audit); intervals rejected on all three (holdout coverage 98%, 93%, 95%).
- Partial month (F-10): with June cut at 15 June and June expenses booked, operating margin reads −22.1% instead of +30.6% (branch 3).
- Wall time per run (VM, aarch64): demo-coffee-chain 11.6 s with ml, 1.7 s without (forecast failed); demo-multi-pos 0.2 s. Full suite 76-80 s.

## 6. Tools and skills

See `SKILLS.md`. Used: uv, ruff, pytest, pip-audit, the built-in browser for GitHub, and one independent reviewer agent. No shortlisted skill was installed or used yet.

**Independent review.** A separate agent re-ran the key tests (same counts: 297/22/7/20 in env-ci, 326/20 in env-full) and re-checked every row. It agreed with the verdicts on 27 of 28 findings. On F-20 it showed my verdict was overstated: I had "fixed"; it is now "partly fixed". The rest were errors of evidence or wording under verdicts that stand, all now applied: N-01 line citation; F-05 missed user-facing outputs (`gross_margin_pct`, the published metrics-engine `cost_of_sales_pct`); F-04 wording (line 50 only bites without a recipe); F-20 only partly fixed (notebook output still shows 89.71); F-17 wording; two evidence entries that contradicted the doc (F-15 said 1,680 s, F-13 recorded a failed setup), now annotated; the header file list; and two planned checks that were missing (classification of all 15 `fillna` calls; the measured partial-month effect), now done.

## 7. Scorecard

Phase A changes no code, so **the audit's scores stand**. The arrows show which way the new evidence points.

| Area | Audit | Evidence from Phase A |
|---|---|---|
| Architecture | 7.5 | = |
| Code quality | 7.5 | = (lint clean; format not enforced) |
| Data engineering | 6 | ↓ slightly: 7 tables (not 5) lack duplicate checks; overnight check flags every line; open months show margins as low as −22% |
| Business logic | 6 | = (metrics reconcile to 0.45; F-04/F-05 reproduced) |
| Forecasting | 6.5 | = (method reproduces exactly; F-19 confirmed) |
| Anomaly detection | 2 | = |
| Insights | 2.5 | = |
| AI assistant | 7 | = (F-13, F-15, F-16 reproduced) |
| Testing | 5.5 | ↑: the suite is green on 3.11 and 3.12 once `ml` is installed |
| Security | 6.5 | = (0 known vulnerable deps; F-11 to F-13 reproduced) |
| Performance | 4 | = |
| Production readiness | 3 | ↓: the image cannot forecast at all, and health checks report "ok" (N-01) |

## 8. Risks, open questions, decisions

1. **Branch protection needs an admin.** The signed-in account (M12803) gets 404 on repo settings. Who administers `BranchEye-DT`? Phase 0's "required checks" depends on it.
2. **GitHub plugin access.** Granting the GitHub app access to the org would let PRs and CI results be read without the browser (N-06).
3. **N-02, decided 16 Dec:** one format-only PR for `ai/` (Python, `ruff format`), separate from and before Phase 0. `frontend/` is out of scope (other team).
4. **F-05 on hold (16 Dec)** until Mohamed confirms the metric definition with the .NET developer. No Phase 0 or Phase 1 work touches it before then.
5. Carry-over decisions from the prompt (§10) needed before Phase 1: launch scope, VAT basis, Hijri source, payday rule.
6. **F-01 on the real image: confirmed** (16 Dec, Mohamed's Mac): ML packages missing, health "ok", run HTTP 200 with forecast failed, 0 forecasts published (BASELINE.md §4a). Phase 0 inputs are recorded in BASELINE.md §8.
7. Next step: the Phase 0 plan (`ai/docs/plans/PHASE_0.md`), written after this PR is reviewed.
