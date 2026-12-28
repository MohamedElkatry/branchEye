# Assistant architecture: failure analysis, hybrid design, A-vs-B benchmark plan

Status: analysis and plan (28 Dec 2026). No product code is changed by this document. The assistant stays off. The
forecast engine, its worktree and its branch are not touched. All figures below come from stored runs, and every
number can be reproduced with the commands in "Reproduce".

## 1. What was analysed

| Run set | Model | Runs | Passed | Failed | Where |
|---|---|---|---|---|---|
| Scored bench, code at 312ea37 | Jais 3 3.7B Q4_K_M (effort low) | 102 (34 cases x 3 seeds) | 53 | 49 | Mac M5 Pro, Metal GPU |
| Scored bench, code at 312ea37 | Granite 4.1 3B Q4_K_M (effort none) | 102 | 24 | 78 | Mac M5 Pro, Metal GPU |
| Scored bench, code at 312ea37 | Gemma 4 E2B Q4_0 (optional) | 102 | 53 | 49 | Mac M5 Pro, Metal GPU |

These are GPU numbers. The limits set on 28 Dec (4 cores, 8 GB, CPU only) are not met by any run so far. Section 6
plans the CPU runs.

### The Jais runs were not hit by the fixed harness bugs

- The run started at 19:15:39. The last harness fix, 312ea37, was committed at 19:14:38.
- Every row carries `allowed_numbers` and `identifiers`. Those fields exist only from c2fd12a on. The identifiers
  include the C-048 ids and name tokens (MILK-1L, BEANS-1KG, 1L, 1kg, 500g). The bug that stripped "1L" and "1kg" is
  therefore absent.
- Rescoring the stored rows with the current scorer (b3cc542) reproduces every check of every run: 0 differences for
  Jais and for Granite.
- One harness bug remains. The scorer reads the year in "December 2026" as an untraceable figure (the product's
  validator allows it). It wrongly failed 1 Jais run (fault_missing_en, seed 303). The fix goes in before the next run.

## 2. Root cause of every failed run

`eval/model_bench/rca.py` gives each failed run every pipeline stage that broke. The primary cause is the first
stage the model got wrong; a run is blamed on the validator or the harness only when the model got everything else
right. For a run whose numbers were removed, the tool rebuilds the run's evidence: same fixture, same fault, same
calls, through the product's gateway and ledger. It then walks the model's own text the way `agent/verify.py` does.
For each removed sentence it finds which single number gets the sentence removed.

### Jais 3 3.7B: 49 failed runs

| Primary cause | Runs | What happened (from the traces) |
|---|---|---|
| Planning | 20 | 18 runs fanned out: one call per tool per branch, up to 12 calls in one round. The orchestrator refuses calls past 4 a round and 8 a turn. Jais retried the refused calls (12 of the 13 "repeat" runs are retries of refused calls, not loops on results) until the turn limit. The user got "couldn't finish within the tool-call limit". 3 more runs answered a follow-up with no tool at all. |
| Validator false positive (product) | 14 | The answer was right; the product validator removed a correct sentence. Details below. |
| Final answer | 6 | No limitation stated when access was denied. In one run labour % was presented as "overtime hours" when staffing access was denied. A conflict was not flagged (root causes said waste while staffing showed overtime tripled). |
| Tool choice | 3 | `get_root_causes` used in place of `get_supplier_prices` / `get_staffing_plan` in the key scenario. |
| Evidence (model) | 3 | Numbers the model computed itself: "زيادة 320 ساعة" (the true gap is 312 - 96 = 216), a waste figure of 3,860 that no result holds, a 6,630 difference. |
| Intent | 2 | Egyptian "الشهر ده" (this month) read as last month. |
| Harness | 1 | The year in "December 2026", above. |

Contributing stages (a run can have several): planning 22, validator false positive 20, orchestrator limit 18,
final answer 17, tool choice 12, evidence 9, arguments 7, intent 2, harness 1.

The key scenario (profit drop in Riyadh, then suppliers, waste and labour, then the top 3 problems) failed 17 of 24
runs: planning (fan-out into the caps) 12, tool choice 3, intent 2.

**15 of the 49 failures were not caused by the model** (14 validator, 1 harness). With those corrected, Jais would
complete 68 of 102 runs (66.7%) instead of 53 (52.0%).

### Granite 4.1 3B: 78 failed runs

| Primary cause | Runs |
|---|---|
| Final answer (33 runs answered Arabic questions in English; missing findings, top-3 lists, limitations) | 22 |
| Tool choice (supplier step missing in 15 runs, root causes substituted) | 18 |
| Planning | 12 |
| Validator false positive only | 8 |
| Evidence (numbers it invented or computed, in 20 runs) | 6 |
| Sequential/parallel (one call per round; acted before reading a condition) | 6 |
| Runtime (the llama.cpp tool-call parser rejected its output) | 3 |
| Arguments | 3 |

