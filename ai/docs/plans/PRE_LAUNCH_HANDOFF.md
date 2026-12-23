# Handoff: state of the pre-launch hardening workflow (23 Dec 2026)

For a fresh session continuing this work. Nothing is merged, released or switched on; stop at each approval gate.

## Branches and worktrees
- `fix/pre-launch-hardening` at `../brancheye-ai-hardening` (engine 0.15.0), from `ai/main` `b14d8d3`. On 23 Dec
  Mohamed approved opening it as a pull request into `ai/main` for review; merging needs his (or a teammate's) review
  and approval. Never push to `ai/main`, `main` or `develop`.
- `feat/chronos3-shadow` at `../brancheye-ai-chronos3` (from this branch): the Chronos-3 shadow plan with promotion
  and rollback criteria (`docs/plans/CHRONOS3_SHADOW_PLAN.md`). Mohamed's condition: criteria approved before any
  implementation. Not pushed; nothing implemented.
- `feat/forecast-accuracy-experiments` at `../brancheye-ai-experiments`: research only, not pushed, not for merge.
- Python: the main checkout's `ai/.venv/bin/python` (run from a worktree's `ai/`). Demo data is linked in the
  hardening worktree at `ai/datasets/coffee_chain` (git-ignored). External data: `BE_EXTERNAL_DIR=<main
  checkout>/ai/data/external`, `HF_HUB_OFFLINE=1`. On macOS, set `DYLD_LIBRARY_PATH` to torch's `lib` folder before
  running the engine serially with the foundation and pooled models (`docs/FORECAST_ENGINE.md`, install and
  deployment).

## Done (evidence in CHANGELOG, docs/review, docs/plans)
Tasks 1, 2, 2b, 3, 9, Phase 8, 16, 10/11, handoffs, experiments 1–3 (Sandwich dev), Task 17 (synthetic), independent
review (7 findings fixed), decisions 1–3 applied, the new holdout run once (`0.15.0-aad028fd-89e1c05e`; deviation: no
Ramadan scored; the dataset is now `CONTAMINATED_REUSE`), parity with 0.14.0, final report. On 23 Dec, at Mohamed's
request: the observed Saudi 1447 month starts with their SPA sources (no forecast input moved; engine key now
`0.15.0-a99a0923-89e1c05e`), hourly forecasting stated as unsupported (F11), the macOS crash investigated (three
OpenMP runtimes; workaround documented; Linux unaffected). In-session `/code-review high` (10 findings) and security
review (no high or medium finding) on 23 Dec: every finding fixed with a test that failed first
(`tests/test_hardening_code_review.py`); parity with 0.14.0 still identical.

## Waiting for Mohamed
1. Review and merge decision on the hardening pull request (CI runs on its head).
2. Approval of the Chronos-3 plan: the criteria, proposing C-021 (shadow storage) to .NET, the nightly window, and
   the 25-month history request.
After the hardening pull request is merged, the assistant session (not the forecast session) rebases
`feat/assistant-agents` onto the new `ai/main` and reruns its regression and contract tests.
