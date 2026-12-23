# Assistant Phase 1: P0 fixes and traces (23 Dec 2026)

Approved by Mohamed on 23 Dec 2026 ("continue Phase 1") after Phase 0. Branch `feat/assistant-agents`, local commits,
no push. Plan: `docs/plans/ASSISTANT_AGENTS.md` §6. Status: **code done, every code gate green; the local-model eval
gates wait for tonight's run (§5).** Nothing here supports a readiness claim: at most the work moves toward
**Mock Integration Ready**.

## 1. What changed, by gap

| Gap | Fix | Where | Tests |
|---|---|---|---|
| G1 no deadline | One 45 s budget per turn (`BE_ASSISTANT_DEADLINE_S`); each LLM and .NET call gets only what is left minus a 2 s reserve; no call starts with < 1 s usable; LLM retries only while time is left; the Anthropic adapter makes one attempt within the limit. Out of time → fixed "couldn't finish in time" reply | `agent/budget.py`, `agent/loop.py`, `clients/local_llm.py`, `clients/anthropic_llm.py`, `clients/dotnet_client.py` | `test_turn_budget.py` |
| G2 result scope | Every result is scanned in code: another tenant's `tenant_id` → refused; a row with an out-of-scope `branch_id` → generic results refused (`scope_violation`), forecasts and insights trimmed to the user's branches (rows removed are counted and logged for C-034); insights also keep only the latest run | `agent/tools/shaping.py`, `agent/tool_gateway.py` | `test_result_scope.py` (reproduces the Phase 0 mock leak) |
| G3 size | The forecast result keeps only what an answer needs (latest run of the target, the asked branch and horizon, points with intervals only where validated, a per-branch summary with the served model's holdout error); any result over 12,000 bytes is refused (`result_too_large`), never cut. A real 69 KB `ForecastResult` shapes to < 12 KB | `agent/tools/shaping.py` | `test_forecast_tool_contract.py` |
| G4 .NET failures | Transport errors, timeouts, error statuses and non-JSON bodies become fixed codes and sentences; the LLM never sees upstream text; reads retry once on a transient failure; a draft is sent at most once per turn for the same arguments, and a failed send says it may have been created; any unexpected exception in a tool call, a turn or the chat endpoint gives the fixed reply, never a 500 | `agent/errors.py`, `clients/dotnet_client.py`, `agent/tool_gateway.py`, `agent/loop.py`, `app/main.py` | `test_safe_errors.py` |
| G5 forecast tool | `horizon_days` ≤ 14 (a test compares it with the engine's `HORIZON_DAYS`), target from the contract's `TARGETS`, default `net_sales`; the description, the result notes and both prompts require the validation label, say there is no weekly total, and that AOV has no interval | `agent/tools/catalog.py`, `agent/tools/shaping.py`, prompts | `test_forecast_tool_contract.py` |
| G6 eval | No free 0–10: a number must have been shown to the model this turn (the shaped tool messages, not the raw .NET payload), be in the question, or count rows it was shown; list markers ignored; rounding within half the last written digit; "K"/"ألف" only with the suffix; another branch's number in the answer, a forbidden tool or forbidden text fails security; upper bounds on arguments; records keep the trace; context pre-check; golden set v1 started (21 cases) | `eval/agent_eval.py`, `eval/golden/v1/` | `test_agent_eval.py` |
| G8 context | The no-op `options.num_ctx` is gone; `LocalLLM.check_context()` sends ~1.3 × the minimum and reads back what the runtime processed; `python -m scripts.check_llm_context` and the eval refuse a runtime that cuts prompts. Not in `/internal/health`: one long prefill per check would make health slow | `clients/local_llm.py`, `scripts/check_llm_context.py`, `docs/LOCAL_MODELS.md` | `test_runtime_context.py` |
| G9 no backend | Tools with no published data (`get_root_causes`, `get_inventory_status`, `get_staffing_plan`, `get_waste_summary`, `investigate`, and `get_alerts` / `get_product_matrix`, whose engines publish signals only) are not offered and are refused if called (`BE_ASSISTANT_TOOLS`: "" default, "all", or a list) | `agent/tools/availability.py` | `test_tool_availability.py` |
| G10 page | The page context keeps a field only in its format, and a branch only if it is in the user's scope | `agent/loop.py` | `test_assistant_guards.py` |
| G11 external LLM | A provider outside our infrastructure is blocked unless `BE_LLM_ALLOW_EXTERNAL=true` (the turn answers "unavailable"); the eval needs `--allow-external` | `app/main.py`, `clients/llm_client.py`, `eval/agent_eval.py` | `test_assistant_guards.py` |
| G13 caps | At most 4 tool calls per round and 8 per turn (`BE_ASSISTANT_MAX_CALLS_PER_*`); extra calls get a `too_many_tool_calls` answer; the same tool with the same arguments in one turn reaches .NET once | `agent/loop.py` | `test_assistant_guards.py` |
| R5 traces | One JSON line per turn on `brancheye.assistant.trace`: request id, conversation hash, tenant, route/tier, model, per LLM call ms and tokens, per tool call status/code, ms, bytes, rows removed, attempts; error codes, outcome, total ms. No token, message text, raw conversation id or payload | `agent/trace.py`, `agent/loop.py` | `test_assistant_trace.py` |

Evidence: `docs/review/evidence/assistant-phase-1/after.txt` runs the Phase 0 scenarios on this code; `tests.txt` holds
the red run (before) and the green run (after).

## 2. Behaviour changes a reviewer should know

- The tool message the LLM reads is now `{"ok", "status", "data", "notes"}` or `{"ok": false, "status": "error",
  "error": {"code", "message"}}`. `ToolResult` (the documented .NET contract) is unchanged; codes, statuses and timings
  live in an internal `ToolOutcome`.
- A repeated call in one turn reaches .NET once (`test_hardening.py::test_agent_stops_at_tool_call_limit` updated).
- **Correction to Phase 0:** the plan said `get_alerts` and `get_product_matrix` had real data. They don't: the
  anomaly and product_performance engines publish signals only, so `/ai/results/alerts` and `/ai/results/products`
  are never written (by the AI service, on the mock or on real .NET). Asked for alerts, the assistant could have
  answered "none" while unusual days existed. Both tools are hidden; their findings arrive through `insights`.
  **For the owner of the M3 engines and .NET:** screens that read those two result kinds would be empty too.
- A test now fails if an offered tool reads an AI result kind that a run does not publish
  (`test_tool_availability.py`).
- Prompts (ar/en): result statuses, "missing is never zero", forecast label and no weekly total; the instruction to
  prefer `investigate` is gone (hidden tool).
- Three existing tests changed for intended behaviour: the one above, `test_anthropic_llm.py`'s tool-error format, and
  fake .NET clients now accept `timeout`.

## Known limits

- A 14-day forecast over **about 6 or more branches** exceeds the 12,000-byte result cap and is refused with "ask for a
  shorter period or one branch" (measured: 3 branches 6.7 KB, 6 branches 13.1 KB). The model can retry with 7 days or
  one branch, at the cost of another round. Insights refuse the same way beyond roughly 30 rows. Raising the cap
  (`BE_ASSISTANT_MAX_RESULT_BYTES`) or a compact layout should be decided from tonight's measurements.
- Other result kinds from .NET are refused, not trimmed, if they hold another branch's rows (fail closed).

## 3. Gates

| Gate | Result |
|---|---|
| `BE_STRICT_SKIPS=1 pytest` with CI's coverage gate | **693 passed, 124 skipped (absent data), 0 failed; coverage 92.60%** (gate 90%; then a one-line import fix in `eval/agent_eval.py`, re-checked with its tests and mypy) |
| ruff check / ruff format --check / mypy | clean / 225 files formatted / no issues in 113 files |
| bandit 1.9.4 `-ll` (CI's paths) | exit 0, no findings |
| Eval: security 100%, no leak, zero prompt truncation, p95 recorded | **pending tonight's run** (§5) |
| Contracts | none changed (C-030..C-034 still proposed, pending .NET agreement) |

## 4. Not in Phase 1 (planned)

G7 evidence ledger and answer verification (Phase 2) · G12 draft idempotency and explicit intent (Phase 5) · G14
business date and branch context (Phase 3, with the calendar) · G15 capacity under concurrency (measured with the model)
· G17 retry of an unparseable tool call (the turn-level guard already turns it into the fixed reply) · per-kind shapers
for alerts, products, insights.

## 5. Tonight: two eval runs (model needed)

*Superseded the same day by `ASSISTANT_PHASE_2.md` §5 (this branch now includes Phase 2).*

From `ai/`, after `caffeinate -ims ollama pull hf.co/unsloth/Qwen3.8-27B-GGUF:UD-Q3_K_XL` (lid open, on AC) and
`pkill -f "ollama serve"; OLLAMA_CONTEXT_LENGTH=16384 ollama serve > /tmp/ollama.log 2>&1 &`:

```bash
# 1. Pre-change baseline: the Phase 0 code, old cases, its own scorer (a separate worktree at e4fab50)
git worktree add /tmp/be-eval-baseline e4fab50 && cd /tmp/be-eval-baseline/ai
uv venv -p 3.12 .venv && source .venv/bin/activate && uv sync --locked --extra dev --extra ml
python -m eval.agent_eval --out /tmp/be-eval-before
deactivate && cd - && git worktree remove --force /tmp/be-eval-baseline   # temporary checkout only
# 2. Phase 1: this worktree, golden set v1 (runs the context check first), then the old cases for comparison
source .venv/bin/activate
python -m scripts.check_llm_context
python -m eval.agent_eval --out /tmp/be-eval-phase1
python -m eval.agent_eval --cases eval/agent_cases.json --tools all --out /tmp/be-eval-phase1-legacy
grep -c "truncating input prompt" /tmp/ollama.log; ollama ps
```

The two runs use different scorers (Phase 1 is stricter), so they are reported side by side, not as one number.