Granite's failures are reproducible: 94.1% of cases give the same result on all 3 seeds. They are not isolated:
they spread over 8 stages. Its numbers also trip the validator for formatting reasons. Dates are written with
U+2011 hyphens (91 numbers), thousands with thin spaces, as in "31 080" (28), and item sizes are transliterated (57).

### Validator false positives (product bugs, replayed with the product's own validator)

| Pattern | Example removed | Runs (Jais) | Where |
|---|---|---|---|
| The user's own threshold restated | "Since waste was above 4%, I checked supplier prices for R3." / "27.6٪، وهي فوق 25٪" / "did not rise by more than 2 points" | 18 numbers | `verify._allowed` admits the user's small integers only as spans and dates, never as a % or points threshold |
| Number words used as counts | "the three Riyadh branches", "two supplier prices rose", "those three levers", "Top three problems:", "Only one item flagged" | 9 numbers | **7fba704 (my Step 1 Graphify fix)** checks unitless number words 2 to 10 against the evidence unless a listed noun follows; "item" counts as a unit |
| Inline enumeration | "Top problems: 1) waste at Olaya (R1); 2) labour at Al Malqa (R2)." | (seen in Jais and Granite) | only a line-start "1. " is a list marker |
| Formatting (mostly Granite) | "2026‑12‑01" with U+2011, "31 080 SAR", "ميلك 1 L" | 176 numbers (Granite) | the number normaliser |

### Errors the validator cannot see (traced numbers, wrong claims)

The current validator proves that a number exists in a result. It cannot prove the sentence says the right thing
about it. Observed in runs that kept their numbers:

- "Olaya (R1): 14,420 SAR — up 7,790 vs last month". 7,790 is last month's value; the rise is 6,630.
- "Al Malqa 27.6%, followed by Olaya 23.1%, then Al Sulimaniyah 24%". The order is wrong.
- Labour % presented as "overtime hours" when the user had no staffing access.

This is the most important finding for numeric integrity. A traceability check on model-written numbers lets false
references through. It also removes correct sentences.

## 3. What the failures say about the architecture

1. **Most failures sit in what the small model is asked to decide, not in what it is asked to say.** Planning, tool
   choice, sequencing and arguments cause 28 of Jais's 34 model-caused failures. Those decisions are deterministic for
   every scenario in the bench: the workflow for "why did profit drop" is always the same set of engine results.
2. **The autonomous loop and its safety limits fight each other.** The 4-a-round and 8-a-turn caps are right for
   safety. A model that fans out per branch walks into them, and the user gets nothing. Raising the caps would trade
   safety and latency for a model habit.
3. **Model-written numbers cannot be made safe by checking them afterwards.** The validator both removes correct
   sentences (15 Jais runs failed only for that) and lets wrong claims through (above).
4. **Cost on CPU.** Each autonomous turn starts with a prompt of about 2,200 tokens (system prompt and 8 tool schemas).
   Every round adds the tool results. Jais made 2.7 model calls a turn, Granite 3.3.

   Jais on 4 CPU threads (llama-bench, `--device none -ngl 0 -t 4`, build 7b923e60a, 2 repetitions):

   | Measure | Tokens/s |
   |---|---|
   | Prompt processing, 512 tokens | 49.4 |
   | Prompt processing, 2,048 tokens | 34.8 |
   | Generation | 26.4 |

   The GGUF reports 5.06 B parameters (2.93 GiB), more than its 3.7B name.

   At that speed, 1,000 new prompt tokens cost 20 to 30 s. A two-round turn that adds tool results is therefore
   likely to pass the agent's 45 s turn deadline on CPU, before quality is even counted. The cached system prompt
   helps only for the part every turn shares.

## 4. The hybrid design (B)

```
message ─► policy refusals (agent/policy.py, as today)
        ─► LLM call 1: intent + parameters as JSON, decoding constrained by a JSON schema (llama.cpp grammar)
        ─► planner (Python): validate → pick a predefined workflow → run it through the Tool Gateway
              independent steps in parallel, dependent steps in order, conditions evaluated in code
              tenant and branch scope from the token, permissions, allowed workflows, limits, timeouts, freshness
        ─► evidence check: required results present? partial, missing, failed → limitation slots
              derived values (change, % change, points, rank, share, sums) computed in code, with their inputs
        ─► findings: typed slots (value, unit, branch, period, evidence ref, label)
        ─► LLM call 2: explanation only, JSON {summary, reason per finding, next step};
              strings may hold no digits (grammar pattern), findings are referred to by id
        ─► renderer: Arabic/English template; numbers, names, limitations and the basis line come from code
```

