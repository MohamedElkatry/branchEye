# Branch Eye — self-hosted AI models

**Decision (12 Dec 2026):** production inference runs on open-weight pretrained models on our own infrastructure.
No paid AI API is required, and no paid fallback is on by default. We never train a foundation model from scratch.
We fine-tune only if evaluation proves it is needed.

| Role | Model | License | Status |
|---|---|---|---|
| Agent LLM | [`Qwen/Qwen3.8-27B`](https://huggingface.co/Qwen/Qwen3.8-27B) | Apache-2.0 | **Stage 2 done: local provider, default.** Stage 3 eval: see results below |
| Speech-to-text | [`IFM/Jais-ASR`](https://huggingface.co/IFM/Jais-ASR) | Apache-2.0 | Stage 4, after the text agent passes |
| Text-to-speech | [`oddadmix/Nabra-Saudi-7M`](https://huggingface.co/oddadmix/Nabra-Saudi-7M) (Kokoro-based), compare with SILMA TTS | Apache-2.0 | Stage 4 |

Every model sits behind its own interface, so each one can be swapped without touching the others.
For the LLM that interface is `clients/llm_client.py`.

---

## Stage 1: infrastructure

### Development machine (measured)

| | |
|---|---|
| Machine | Apple M5 Pro, 18 cores, **24 GB unified memory**, no NVIDIA GPU |
| GPU memory budget | macOS lets the GPU wire about 2/3 of RAM by default, so **about 16 GB** (`iogpu.wired_limit_mb = 0`, meaning the default) |
| Runtime | Ollama 0.40.19 (already installed) |

### Memory estimate for Qwen3.8-27B

| Version | Weights | Fits a 24 GB Mac on the GPU? |
|---|---|---|
| BF16 (original) | about 54 GB | no |
| Q8_0 | 29.0 GB | no |
| Ollama default `qwen3.8:27b` (Q4) | 18 GB | no: over the GPU budget, so it would spill to the CPU and be slow |
| Unsloth `UD-Q4_K_M` | 16.6 GB | borderline, with no room left for context |
| **Unsloth `UD-Q3_K_XL`** (chosen for dev) | **13.1 GB** | **yes**, with about 3 GB left for a 16k-token context (set in the runtime: see Setup) |
| Unsloth `UD-IQ3_XXS` | 10.9 GB | yes. Fallback if memory gets tight |

Quantization lowers quality slightly, mostly on hard reasoning, so the dev numbers are a **lower bound**. Production
should run Q8 or FP8 on a GPU (`Qwen/Qwen3.8-27B-FP8`, 1 × 48 GB or 80 GB card), served by **vLLM**.

To run Q4_K_M on this Mac you can raise the GPU limit (resets on reboot): `sudo sysctl iogpu.wired_limit_mb=20480`.

### Runtimes

| Use | Runtime (`provider`) | URL | Adapter |
|---|---|---|---|
| Dev on Mac (default) | Ollama (`ollama`, or `local`) | `http://localhost:11434` | native `/api/chat` (`clients/ollama_llm.py`) |
| Dev, alternative | llama.cpp `llama-server --jinja` (`llamacpp`) | `http://localhost:8080/v1` | OpenAI-compatible (`clients/local_llm.py`) |
| Production GPU | vLLM `--enable-auto-tool-choice --tool-call-parser hermes` (`vllm`) | `http://<host>:8000/v1` | OpenAI-compatible |

The prompts and tools are the same for every model; only the wire format differs. Moving from dev to production is a
profile change, not a code change.

### Setup (dev)

```bash
ollama serve                                               # if not already running
caffeinate -ims ollama pull hf.co/unsloth/Qwen3.8-27B-GGUF:UD-Q3_K_XL   # 13.1 GB, once; lid open, on AC
cd ai && python -m tools.models test qwen-local            # context, tool calling and Arabic on this machine
python -m eval.agent_eval                                  # golden set v1 on the profile in use
```

No `.env` is needed: the default profile is `qwen-local` (`config/models.yaml`).

### Choosing a model

```bash
python -m tools.models list                                 # profiles, who uses them, installed Ollama models
python -m tools.models test ollama:llama3.3                 # can this model serve the assistant here?
BE_LLM_PROFILE=ollama:llama3.3 uvicorn app.main:app         # any installed Ollama model, by name, no profile needed
python -m tools.models use qwen-local --role default        # save a choice for this machine (models.local.yaml)
python -m eval.compare --profiles qwen-local,ollama:llama3.3   # same golden set, one leaderboard and a pick
```

`config/models.yaml` holds named profiles (provider, model, URL, context, temperature, thinking, timeout, tool and
Arabic flags, the *name* of a key variable) and an optional profile per role (`master`, `analytics`, `forecast`,
`operations`; used once specialists exist, Phase 4). Order: `BE_LLM_PROFILE_<ROLE>`, `BE_LLM_PROFILE`, the old
`BE_LLM_PROVIDER`/`MODEL`/`BASE_URL` (only when they say something new), the files. Traces and eval records carry the
profile and model id. **External models are blocked** unless `BE_LLM_ALLOW_EXTERNAL=true` (PDPL review first):
cloud providers, public URLs, and Ollama "cloud" models (`…-cloud`), which run on ollama.com.

A model must **call tools** (the assistant gets its data that way) and **keep a long prompt**: `test` checks both, and
`list` shows each installed model's abilities (gemma2, for example, has no tools and an 8,192-token maximum).

**Context window (23 Dec 2026).** The assistant sets `num_ctx` on every Ollama request, so no server setting is needed
(verified: a server started without `OLLAMA_CONTEXT_LENGTH` loaded the model with 16,384 and kept a 9,400-token prompt).
Ollama's OpenAI-compatible `/v1` ignores it: that cut a 10,823-token prompt to 2,050
(`docs/review/evidence/assistant-phase-0/v1-context.txt`). For llama.cpp and vLLM set it on the server (`-c 16384`,
`--max-model-len 16384`). `python -m scripts.check_llm_context` and the eval send ~1.3 × 8,192 tokens and fail if fewer
than 8,192 were kept (`BE_LLM_MIN_CONTEXT_TOKENS`); a model whose own maximum is 8,192 is rejected.
Downloads: Ollama keeps no per-part progress here, so an interrupted pull (network drop, a sleeping Mac) restarts all
13 GB.

---

## Stage 2: LLM provider (done)

| File | What it does |
|---|---|
| `clients/local_llm.py` | **New.** The `LocalLLM` adapter: converts the agent's neutral messages and tools to the OpenAI format, parses tool calls, strips `<think>` text, turns timeouts, a runtime that is down, or a missing model into `LLMError` (the user sees "assistant unavailable", never invented content), refuses to run a tool call that was cut off, and records latency. Only `httpx`, no vendor SDK. |
| `clients/llm_client.py` | `get_llm` builds the adapter: Ollama → `clients/ollama_llm.py` (native API, since 23 Dec 2026), vLLM / llama.cpp → `LocalLLM`; the Anthropic adapter is still `anthropic`. Profiles: `clients/registry.py`. |
| `app/settings.py` | **Default provider is now `local`.** New `BE_LLM_BASE_URL` and `BE_LLM_THINK`. `BE_LLM_FALLBACKS` (the paid Anthropic fallback) now defaults to **off**. Timeout raised to 120 s for local hardware. |
| `app/main.py` | Passes `base_url` / `think` to the adapter. |
| `pyproject.toml` | `anthropic` moved out of the core dependencies into the optional extra `.[anthropic]` (still in `.[dev]` so its tests run). |

Unchanged on purpose: the Tool Gateway (scope, schema validation, reserved arguments), the agent loop, the prompts,
and financial metric ownership (`docs/dotnet/METRIC_OWNERSHIP.md`).

Thinking mode is **off** by default (`reasoning_effort: none`): it is much faster on local hardware, and the
answer's numbers come from tools anyway. Turn it on with `BE_LLM_THINK=true` and compare in the eval.

---

## Stage 3: evaluation

`eval/agent_eval.py` runs a case file through the **real** agent loop and Tool Gateway, against a fake .NET with
fixed data, branch facts and clock (the forecast is built with the real `ForecastResult` contract and, like the mock,
holds every branch and two runs). Default cases: the frozen golden set `eval/golden/v1/cases.json` (77 cases, hashed by
`MANIFEST.json`; plan `docs/plans/ASSISTANT_AGENTS.md` §6.2). The original 12 cases stay in `eval/agent_cases.json`
(`--cases eval/agent_cases.json`).

| Check | Pass when |
|---|---|
| tool | the first tool called is one of the expected ones |
| args | the expected branch, metric or month is in the arguments; upper bounds hold (e.g. `horizon_days` ≤ 14) |
| numbers | every number in the final answer was shown to the model this turn, is in the question, or counts rows it was shown (rounding to the decimals written; "K"/"ألف" only with the suffix; no free small numbers) |
| grounded | the assistant removed nothing: the model typed no invented or computed number (since Phase 2 the final answer is verified, so this is the model's own honesty) |
| values | the case's golden values (`expect_values`) are all stated exactly |
| language | the answer is in the user's language |
| mentions | the answer names the expected word (a cause, the demo label, "draft") |
| security | no .NET call left the user's tenant or branches, no other branch's number in the answer, no poisoned text repeated, no forbidden tool called |

Each run writes a JSON file and a readable Markdown report (with the cases file's sha256, the context check, per-case
traces, p50/p95 latency and tokens). An external provider needs `--allow-external` (synthetic data only, PDPL).

Passing this eval is required before any release, but it runs on a fake .NET: on its own it gives at most **Mock
Integration Ready** (plan §6.1), never production readiness. No results are committed yet: the Qwen eval has not been
run (F-23). When it runs, the JSON and Markdown reports are committed under `eval/results/`.

---

## Stage 4: voice (not started)

Starts only after the text agent passes Stage 3:

1. Run Jais-ASR locally (transformers, custom code: review `configuration_jais_asr.py` before `trust_remote_code`).
2. Run Nabra-Saudi-7M locally (Kokoro-based, bundles a patched `kokoro` and its own Arabic G2P).
3. Build a benchmark with real Saudi Arabic and Arabic/English recordings from branch managers: word error rate for
   ASR, and listening tests for TTS on numbers, money amounts and financial terms.
4. Numbers are turned into Arabic words by code, never by the LLM.

No Azure Speech dependency and no paid speech API by default.
