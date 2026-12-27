# Resume note: engines production blockers (26 Dec 2026)

- Branch `fix/engines-blockers` from `feat/engines-launch` 2e68019, worktree `brancheye-ai-engines` (next to the main checkout). Local commits only, nothing pushed or merged.
- Done, one commit each: P0-1 (1bee4cb), P0-2 (ba5a140), P0-3 (a6d69c3), P1-1 (1f573de), P1-2 (589134c); follow-ups: formatting, mypy
  fixes, skip-not-crash for root cause / action plans, a test-fixture copy (0736ef1 is the head when this was written).
- Report: `docs/review/ENGINES_PRODUCTION_AUDIT.md`, section "Fixes applied" (the audit file is still UNTRACKED; commit it with the report).
- Contract entries: `docs/dotnet/CONTRACTS_CHANGELOG.md` C-052 to C-059. .NET handoffs: audit file section 6.
- Not touched on purpose: `engines/forecast`, `agent/`, the other branches and worktrees. A Qwen download runs in `brancheye-ai-assistant`.
- Open for the owner: review the branch; the forecast owner moves `metrics` to `optional_deps` in `engines/forecast/engine.py`; P1-7, P1-8,
  P1-10, P1-11 and the P2 items of the audit are not done.
- Re-run the checks from `ai/` with `PYTHONPATH=.`: `pytest -o addopts="" --cov=app --cov=contracts --cov=clients --cov=data --cov=engines
  --cov=connect --cov=agent --cov-fail-under=90` (needs `datasets/coffee_chain`, git-ignored), `ruff check .`, `ruff format --check .`,
  `mypy`, `python -m scripts.export_contracts` (no diff).


## Final state (26 Dec 2026, after the integration)
`fix/engines-blockers`: code `4f5a077` (all P0, P1 and P2 items of the audit; deferred items are in the audit), tip `7163d26`. Pushed to
the remote `brancheye`. Integrated in `release/pre-launch-integration`; see `docs/review/PRE_LAUNCH_FINAL_REPORT.md` (merge order, numbers,
deferred and blocked items). Nothing is merged.
