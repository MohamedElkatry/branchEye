# Assistant: model registry and native Ollama (23 Dec 2026, Phase 8 brought forward)

Approved by Mohamed on 23 Dec 2026 ("yes, build it now": the registry, and Ollama's native API so G8 is fixed in code)
before Phase 4. Branch `feat/assistant-agents`, local commits, no push. Status: **built and verified with the small
models installed here; Qwen and the golden-set baseline still need tonight's download.** At most this moves toward
**Mock Integration Ready**.

## 1. What it does

- **Any Ollama model, by name:** `BE_LLM_PROFILE=ollama:<model>`, or a named profile in `config/models.yaml`; other
  runtimes (vLLM, llama.cpp, OpenAI-compatible, Claude) are profiles too. One setting or `python -m tools.models use`
  switches; a choice per role (`master`, `analytics`, `forecast`, `operations`) is ready for Phase 4.
- **G8 fixed in code:** Ollama goes through its native `/api/chat` (`clients/ollama_llm.py`), which applies `num_ctx`.
  Verified live: a server started without `OLLAMA_CONTEXT_LENGTH` loaded the model with 16,384 and kept a 9,416-token
  prompt. The context check starts each prompt with a fresh id (Ollama's prompt cache otherwise reports only new tokens)
  and names a model's own maximum when it cuts.
- **Commands:** `python -m tools.models list | show | test | use`; `python -m eval.compare --profiles a,b,c` writes a
  leaderboard and picks a model (any security failure or a cut context rejects one); `eval.agent_eval --profile`;
  traces and eval records carry the profile and model id.
- **External stays off** (`BE_LLM_ALLOW_EXTERNAL`): cloud providers, public URLs, and Ollama "cloud" models (refused
  before any data is sent). **Correction to Phase 1:** its block checked only the provider name, so a vLLM or
  OpenAI-compatible URL outside our network passed.
- **`.env.example` corrected:** it set `BE_LLM_PROVIDER=local`, which would have overridden the registry for anyone who
  copied it; "local" with no model or URL now counts as the default.

## 2. Live check on this Mac (small installed models, no download)

| Model | Result |
|---|---|
| `llama-small` (Llama 3.2 1B) | context OK; tool calling FAIL (`period: "last month"`, which the gateway rejects); golden sample 0/5 with no security failure |
| `ollama:gemma2:2b` | no tools; context cut: its maximum is 8,192 (kept 4,099 of ~9,400) |
| `bge-base-en-v1.5` | embedding only (can't chat) |

Neither small model can serve the assistant; they were used to prove the plumbing. Qwen is the candidate (tonight).

## 3. Gates

`BE_STRICT_SKIPS=1 pytest` with CI's coverage: **849 passed, 124 skipped (absent data), 0 failed**; coverage 93.18%; ruff, format, mypy (123 files) and bandit (runtime packages and `tools/`) clean. No
contract changed; `pyyaml` declared (already locked).

## 4. Limits

- `compare`'s routing score is the first-tool rate until the specialists exist (Phase 4).
- Ollama's `prompt_tokens` count only new tokens when the prefix is cached: token totals are a lower bound on repeats.
- llama.cpp and vLLM still take their context size from the server.

## 5. Tonight's steps (replaces Phase 3 §5)

From `ai/`, lid open, on AC:

```bash
caffeinate -ims ollama pull hf.co/unsloth/Qwen3.8-27B-GGUF:UD-Q3_K_XL
# The pre-change baseline runs the old /v1 code, which needs the server setting (harmless for the new code):
pkill -f "ollama serve"; OLLAMA_CONTEXT_LENGTH=16384 ollama serve > /tmp/ollama.log 2>&1 &
# 1. Pre-change baseline: Phase 0 code, its own scorer, the old 12 cases (a temporary checkout)
git worktree add /tmp/be-eval-baseline e4fab50 && cd /tmp/be-eval-baseline/ai
uv venv -p 3.12 .venv && source .venv/bin/activate && uv sync --locked --extra dev --extra ml
python -m eval.agent_eval --out /tmp/be-eval-before
deactivate && cd - && git worktree remove --force /tmp/be-eval-baseline
# 2. This branch: the model first, then the single-agent baseline on golden set v1
source .venv/bin/activate && uv sync --locked --extra dev --extra ml
python -m tools.models test qwen-local
python -m eval.agent_eval --profile qwen-local --out /tmp/be-eval-v1
python -m eval.agent_eval --cases eval/agent_cases.json --tools all --out /tmp/be-eval-legacy
grep -c "truncating input prompt" /tmp/ollama.log; ollama ps
# Optional, to compare other installed models on the same set:
python -m eval.compare --profiles qwen-local,ollama:<model> --out /tmp/be-compare
```

77 cases: plan for up to an hour per model.
