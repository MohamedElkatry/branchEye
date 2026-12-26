# Assistant work: resume note (26 Dec 2026)

Branch `feat/assistant-agents`, worktree `brancheye-ai-assistant`. Local commits only: no push, no merge, no PR.

## Done (commits after `8731456`)
`516028f` hide tools with no backend; `a6fe349` forecast cap (14 days, 70 rows); `02671da` hard turn deadline;
`da05ef5` relative claims; `51a55ff` live awareness (calendar stub); Pre-launch 6 re-review fixes; Pre-launch 7
prompt-injection pass; Pre-launch 8 policy (refusals, audit, basis line, golden v3 with 121 cases, red-team 31,
`eval/release_gate.py`, CI step, `docs/ASSISTANT_POLICY.md`). Trial merges with forecast `9ddaa44` passed (last: 1,599).
Report: `docs/review/ASSISTANT_PRE_LAUNCH_REPORT.md`.

## Next (nothing else is open without Mohamed's yes)
Re-run the trial merge if the forecast head moves (`ai/docs/plans/merge/README.md`). Only the decisions below remain.

## Open decisions (need Mohamed's own yes in the assistant session)
1. Resume the Qwen download (`make assistant-model`, then `OLLAMA_CONTEXT_LENGTH=16384 make assistant-benchmark` and
   `python -m eval.release_gate --profile qwen-local`). Without it no real-model quality or p50/p95 exists.
2. Report and Document Analysis tools/agents: now or after launch (designed only, `docs/plans/ASSISTANT_FILES.md`).
3. Derive `data_until` from `snapshot.json` instead of reading parquet in the turn (`agent/context.py:SnapshotFacts`).

## Gotchas
Gate copies (`rsync` without git) fail two `test_benchmarks.py` fingerprint tests; they pass in the worktree. Changing a
system prompt, `config/models.yaml`, `agent/policy.py` or golden v3 needs `python -m eval.release_gate --mock --stamp`.

## Update 26 Dec 2026 (evening)
- **Real-model evaluation is BLOCKED: Mohamed stopped the Qwen download on 26 Dec.** The pull had been resumed on his yes
  and reached about 80% (a network drop, `max retries exceeded: EOF`, then a retry loop). Stopped on his word; the partial
  blobs stay in `~/.ollama/models/blobs`. `make assistant-benchmark` and `python -m eval.release_gate --profile qwen-local`
  were NOT run: no quality or p50/p95 exists. Never resume without a new yes from him.
- Decision 3 is done: `data_until` and branch facts come from `snapshot.json` (commit `cb48c5c`), no Parquet in a turn.
  Snapshots saved before it give unknown branch facts until the next refresh.
- Decision 2 (Report and Document Analysis): after launch, not built.