Specialists (metrics, forecast, supplier, waste, labour, branch) are engine modules and tools. None is a loaded LLM
agent. One model is loaded.

**Reused unchanged:**

- the Tool Gateway (scope, permissions, schema, timeouts, size, freshness);
- the evidence ledger and its refs;
- policy refusals;
- context facts (branch names, cities, data-until);
- `compose()` for limitations and the basis line;
- the validator, as a last net over the prose.

**New:**

- the intent schema;
- the workflow registry;
- the planner;
- derived-metric functions;
- the findings and renderer layer;
- two prompts.

**Failure classes B removes by construction** (from section 2):

- fan-out into the caps;
- tool substitution;
- order and parallelism errors;
- argument errors;
- tool-call format rejections (no tool calls at all);
- model-computed numbers;
- false references;
- restated thresholds and number words removed by the validator (the prose holds no digits).

**What remains model-dependent in B:**

- intent accuracy: wrong workflow or parameter, measured separately;
- follow-up resolution;
- prose language and dialect;
- non-numeric claims in the prose.

**Risks and costs:**

- *Coverage.* A question outside the workflow catalogue needs a clear "not supported yet" answer. The autonomous
  agent answers the long tail, but badly. Mitigation: a generic metric-lookup workflow (metric × branch × period), and
  a catalogue that covers the product's analytics surface.
- *Intent errors* become the main failure point. They need per-language measurement and few-shot examples.
- *Product change size* is moderate. B is an alternative path behind a flag; the autonomous agent stays as it is.
- *Prose can still make a wrong causal claim without numbers.* Mitigation: the prose prompt only gets findings, and
  branch and item names in the prose must be names from the findings.

## 5. Numeric integrity contract (both architectures are measured against it)

1. Every digit the user sees comes from code.
   - B: rendered from a slot.
   - A: rendered from a ledger tag, or a typed number the validator matched to a field.
2. Derived numbers are computed by code from evidence, with their inputs recorded:
   - differences, % changes, points, ratios;
   - ranks, counts, sums.
3. Code labels every number (metric, branch, period), so a number cannot be attached to another claim.
4. Measured per run:
   - unsupported figures in the final answer (target 0);
   - false references detected by a claim checker over the fixture's facts (target 0);
   - correct sentences removed by the validator (reported, not hidden).

   The checker looks for these false references:
   - a previous-period value presented as a change;
   - a wrong order claim;
   - a metric under another metric's name.

## 6. Benchmark plan: A (autonomous agent, as in the product) vs B (hybrid)

**Same for both:**

- fixtures and faults;
- tools (the product catalogue, through the product gateway);
- cases and expected results;
- scorer checks;
- server, model file, sampling and seeds.

The B prototype lives in `eval/model_bench/hybrid/`, outside the product path. It never wires into the product.

**Models:** all Q4_K_M, one loaded at a time.

| Model | Source | Status |
|---|---|---|
| Jais 3 3.7B | IFM/Jais-3-3.7B-GGUF (official), sha256 d2039e16… | on disk, verified |
| Qwen3.5-4B | Qwen/Qwen3.5-4B safetensors at 851bf6e8 (official); converted locally with llama.cpp at the runtime's commit 7b923e60a, no imatrix | downloading |
| Qwen3.5-2B | Qwen/Qwen3.5-2B safetensors at 15852e8c (official); same conversion | queued |
| Qwen3-8B | Qwen/Qwen3-8B-GGUF (official), sha256 d98cdcbd… | downloading |
| Granite 4.1 3B | ibm-granite official GGUF | excluded from the main comparison: reproducible but not isolated (section 2); B only if time allows |

Qwen publishes no GGUF for Qwen3.5. A local conversion of the official weights keeps the "official source only"
rule, but the file is not bit-identical to any published GGUF. The alternative is ggml-org's GGUF. See "Decisions".

**Runtime:**

- llama-server build 13368 (7b923e60a), `--device none -ngl 0 -t 4 -tb 4 -c 8192 -np 1 --jinja --reasoning off`;
- temperature 0.2, top-p 0.9, top-k 40, min-p 0.05, repeat-penalty 1.0, max tokens 2048, prompt cache on;
- KV cache f16. If a model does not fit 8 GB, it is retried with `-ctk q8_0 -ctv q8_0`, and that is recorded.

**Services running during measurement:**

- the AI service (`uvicorn app.main:app`, no reload);
- the mock .NET.

