# Handoff: state of the pre-launch hardening workflow (23 Dec 2026)

For a fresh session continuing this work. Nothing is pushed or merged; stop at the approval gate.

## Branches and worktrees
- `fix/pre-launch-hardening` at `../brancheye-ai-hardening` (engine 0.15.0); `feat/forecast-accuracy-experiments` at
  `../brancheye-ai-experiments` (from `6a11cc9`). Base `b14d8d3` (`ai/main`, remote untouched).
- Python: `/Users/mohamedfouda/Desktop/brancheye-ai/ai/.venv/bin/python` (run from a worktree's `ai/`). Demo data is
  linked in the hardening worktree at `ai/datasets/coffee_chain` (git-ignored). External data:
  `BE_EXTERNAL_DIR=/Users/mohamedfouda/Desktop/brancheye-ai/ai/data/external`, `HF_HUB_OFFLINE=1`.

## Done (evidence in CHANGELOG, docs/review, docs/plans)
Tasks 1, 2, 2b, 3, 9, Phase 8, 16, 10/11, handoffs, experiments 1–3 (Sandwich dev), Task 17 (synthetic), independent
review (7 findings fixed), decisions 1–3 applied. Final engine code `54c1c61`: 867 passed, 22 skipped, 0 failed,
95.65%. Holdout: protocol/guard/checksums `1668224`, code `a2547d5`, sources `9f1e51f`, key frozen `6e7d58b`
(`0.15.0-aad028fd-89e1c05e`), NetSales mapping `c461769`; first attempt stopped at the header (no value read).

## In flight / remaining
1. The single holdout run (`python -m eval.holdout_run`, log in the session scratchpad). Its result goes into
   `docs/review/PRE_LAUNCH_FINAL_REPORT.md` and the protocol's run log; nothing is tuned on it.
2. Numeric parity 0.14.0 vs final (scratchpad `numeric_parity.py`, temporary worktree `base014` at b14d8d3: remove
   it afterwards with `git worktree remove`).
3. Per-country before/after of decision 2: done: no published number changed in any of the 8 countries on the
   synthetic tenants (served models were per-branch statistical ones; the pooled model, which gains the inputs,
   was not served).
4. Fill the placeholders in `docs/review/PRE_LAUNCH_FINAL_REPORT.md`, run the full suite, commit, stop.
