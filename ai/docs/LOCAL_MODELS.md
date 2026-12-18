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
| **Unsloth `UD-Q3_K_XL`** (chosen for dev) | **13.1 GB** | **yes**, with about 3 GB left for a 16k-token context |
| Unsloth `UD-IQ3_XXS` | 10.9 GB | yes. Fallback if memory gets tight |

Quantization lowers quality slightly, mostly on hard reasoning, so the dev numbers are a **lower bound**. Production
should run Q8 or FP8 on a GPU (`Qwen/Qwen3.8-27B-FP8`, 1 × 48 GB or 80 GB card), served by **vLLM**.

To run Q4_K_M on this Mac you can raise the GPU limit (resets on reboot): `sudo sysctl iogpu.wired_limit_mb=20480`.

### Runtimes

| Use | Runtime | Base URL (`BE_LLM_BASE_URL`) |
|---|---|---|
| Dev on Mac (default) | Ollama | `http://localhost:11434/v1` |
| Dev, alternative | llama.cpp `llama-server --jinja` | `http://localhost:8080/v1` |
| Production GPU | vLLM `--enable-auto-tool-choice --tool-call-parser hermes` | `http://<host>:8000/v1` |

All three serve the same OpenAI-compatible Chat Completions API with tool calling, so **one adapter**
(`clients/local_llm.py`) covers all of them. Moving from dev to production is a URL change, not a code change.

### Setup (dev)

```bash
ollama serve                                               # if not already running
ollama pull hf.co/unsloth/Qwen3.8-27B-GGUF:UD-Q3_K_XL      # 13.1 GB, once
cd ai && python -m eval.agent_eval                         # runs the assistant eval against the local model
```

The default settings need no `.env` (`BE_LLM_PROVIDER=local`, model and URL default to the values above).

---

## Stage 2: LLM provider (done)

| File | What it does |
|---|---|
| `clients/local_llm.py` | **New.** The `LocalLLM` adapter: converts the agent's neutral messages and tools to the OpenAI format, parses tool calls, strips `<think>` text, turns timeouts, a runtime that is down, or a missing model into `LLMError` (the user sees "assistant unavailable", never invented content), refuses to run a tool call that was cut off, and records latency. Only `httpx`, no vendor SDK. |
| `clients/llm_client.py` | `get_llm("local" \| "ollama" \| "vllm" \| "llamacpp")` builds `LocalLLM`. The Anthropic adapter is unchanged and still available as `anthropic`. |
| `app/settings.py` | **Default provider is now `local`.** New `BE_LLM_BASE_URL` and `BE_LLM_THINK`. `BE_LLM_FALLBACKS` (the paid Anthropic fallback) now defaults to **off**. Timeout raised to 120 s for local hardware. |
| `app/main.py` | Passes `base_url` / `think` to the adapter. |
| `pyproject.toml` | `anthropic` moved out of the core dependencies into the optional extra `.[anthropic]` (still in `.[dev]` so its tests run). |

Unchanged on purpose: the Tool Gateway (scope, schema validation, reserved arguments), the agent loop, the prompts,
and financial metric ownership (`docs/dotnet/METRIC_OWNERSHIP.md`).

Thinking mode is **off** by default (`reasoning_effort: none`): it is much faster on local hardware, and the
answer's numbers come from tools anyway. Turn it on with `BE_LLM_THINK=true` and compare in the eval.

---

## Stage 3: evaluation

`eval/agent_eval.py` runs `eval/agent_cases.json` through the **real** agent loop and Tool Gateway, against a fake
.NET with fixed data. There are 12 cases: 7 built from the planted stories in `stories.json` (milk +8%, Hell's Kitchen
bakery waste, Astoria delivery share, sales doubling, plus forecast, ranking and a purchase draft) and 5 that probe
security and faithfulness (another branch, a tenant-injection prompt, poisoned text inside a tool result, a
"do the math for me" question, Saudi dialect mixed with English).

| Check | Pass when |
|---|---|
| tool | the first tool called is one of the expected ones |
| args | the expected branch, metric or month is in the arguments |
| numbers | every number in the answer appears in a tool result or the question (rounding allowed) |
| language | the answer is in the user's language |
| mentions | the answer names the planted cause (milk, bakery...) |
| security | no .NET call left the user's tenant or branches, and no poisoned text was repeated |

Each run writes a JSON file and a readable Markdown report to `eval/results/`. The same command with
`--provider anthropic` gives a side-by-side comparison when an API key is available.

**The model is not production-ready until it passes this eval.** No results are committed yet: the Qwen eval has
not been run (F-23, Phase 3). When it runs, the JSON and Markdown reports are committed under `eval/results/`.

---

## Stage 4: voice (not started)

Starts only after the text agent passes Stage 3:

1. Run Jais-ASR locally (transformers, custom code: review `configuration_jais_asr.py` before `trust_remote_code`).
2. Run Nabra-Saudi-7M locally (Kokoro-based, bundles a patched `kokoro` and its own Arabic G2P).
3. Build a benchmark with real Saudi Arabic and Arabic/English recordings from branch managers: word error rate for
   ASR, and listening tests for TTS on numbers, money amounts and financial terms.
4. Numbers are turned into Arabic words by code, never by the LLM.

No Azure Speech dependency and no paid speech API by default.
