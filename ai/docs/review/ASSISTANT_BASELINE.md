# Assistant baseline (Phase 0, 23 Dec 2026)

The assistant as it stands at `b14d8d3` (`ai/main`), measured in the worktree `../brancheye-ai-assistant` before any
assistant code changes. Plan: `docs/plans/ASSISTANT_AGENTS.md`. Evidence: `docs/review/evidence/assistant-phase-0/`.
This is a **pre-change baseline on mock and synthetic data**: it supports no readiness claim of any kind.

## Environment

| | |
|---|---|
| Machine | Mac17,8 (Apple M5 Pro), 24 GB, macOS (Darwin 27.2.0) |
| Python / uv | 3.12.15 / 0.13.5, `uv sync --locked --extra dev --extra ml` |
| Lint / types | ruff 0.17.7, mypy (repo config) |
| Local LLM runtime | Ollama 0.40.19; Qwen3.8-27B **not installed** (download failed twice, then stopped on request; §4) |

## 1. Gates (run on the Phase 0 tree: docs added, no runtime code changed)

| Command | Result |
|---|---|
| `BE_STRICT_SKIPS=1 pytest` | **772 tests: 648 passed, 124 skipped, 0 failed**, 309 s (`pytest-summary.txt`) |
| skipped, by reason | 102 coffee_chain demo data (git-ignored), 18 Rossmann (Kaggle), 2 external benchmarks, 2 saved Stage-2 results: data a fresh worktree does not have; the strict-skip guard accepts all four |
| `ruff check .` | clean |
| `ruff format --check .` | 207 files formatted (this ruff also formats Markdown) |
| `mypy` | no issues in 107 source files |

## 2. Assistant tests and coverage

70 tests across `test_agent.py`, `test_tool_gateway_security.py`, `test_agent_eval.py`, `test_local_llm.py`,
`test_anthropic_llm.py` (2.2 s). Coverage from those tests: `agent/loop.py` 96%, `agent/tool_gateway.py` 94%,
`agent/tools/catalog.py` 100%, `clients/local_llm.py` 89%, `clients/anthropic_llm.py` 97%, `clients/llm_client.py`
95%, `clients/dotnet_client.py` 29%, `eval/agent_eval.py` 55%.

Not covered by any test today: a turn deadline, .NET transport errors, .NET error bodies reaching the LLM, the scope of
tool **results**, result size, page context vs scope, draft idempotency, the runtime's real context length.

## 3. Reproductions of the P0 gaps (and G10)

| Gap | How | Result | Evidence |
|---|---|---|---|
| G1 no deadline | code: `MAX_TOOL_ROUNDS` 6, `llm_max_retries` 1, `llm_timeout_s` 120, .NET timeout 60 | 6 × 2 × 120 s = 1,440 s of LLM wait possible, plus .NET calls, vs a 60 s gateway | `loop.py:21,88`, `local_llm.py:141` |
| G2 result scope | `probe_scope.py` | branch-3 user receives points of branches 3, 5, 8 from both stored runs, with or without `branch_id=3`; `horizon_days=7` ignored (84 points) | `scope.txt` |
| G3 result size | `probe_forecast_size.py` | one real `ForecastResult`, 2 branches × 14 days: 69,482 bytes (~17k tokens est.), 62,084 of them branch diagnostics | `forecast-size.txt` |
| G4 .NET failures | `probe_gateway.py` | unreachable .NET: `ConnectError` escapes the gateway; a .NET 500 body (fake DSN + "IGNORE ALL RULES") is handed to the LLM verbatim | `gateway.txt` |
| G5 forecast tool | `probe_gateway.py` | `horizon_days=28` accepted; engine `HORIZON_DAYS` = 14 | `gateway.txt` |
| G6 weak eval | code | integers 0–10 always allowed (`agent_eval.py:312`), rounding/K rules (`:273-279`), 12 cases, fakes unlike real contracts | — |
| G7 no evidence | code | nothing writes `evidence_refs`; numbers checked only in the eval | `contracts/tools.py` |
| G8 context | `probe_v1_context.py` (captured 23 Dec, Llama-3.2-1B) + prompt size | `/v1` ignores `options.num_ctx`: 10,823-token prompt cut to 2,050 (front dropped); `/api/chat` keeps 10,823. Fixed prompt per round 10,212 characters (en) | `v1-context.txt`, `fixed-prompt-size.txt` |
| G10 page scope | `probe_gateway.py` | out-of-scope page `branch_id` 8 appears in the system prompt | `gateway.txt` |

Re-run the probes from `ai/` with the venv: `python docs/review/evidence/assistant-phase-0/probe_<name>.py`.
Phase 1 turns each into a failing test before its fix (CLAUDE.md rule 3).

## 4. Local Qwen eval: pending

`python -m eval.agent_eval` has not run on Qwen3.8-27B: two downloads of the 13 GB model failed (network drop at 73%
on 22 Dec 23:59; lid-closed sleep on battery on 23 Dec 02:12; Ollama keeps no per-part progress, so each retry
restarted from zero), and a resumable retry was stopped at Mohamed's request on 23 Dec, with every partial file
deleted. Mohamed pulls the model tonight; the steps, including the context pin that G8 requires, are in the plan §2.1.
Results go to `eval/results/` and this section, with model id, digest, context and truncation count.

## 5. Limits of this baseline

- Data-dependent tests did not run here (124 skipped); CI and the main worktree have more data.
- Token figures are estimates (bytes or characters / ~4) until the eval runs on the real tokenizer.
- The G8 run used a small local model on the same Ollama endpoint; the Qwen run tonight confirms it on the target model.
