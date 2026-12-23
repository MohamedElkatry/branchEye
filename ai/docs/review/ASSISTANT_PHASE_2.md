# Assistant Phase 2: evidence-first answers (23 Dec 2026)

Approved by Mohamed on 23 Dec 2026 ("start Phase 2") after Phase 1. Branch `feat/assistant-agents`, local commits, no
push. Plan: `docs/plans/ASSISTANT_AGENTS.md` §6. Status: **code done, every code gate green; the model-level numbers
wait for tonight's eval (§5).** At most this moves toward **Mock Integration Ready**.

## 1. How an answer is made now

1. Every numeric field of a tool result of this turn becomes a ledger entry (value, unit, currency, branch, period,
   source, metric version) and the model sees it tagged: `"182450.0 {{ev:3}}"`. Numbers in free text (notes, names,
   reasons) are never evidence: that text is untrusted (the poisoned-note case would otherwise verify "999999").
2. The model states a number by writing its tag; **code writes the digits** and the unit (`agent/render.py`).
3. `agent/verify.py` checks every digit of the reply, in any script, including digits glued to Arabic letters or
   currency codes. A number the model typed itself survives only if it equals a field (then code rewrites it from the
   field, so "29.8" becomes "29.81") or is narrow context: a branch id after "branch"/"فرع", a row count before its own
   noun, a date/time/identifier from the results, "Day 3:" labels, or the user's own time span, rank or year ("last 7
   days", "top 3", "in 2023"). Anything else: **its sentence is removed** and the reply says so.
4. Units come from the data: a wrong currency is corrected, a "%" on money or a currency on a count is dropped, and a
   value copied next to its tag appears once.
5. Labels: interpretations carry "Inferred:" / "استنتاج:" (added by code when a sentence states a cause or likelihood
   without it); **gaps are written by code** ("Unknown: …", "Incomplete: no forecast for branch 8"), from each tool's
   status or error; forecast numbers carry the estimate note and the demo label (translated in Arabic).
6. `ChatResponse.evidence_refs` (existing field) lists what was used:
   `ev3|get_kpis|branches/0/net_sales=182450.0|USD|branch=3|period=…|source=…|metric_version=…`.
7. The trace counts numbers written from tags, retyped-and-matched, and removed.

Demo: `docs/review/evidence/assistant-phase-2/verify_demo.txt`.

## 2. Gates

| Gate | Result |
|---|---|
| 100% golden KPI cases exact | **9/9 at the pipeline level** (a model that writes tags; `test_agent_evidence.py`). Model level: tonight |
| ≥ 95% claims traceable | Every number that reaches the user is traced by construction (fuzzed: 120,000 adversarial answers, no unsupported number survived). The model's own rate (`traceable_rate`): tonight |
| `BE_STRICT_SKIPS=1 pytest` with CI's coverage gate | **761 passed, 124 skipped (absent data), 0 failed; coverage 92.94%** (`agent/verify.py` 98%) |
| ruff check / format --check / mypy / bandit `-ll` | clean / 230 files / 116 files no issues / no findings |
| Contracts | none changed; C-035 (how `evidence_refs` and the reply text look now) logged for .NET |

## 3. Eval changes

- New checks: **grounded** (nothing had to be removed: the model invented or computed no number) and **values** (the
  golden numbers are all stated exactly). Summary adds `traceable_rate`, `tag_rate` (share written from tags) and
  `golden_exact_rate`.
- The scorer now ignores tags and notes as "shown" numbers, counts interval levels as percents, and catches digits
  glued to Arabic letters or "SAR" (**the Phase 1 scorer missed those**).
- Golden set v1: 21 cases, 9 with expected values.

## 4. Limits (known, accepted for now)

- A tag or value of the wrong branch or row is still possible (a true value said about the wrong thing). The eval's
  expected values catch some of it; the specialists' structured findings (Phase 4) narrow it.
- Numbers written only in words ("مليونين", "two hundred thousand") are not checked.
- Causes without numbers ("waste rose because of bakery orders") cannot be verified; they are labelled Inferred.
- A sentence with one bad number is removed whole, including any true facts in it.
- The context rules are deliberately narrow: some harmless numbers ("in 2 weeks" the user never mentioned) are removed.
- Still open from the plan: G12 draft idempotency and explicit intent (Phase 5), business date and branch context
  (Phase 3, with the calendar), capacity (measured with the model).

## 5. Tonight: two eval runs (model needed)

*Superseded the same day by `ASSISTANT_PHASE_3.md` §5 (this branch now includes Phase 3).*

From `ai/`, after `caffeinate -ims ollama pull hf.co/unsloth/Qwen3.8-27B-GGUF:UD-Q3_K_XL` (lid open, on AC) and
`pkill -f "ollama serve"; OLLAMA_CONTEXT_LENGTH=16384 ollama serve > /tmp/ollama.log 2>&1 &`:

```bash
# 1. Pre-change baseline: the Phase 0 code, its own scorer, the old 12 cases (a temporary checkout)
git worktree add /tmp/be-eval-baseline e4fab50 && cd /tmp/be-eval-baseline/ai
uv venv -p 3.12 .venv && source .venv/bin/activate && uv sync --locked --extra dev --extra ml
python -m eval.agent_eval --out /tmp/be-eval-before
deactivate && cd - && git worktree remove --force /tmp/be-eval-baseline
# 2. This branch (Phases 1 and 2): context check first, then the golden set and the old cases
source .venv/bin/activate
python -m scripts.check_llm_context
python -m eval.agent_eval --out /tmp/be-eval-phase2
python -m eval.agent_eval --cases eval/agent_cases.json --tools all --out /tmp/be-eval-phase2-legacy
grep -c "truncating input prompt" /tmp/ollama.log; ollama ps
```

Watch in the results: `tag_rate` (does Qwen follow the tag instruction?), `traceable_rate` ≥ 95%, `golden_exact_rate`,
language ≥ 90% with the Arabic labels and notes, p95 latency against 45 s. If `tag_rate` is low, the retype-and-match
path still writes exact values; the prompt can then be tuned on evidence.
