# Phase 4: router, orchestrator and specialists (23 Dec 2026)

Status: **code done, switched off, not benchmarked.** At most Mock Integration Ready. Whether it is better than the
single agent is unknown until Qwen runs the benchmark; it stays off until the rule in the plan (§6.2) is met.

## What was built

| Part | Where | What it does |
|---|---|---|
| Switch | `BE_ASSISTANT_MULTI_AGENT` (false) | off: every turn takes the single agent, same tools and limits as before |
| Router | `agent/router.py` | code only. R: refused, no model. S: code makes the one call, one model call. M: single agent. L: several domains. Any doubt goes to M with every tool |
| Orchestrator | `agent/orchestrator.py` | 2-3 specialists (3 rounds of tools, 4 calls each, a share of the 45 s), findings checked by code, one merging call, checked again |
| Models per role | `BE_LLM_PROFILE_ANALYTICS` / `_FORECAST` / `_OPERATIONS` / `_MASTER` | default: the main model |
| Golden set v2 | `eval/golden/v2/` | v1 plus 16 multi-domain cases |
| Benchmark | `python -m eval.benchmark` | both arms on one model, and the rule's verdict |

## Safety, each with tests

- A specialist can call only its own domain's tools; the draft tool is offered to a routed turn only when the message
  asks for a draft. Each specialist is checked against its own evidence, so it can't cite another's number.
- One specialist failing or crashing leaves its part "Unknown"; the others answer. If the merge fails or drops a part,
  code writes the checked findings.
- A draft is sent once. Code, not the model, says whether one was created, was not, or may have been.

## Differences from the plan

- Specialists write one finding per line instead of JSON: small local models break JSON. Code builds the structure.
- "Tokens per call" is the model profile's `max_tokens`; there is no separate per-turn token cap.
- An ambiguous branch goes to the single agent; the router does not ask a clarifying question itself.
- Order advice ("what should I order?") is answered "not available yet": there is no inventory engine.

## Limits

- Routing reads word lists. It is right on every golden case, but the v2 cases and the lists have the same author, so
  that says little about real users. Wrong guesses cost quality, not safety: scope and permissions stay in the gateway.
- With one model server slot (Ollama here) specialists effectively queue: set `BE_ASSISTANT_SPECIALIST_WORKERS=1`.
- The single agent (the default path) can still answer "unavailable" after creating a draft: Phase 5 (G12).
- A 5-case smoke run on Llama 3.2 1B proved the wiring on Ollama, nothing about quality (0 of 3 multi-domain cases
  passed in either arm).

## To run once Qwen is pulled

    cd ../brancheye-ai-assistant/ai && python -m eval.benchmark --profile qwen-local

It runs 93 cases twice, single agent first, so it also gives the pending single-agent baseline.