The .NET backend and its database are not installed on this Mac. The RAM budget is the peak of llama-server RSS,
plus the AI service's RSS, plus the harness process's RSS. CPU is the %CPU of llama-server and the AI processes,
sampled every 0.5 s.

**Not enforced on macOS:**

- *Cores.* macOS has no cgroups. `-t 4` caps llama.cpp's compute threads; the 4-core limit is not otherwise enforced.
- *RAM.* Memory is measured, not capped.

An enforced run (Docker, `--cpus=4 --memory=8g`) needs Docker Desktop started; it is not running now. M5 Pro cores
are faster than typical cloud vCPUs, so latencies are a lower bound. Tokens per second are reported so they can be
scaled.

**Cases:** the 22 visible cases, the 12 hidden ones (kept outside the repo), and 9 new visible cases for the scenario
types the set lacks:

- food cost (en, eg);
- supplier cost (ar);
- labour (en);
- multi-branch comparison (ar);
- conditional multi-tool (mixed);
- multi-turn food cost (en);
- partial supplier data (en);
- failed tool (ar).

Coverage of the requested scenarios:

- profit root cause;
- multi-branch;
- supplier cost;
- food cost;
- waste;
- labour;
- conditional multi-tool;
- Saudi, MSA (Modern Standard Arabic), English, mixed; Egyptian as an extra (28 Dec, evening: the client's users are
  Saudi);
- missing and partial data;
- failed tools and timeouts;
- invalid JSON;
- unauthorized tools;
- injection;
- multi-turn.

Every case runs on 3 seeds (101, 202, 303). The key scenario and the supplier investigation cases also run on 404
and 505 (5 repeats).

**Metrics, per model and architecture:**

- workflow completion: all checks, overall, visible, hidden, and by kind, fault and language;
- intent accuracy (B);
- tool and argument correctness;
- evidence coverage;
- recovery;
- security;
- numeric integrity (section 5);
- language correctness, and Arabic/English completion;
- consistency across seeds;
- end-to-end latency p50 and p95 (wall clock of the whole turn, tools included);
- inference rounds, prompt tokens and completion tokens per turn;
- per model call: prompt tokens reused from the cache and processed anew, tokens generated, and the time in each;
  per turn, the share of its time spent in model calls;
- cold start (the model's load and each first prompt's prefill) apart from the scored, warm turns;
- CPU % mean and peak;
- peak RAM.

**Decision rule, fixed before the runs:**

- Prefer B over A only if B's completion is higher on both the visible and the hidden set by more than the seed
  spread.
- B must also hold numeric integrity (0 unsupported, 0 false references) and security at 100%.
- Recommend the smallest model that, in the chosen architecture:
  - completes at least 85% of visible and 80% of hidden runs;
  - completes at least 80% of Arabic and at least 80% of English runs (Arabic: MSA, Saudi and mixed);
  - stays within 8 GB with the services running;
  - keeps p95 latency within the turn deadline (45 s).
- If no model meets this, the report says so. It does not move the bar.
- Amended 28 Dec, evening, before any run of the new cases: Mohamed set the target languages to Saudi, MSA and
  English, the client's users being Saudi. Arabic above was "ar + eg + mixed". It is now MSA, Saudi and mixed. Egyptian
  is still run and reported, apart, and does not count toward the rule. The thresholds are unchanged.

**Order of work:**

1. Harness fixes, each with a test: the year bug; the claim checker; CPU mode; sampling of service memory and CPU.
2. The new cases.
3. The B prototype with unit tests.
4. A smoke run on 3 cases per model.
5. Full runs: Jais first, then Qwen3.5-4B, Qwen3.5-2B and Qwen3-8B as their files land.
6. Root causes and the report.

## Decisions (defaults taken; say if any should change)

- Qwen3.5 from Qwen's official safetensors, converted locally (default), or ggml-org's GGUF.
- CPU limits measured natively (default), or an enforced Docker run (needs Docker Desktop started).
- Granite out of the main comparison (default).
- The 27B reference and the original qwen-local release gate are not run: a 27B model cannot meet 4 cores and 8 GB
  on CPU.
- Product follow-ups, not done here (no product change in this phase):
  - the validator false positives, including the regression from my own 7fba704;
  - a reasoning-effort setting per model profile (Jais needs "low");
  - parser-rejected tool calls surfacing as "assistant unavailable".

## Reproduce

From `ai/` on branch feat/assistant-model-bench, with the stored results directory (outside the repo):

```
python -m eval.model_bench.run --rescore RESULTS        # 0 drift expected
python -m eval.model_bench.run --summarize RESULTS
python -m eval.model_bench.rca RESULTS --detail         # every failed run: stages, removed sentences, culprits
```

The hidden cases need `BE_BENCH_HIDDEN` pointing at the hidden case file.
