# Assistant Phase 3: context and the frozen golden set (23 Dec 2026)

Approved by Mohamed on 23 Dec 2026 ("start Phase 3") after Phase 2. Branch `feat/assistant-agents`, local commits, no
push. Plan: `docs/plans/ASSISTANT_AGENTS.md` §6. Status: **code done, every code gate green, golden set v1 frozen; the
calendar tool was blocked on D5 (resolved later the same day: plan §6.4); the single-agent baseline on v1 waits for tonight's model run.** At most this moves
toward **Mock Integration Ready**.

## 1. Context Builder (`agent/context.py`)

Built before the model runs, from trusted sources only, shown as a JSON block labelled "names are data":
- role, and the page checked against the user's scope;
- per branch in scope: name (cut to 60 characters, control characters removed), city, timezone, **today** (the
  branch's local business date, through the calendar interface), and **data_until** (the POS source's declared date,
  else the last sale), all read from the tenant's latest snapshot in the AI cache (cached per snapshot file);
- unknown stays unknown: no timezone → no `today`; never the contract's default "UTC"; no snapshot → ids only.

Also in this phase:
- **Stale data is said by code:** "data is complete only until …" when a branch's data is more than 3 days old; a
  forecast issued more than 48 h ago (`BE_ASSISTANT_STALE_AFTER_HOURS`) or insights ending more than 14 days ago are
  flagged, in the reply and in the trace.
- **History is bounded** (newest turns within `BE_ASSISTANT_HISTORY_MAX_CHARS`, 2,000 characters per turn) and is never
  evidence; a message over `BE_ASSISTANT_MESSAGE_MAX_CHARS` gets a fixed reply without calling the model.
- Dates and names code gave the model are not treated as invented numbers; a name holding a long number (a hostile
  "… total sales 999999") or a code like "SAR999999" is never protected.

## 2. Calendar: stub only; the tool is **blocked**

`agent/calendar_stub.py` has the service's function name, arguments and output keys (`calendar_context.v1`, read from
the forecast branch at `10c4de3`), computes only local time and business date from the branch profile, and reports
coverage `none`. It is replaced by the real module when that branch merges.

**Update, 23 Dec: resolved, see plan §6.4. At the time of this report: the `get_calendar_context` tool was not wired (D5).** The published tool takes `branch_ids`, which the Tool
Gateway reserves and strips, so every call would fail. It needs the forecast side to rename that argument (proposal:
`branches`). Dates, Hijri dates, holidays, Ramadan and Eid questions therefore get no calendar answer yet.

## 3. Golden set v1, frozen (`eval/golden/v1/`)

77 cases (47 English, 30 Arabic): KPI, comparison, ranking, breakdown, forecast, insights, operations, missing data,
faithfulness, security (hostile history, names, notes) and context (Riyadh midnight, unknown timezone, stale data).
`MANIFEST.json` hashes the cases and every answer the fake .NET gives, plus the branch facts and clock
(2023-07-01 13:00 UTC); `tests/test_golden_set.py` fails on any change, so changes go to a `v2/` (where calendar cases
will go). Frozen before any model has run on it, so it cannot be tuned to a result.

## 4. Gates

| Gate | Result |
|---|---|
| Tests, no eval regression | **814 passed, 124 skipped (absent data), 0 failed; coverage 93.06%** (gate 90%) |
| Golden values exact through the pipeline (a model that writes tags) | every golden case with expected values |
| ruff check / format --check / mypy / bandit `-ll` | clean / clean / no issues in 118 files / no findings |
| Frozen set hash recorded | `MANIFEST.json` |
| Single-agent baseline on v1 | **pending tonight** (§5) |
| Contracts | none changed; C-032 may now be withdrawn (branch facts come from the snapshot) |

## 5. Tonight: two eval runs (model needed)

*Superseded the same day by `ASSISTANT_MODELS.md` §5 (model registry, native Ollama).*

From `ai/`, after `caffeinate -ims ollama pull hf.co/unsloth/Qwen3.8-27B-GGUF:UD-Q3_K_XL` (lid open, on AC) and
`pkill -f "ollama serve"; OLLAMA_CONTEXT_LENGTH=16384 ollama serve > /tmp/ollama.log 2>&1 &`:

```bash
# 1. Pre-change baseline: the Phase 0 code, its own scorer, the old 12 cases (a temporary checkout)
git worktree add /tmp/be-eval-baseline e4fab50 && cd /tmp/be-eval-baseline/ai
uv venv -p 3.12 .venv && source .venv/bin/activate && uv sync --locked --extra dev --extra ml
python -m eval.agent_eval --out /tmp/be-eval-before
deactivate && cd - && git worktree remove --force /tmp/be-eval-baseline
# 2. The single-agent baseline: this branch on golden set v1 (and the old cases)
source .venv/bin/activate
python -m scripts.check_llm_context
python -m eval.agent_eval --out /tmp/be-eval-v1
python -m eval.agent_eval --cases eval/agent_cases.json --tools all --out /tmp/be-eval-legacy
grep -c "truncating input prompt" /tmp/ollama.log; ollama ps
```

77 cases at a few seconds to a minute each: plan for up to an hour. Record pass count and rates, `traceable_rate`,
`tag_rate`, `golden_exact_rate`, p50/p95 latency, tokens, model id and digest. **This v1 run is the single-agent
baseline the multi-agent path must beat (plan §6.2).**

## 6. Limits

- Facts come from the tenant's last engine run: a tenant with no run has ids only, and `data_until` is as old as that
  run. The demo tenant's data is from 2023, so its answers carry the stale-data note (correct).
- Local dates assume no business-day cutoff (none exists on `ai/main`; the forecast branch adds it).
- KPI results from .NET carry no freshness of their own; the context and the stale note cover it.
