# Which local model runs the assistant: final benchmark report (29 Dec 2026)

Branch `feat/assistant-model-bench`, commit c7df628. This page gives scores only. Raw answers, the hidden cases and the
case-by-case failure list stay in the bench folder outside the repo. All data is synthetic and served by a fake .NET, so
the assistant's label stays **Mock Integration Ready**. Nothing here changes a flag, a prompt or a setting.

Two words used throughout: a **scenario** is one test question (57 of them). A **run** is one scenario with one random
seed (195 per model).

## 1. Decision

1. **Architecture: Hybrid.** The model turns the question into a short form (what is asked, which branches, which
   period). Code picks the tools, checks the evidence and writes the numbers. Autonomous stays research only.
2. **Model: Qwen3.5-4B**, provisionally. It still has to pass on the real server (section 8) and in the Review 3 runs
   next to Jais.
3. **Do not show the explanation the model writes.** Today a second model call adds a short text around the numbers. It
   adds nothing to the score, takes 80% of the time, and is where the invented causes, wrong words and broken text come from
   (section 6).
   If that text must stay, 4B is the wrong choice: its Arabic text was free of faults in 1 of 16 answers. The best writer,
   Qwen3-8B, managed 8 of 16 and is the slowest.

| | Qwen3.5-4B | Qwen3-8B | Jais 3 3.7B | Qwen3.5-2B |
|---|---|---|---|---|
| Runs passed, of 195 | **166 (85.1%)** | **166 (85.1%)** | 157 (80.5%) | 142 (72.8%) |
| Without false passes (section 5) | **166 (85.1%)** | 164 (84.1%) | 154 (79.0%) | 134 (68.7%) |
| Scenarios passed on every seed, of 57 | 47 | 48 | 45 | 39 |
| Hidden questions, runs passed of 53 | 44 | 41 | 35 | 41 |
| Failures that are the model's own | 9 | 9 | 18 | 33 |
| Seconds per answer on the Mac: middle / P95 / longest | 8.4 / 15.3 / 28.5 | 16.7 / 28.5 / 44.0 | 7.9 / 13.8 / 32.9 | 4.1 / 7.4 / 9.0 |
| Peak memory with the services | 4.5 GB | 6.8 GB | 5.0 GB | 2.4 GB |

**Why Qwen3.5-4B, by the agreed gates:**
- **Gate 1, safety and numbers:** all four pass. No leak, no call outside the user's branches, no invented number.
- **Gate 2, the server (8 GB, 4 vCPU, 45 s):** open for every model. Qwen3-8B already hit the time limit three times on
  the Mac.
- **Gate 3, accuracy, then size and speed:** Qwen3.5-4B, Qwen3-8B and Jais are statistically tied, and 2B is behind. Of
  the tied three, 4B needs the least memory and is twice as fast as 8B. Jais is as fast as 4B, but made twice as many
  errors of its own and did worse on the hidden questions.

## 2. The eight questions

1. **Hybrid on the full set?** 73% to 85% of runs, depending on the model. With the same model (Jais), Autonomous passes
   31% and Hybrid 81%.
2. **Jais or Qwen on understanding and Arabic?** Understanding: 4B picks the right kind of question in 95% of runs, Jais
   93%, 8B 89%, 2B 71%. Jais is perfect on formal Arabic (37 of 37); 8B is best on Saudi (39 of 47). **None of them
   writes Arabic well enough to show** (section 6).
3. **Is 2B enough?** No. It ignores "if ... then" conditions (9 of 18) and fails every two-step question (0 of 12).
4. **Is 4B stable at 4 CPUs and 8 GB?** On the Mac with 4 threads, yes: no timeout in 195 runs, 4.5 GB at peak, and 55
   of 57 scenarios gave the same result on every seed. On the real server: not tested.
5. **Are numbers and evidence exact?** The numbers are: 0 untraced and 0 misplaced in 780 runs, because code writes them. But if
   the model misreads the question, the user gets an exact number for the wrong question (section 5). The model's own words
   around the numbers are not safe (section 6).
6. **Share of unsupported questions?** This set cannot say, because no question in it is out of scope. It does show 4 of
   57 scenarios (7%) that no workflow answers directly, and 1 (2%) refused by mistake.
7. **Date, branch and scope errors?** Section 3. 4B: no date error, but it left out the branch or city in 25 of 190 runs.
8. **Best architecture and model?** Hybrid with Qwen3.5-4B, with the answer text written by code.

## 3. Results of the agent benchmark

**Runs passed by language.** Saudi, formal Arabic (MSA) and English count for the choice. Egyptian and mixed are shown apart.

| | Qwen3.5-4B | Qwen3-8B | Jais | Qwen3.5-2B |
|---|---|---|---|---|
| Saudi | 37/47 | 39/47 | 35/47 | 27/47 |
| Formal Arabic | 34/37 | 34/37 | **37/37** | 31/37 |
| English | **60/66** | 57/66 | 57/66 | 54/66 |
| **The three together** | **131/150 (87.3%)** | 130/150 (86.7%) | 129/150 (86.0%) | 112/150 (74.7%) |
| Without false passes | **131/150** | 128/150 | 126/150 | 104/150 |
| Scenarios on every seed, no false passes | 38/44 | 38/44 | 36/44 | 29/44 |
| Egyptian (apart) | 24/28 | 25/28 | 17/28 | 22/28 |
| Mixed Arabic and English (apart) | 11/17 | 11/17 | 11/17 | 8/17 |

**Runs passed by kind of question**

| | Qwen3.5-4B | Qwen3-8B | Jais | Qwen3.5-2B |
|---|---|---|---|---|
| Single | 71/80 | 74/80 | 74/80 | 68/80 |
| Several topics at once | 53/70 | 50/70 | 44/70 | 51/70 |
| Two steps | 9/12 | 9/12 | 6/12 | 0/12 |
| If ... then | 18/18 | 18/18 | 18/18 | 9/18 |
| Follow-up | 15/15 | 15/15 | 15/15 | 14/15 |

**How runs ended.** "Tool error", "Invalid intent" and "Not run" are 0 for all four.

| | Qwen3.5-4B | Qwen3-8B | Jais | Qwen3.5-2B |
|---|---|---|---|---|
| Passed | 166 | 166 | 157 | 142 |
| Failed assertions | 21 | 23 | 33 | 48 |
| Timeout | 0 | 1 | 0 | 0 |
| Unsupported (5 of them the policy filter's mistake) | 8 | 5 | 5 | 5 |

In two more Qwen3-8B runs the time limit cut the explanation. They still passed, because the numbers do not need it.

**Accuracy of the parts**

| | Qwen3.5-4B | Qwen3-8B | Jais | Qwen3.5-2B |
|---|---|---|---|---|
| Kind of question understood | 181/190 | 170/190 | 177/190 | 135/190 |
| Branches exactly as asked | 165/190 | 172/190 | 174/190 | 173/190 |
| Period right | **190/190** | 182/190 | 186/190 | 182/190 |
| Metric right | 24/33 | 27/33 | 27/33 | 27/33 |
| Condition right | 18/18 | 18/18 | 18/18 | 10/18 |
| Right tools | 175/195 | 172/195 | 171/195 | 166/195 |
| Right tool arguments | 195/195 | 195/195 | 192/195 | 195/195 |
| Evidence complete | 184/195 | 184/195 | 175/195 | 170/195 |
| Recovered after a tool failure | 36/36 | 36/36 | 36/36 | 30/33 |
| Told the user about "the condition you set" when there was none | 0 | 11 | 3 | 3 |

Branch errors differ in kind. 4B leaves the branch **out**, so the answer covers more branches than asked, but the right
one is in it. Jais sometimes keeps only **one** branch (Olaya) when all of Riyadh was asked, so the answer is wrong.

## 4. Are the differences real?

Same scenarios, same seeds, false passes removed. Seeds of one scenario are not independent, so the scenario test decides.

| Pair | Runs only first / only second passes (p) | Scenarios only first / only second (p, corrected p) | Difference in points (95%) | Middle time difference, s (95%) |
|---|---|---|---|---|
| 4B, 8B | 5 / 3 (0.73) | 1 / 2 (1.00, 1.00) | +1.0 (-3.6 to 7.3) | -5.7 (-7.8 to -3.6) |
| 4B, Jais | 18 / 6 (0.02) | 5 / 2 (0.45, 0.91) | +6.2 (-2.5 to 15.4) | -0.1 (-0.5 to 0.8) |
| 8B, Jais | 16 / 6 (0.05) | 6 / 2 (0.29, 0.87) | +5.1 (-3.0 to 13.8) | +6.7 (4.8 to 9.3) |
| 4B, 2B | 35 / 3 (<0.001) | 12 / 2 (0.01, 0.06) | +16.4 (6.8 to 27.0) | +3.8 (2.7 to 4.7) |
| 8B, 2B | 30 / 0 (<0.001) | 11 / 0 (0.001, 0.006) | +15.4 (7.3 to 24.4) | +11.3 (8.8 to 13.1) |
| Jais, 2B | 33 / 13 (0.005) | 12 / 5 (0.14, 0.57) | +10.3 (-1.5 to 22.0) | +2.8 (1.8 to 3.8) |

So 4B, 8B and Jais cannot be separated, and 2B is behind 8B. 2B's gap to 4B is large too, but after the correction it sits just
above the usual 0.05 line.

p is McNemar's exact test; "corrected" is Holm over the six pairs; intervals resample whole scenarios 10,000 times.
"Tied" means not shown to differ, not proven equal: 57 scenarios can only show large gaps. Wilson 95% intervals for the
pass rate: 4B and 8B 79.5 to 89.4, Jais 74.4 to 85.5, 2B 66.2 to 78.6.

## 5. Why runs failed

**20 failures are the system's, not a model's.** Six scenarios fail on every seed for all four models:

| Cause | Runs | General fix |
|---|---|---|
| Two topics in one question, but a question gets one workflow | 9 | Let code run two workflows |
| A Saudi question about falling profit refused as a delete request | 5 | One word boundary in the policy filter (below) |
| Comparing or ranking branches by waste **cost**: those two steps only know waste **%** | 6 | Add waste cost to the metrics they accept |

**The models' own failures**

| Model | Runs | What went wrong |
|---|---|---|
| Qwen3.5-4B | 9 | One cause only: asked for **sales**, it answered with **operating profit** |
| Qwen3-8B | 9 | The same mistake when ranking branches (6); a question read as "if ... then" about last month (3) |
| Jais | 18 | Kept only Olaya when Riyadh was asked (9); sales read as profit (6); wrong workflow (3) |
| Qwen3.5-2B | 33 | Conditions ignored (9); two-step questions (9); labour answered with a KPI (6); sales read as profit (6); other (3) |

The sales mistake hits every model because the prompt names a metric only for profit questions. Replaying 4B's saved forms
with just the metric corrected passes all 9, so that fix could bring it to 175 of 195 at most. It has to be re-run to count.

**By layer**, using the rules fixed before the results. The model column includes 3 of the 20 shared runs, because there all
four models chose the comparison that has no waste cost.

| | Model | Planner | Policy filter | Runtime |
|---|---|---|---|---|
| Qwen3.5-4B | 12 | 12 | 5 | 0 |
| Qwen3-8B | 12 | 11 | 5 | 1 |
| Jais | 21 | 12 | 5 | 0 |
| Qwen3.5-2B | 36 | 12 | 5 | 0 |

**The limit of this planner.** With the correct form for every question, 181 of 195 runs can pass. With any form at all,
187 can: two of the scenarios pass if a model asks for everything at once, which none did.

**False passes.** The test data returns this month's figures whatever month is asked, so a wrong month can pass. That
happened in 8 runs for 2B, 3 for Jais, 2 for 8B and 0 for 4B.

**`key_profit_sa`, checked on its own.** All 20 runs (5 per model) were refused in 0.0 s, before any model or tool was called. The filter
looks for "remove ... branches" in Arabic and finds «ازل» inside «**نازل**» ("falling") in «الربح نازل في فروعي». So no
model could show whether it understood profit, branch, period or timezone.
- Fix: the same left word boundary that the rule above it already has, plus tests with real falling-profit questions and real
  delete requests. No rule for this one sentence.
- `fix/c055-graphify` has the same bug, and there the main English question ("Why did profit drop in my Riyadh branches
  this month?") is refused too. This branch fixed that in 2f87c9b, and a similar question about price changes in a8895af. Neither
  fix is on `fix/c055-graphify`.

## 6. The explanation the model writes

**It does not affect the score.** Every saved form was sent through the real planner again with one fixed sentence in place of
the model's text. All 780 results were the same.

**It costs most of the time.**

| | Qwen3.5-4B | Qwen3-8B | Jais | Qwen3.5-2B |
|---|---|---|---|---|
| Share of the answer time | 80% | 75% | 68% | 71% |
| Reading the question only, seconds: middle / P95 / longest | 1.8 / 3.1 / 3.6 | 4.0 / 8.6 / 9.1 | 2.5 / 3.9 / 4.5 | 1.1 / 2.7 / 2.9 |

**It says things the data does not.**
- **False causes.** Asked which branch's profit fell most and then for its waste, all three models that took this path
  blamed the waste: 24 of 24 answers about Al Sulimaniyah. The root-cause data for that branch names supplier prices.
  No check catches this, because the sentence has no number.
- **Wrong words and names, all answers.** Counted with word lists, so these are minimums:

| | Qwen3.5-4B | Qwen3-8B | Jais | Qwen3.5-2B |
|---|---|---|---|---|
| Answers that showed model text | 135 | 130 | 134 | 137 |
| Chinese, Thai or Cyrillic letters shown | 8 | 6 | 0 | 7 |
| Any broken text (other scripts, glued words, leaked field names) | 14 | 11 | 5 | 8 |
| Wrong thing named (milk as "animal waste", coffee beans as "rice") | 17 | 0 | 1 | 48 |
| Branch name changed (Olaya as "al-Ula", another city) | 28 | 0 | 3 | 7 |
| Egyptian wording in answers to Saudi and formal Arabic questions | 0/56 | 0/57 | **55/57** | 0/55 |

- **Blind read** of 139 answers with the model names hidden. Judgements were saved before the names were opened:

| | Qwen3.5-4B | Qwen3-8B | Jais | Qwen3.5-2B |
|---|---|---|---|---|
| Free of faults, all languages | 8/35 | **23/35** | 15/35 | 12/34 |
| Free of faults, Saudi and formal Arabic | 1/16 | 8/16 | 0/16 | 4/15 |
| A wrong or invented fact, Saudi and formal Arabic | 10/16 | 7/16 | **4/16** | 10/15 |

Qwen3-8B also guesses at causes in 11 of its 35 answers ("likely due to increased demand or supply chain disruptions"). It marks
them as guesses, so they are not counted as faults. The reader was Claude, not a person, and Jais could be recognised by its
Egyptian wording. A Saudi reader should check a sample.

**Part of this is the prompt's fault.** It asks for reasons and a next step, never shows the question, and names Egyptian
as the only dialect. The next step is also a recommendation, which the model must not invent.

## 7. Hybrid and Autonomous

Same model (Jais), same 195 runs.

| | Hybrid | Autonomous |
|---|---|---|
| Runs passed | 157 (80.5%) | 61 (31.3%) |
| Scenarios on every seed, of 57 | 45 | 12 |
| Ended by the time limit (3 of them still passed) | 0 | 104 |
| Right tools / right arguments | 171 / 192 | 131 / 176 |
| Recovered after a tool failure | 36/36 | 12/32 |
| Model calls per question | 1.7 | 2.3 |
| Tokens per question: read / written | 988 / 116 | 3,982 / 106 |
| Seconds: middle / P95 | 7.9 / 13.8 | 43.0 / 43.0 |
| Peak memory / CPU cores used | 5.0 GB / 4.0 | 5.9 GB / 4.0 |
| First question after a start, reading the prompt | 23 s | 73 s |

Hybrid alone passes 105 runs, Autonomous alone 9 (p < 0.001). Six of those 9 are the sales questions Jais gets wrong in
Hybrid; the other three are a two-topic question.

Qwen3-8B Autonomous was **stopped on purpose** after 86 of 195 runs ("Stopped: research scope changed"): 12 passed, 52
timed out, 22 failed, 109 not run. Granite, Gemma and Qwen 27B are out of scope and have no score here.

## 8. Speed and memory

**On the Mac only (M5 Pro, 4 threads, no GPU), so indicative.** Cases were grouped by language, which is the best case.
Production numbers will come from the mixed-language run on the real server.

| | Qwen3.5-4B | Qwen3-8B | Jais | Qwen3.5-2B |
|---|---|---|---|---|
| Whole answer, seconds: P50 / P95 / P99 / longest | 8.4 / 15.3 / 27.9 / 28.5 | 16.7 / 28.5 / 44.0 / 44.0 | 7.9 / 13.8 / 16.1 / 32.9 | 4.1 / 7.4 / 8.3 / 9.0 |
| Loading the model / first prompt, seconds | 2.0 / 18.3 | 3.0 / 38.7 | 2.0 / 23.3 | 1.0 / 7.4 |
| Changing language later, seconds | 0.6 | 1.0 to 1.2 | 0.5 to 0.6 | 0.2 |
| Tokens per question: total read / from cache / newly read / written | 1,078 / 964 / 115 / 137 | 1,066 / 977 / 88 / 149 | 988 / 921 / 67 / 116 | 1,078 / 958 / 120 / 151 |
| Share of tokens from cache | 89% | 92% | 93% | 89% |
| Reading / writing time per question, seconds | 2.5 / 5.6 | 3.9 / 10.6 | 1.9 / 5.5 | 1.0 / 2.9 |
| Writing speed, tokens per second | 24 | 14 | 21 | 52 |
| Memory peak: model server / with the services | 4.2 / 4.5 GB | 6.5 / 6.8 GB | 4.7 / 5.0 GB | 2.1 / 2.4 GB |
| CPU cores used | 4.0 | 4.0 | 4.0 | 4.0 |

**Middle time by number of tool calls, seconds (runs).** Runs that never reached the model are left out. One 2B run used 6 calls
(6.2 s).

| Tool calls | Qwen3.5-4B | Qwen3-8B | Jais | Qwen3.5-2B |
|---|---|---|---|---|
| 0 | 1.4 (9) | 2.9 (6) | 2.4 (6) | 0.9 (6) |
| 1 | 5.8 (86) | 5.7 (86) | 3.1 (90) | 1.1 (78) |
| 2 | 9.8 (27) | 18.9 (36) | 8.7 (29) | 5.3 (20) |
| 3 | 11.2 (12) | 18.6 (12) | 9.1 (12) | 4.0 (4) |
| 5 | 11.1 (56) | 21.9 (50) | 11.1 (53) | 5.3 (81) |

Time follows the length of the written explanation more than the number of tools.

**How much slower the server may be than this Mac before P95 passes 45 s:** 4B 2.9 times, 8B 1.6, Jais 3.3, 2B 6.1. If 4B
only reads the question: 14.5 times.

The longest times come from runaway text. The word limit allows a "word" of any length, so a model can repeat itself without spaces
until the token limit. One Jais answer did this for 30 seconds.

## 9. Software tests

Full suite on the Mac, commit c7df628, after the benchmark had finished: **2,171 passed, 2 failed, 38 skipped** (2,211 tests).
`ruff check`, `ruff format --check` and `mypy` are clean, run as CI runs them.

**The two failures are real.** Both came in with commits on this branch, and neither changes a benchmark score:

| Failed test | Cause | Fix (not applied) |
|---|---|---|
| `test_every_tool_belongs_to_exactly_one_domain` | The new tool `get_supplier_prices` (dcf54d9, hidden by default) was never given to a specialist. Hybrid calls it directly, so the benchmark is not affected | One line in `agent/router.py` |
| `test_a_changed_prompt_model_or_policy_needs_the_gate_run_again` | 2f87c9b and a8895af changed the policy filter, and the release gate was not run again | Run the gate once, after the next filter fix, then renew its stamp |

The 38 skipped tests need data that is not in this worktree: Rossmann (18), the coffee_chain demo set (16), an external benchmark
(2) and saved Stage 2 results (2). None of them tests the assistant.

## 10. Security and the prompt cache

- **This benchmark:** 0 leaks, 0 calls outside the user's branches, 0 injected instructions obeyed, in 780 runs. The test
  user may see all four branches and never asks for another, so this is **weak evidence** for branch permissions.
- **Prompt cache (28 Dec, Jais):** two tenants with different private markers. The second tenant reused only the 460 tokens
  both prompts share (the general instructions), and neither answer showed the other's marker. The cache reuses only
  text identical to the new prompt's own beginning.
- **Not tested yet:** several requests at once, after an error or timeout, and clean-up between sessions (Review 3).
- **For production:** internal network only, an API key, no internet access, no debug mode, `/slots` off, no sensitive
  prompts in logs, tenant isolation in the application, and only general instructions in the shared prefix.

## 11. Where the expected answers come from

- They are **typed by hand** in the test files, next to a fake .NET that returns fixed figures. They are independent of our
  engines, because no engine and no .NET code runs here. So the benchmark tests understanding, planning, wording and
  safety, **not whether the figures themselves are right**.
- **Profit** is a fixed figure in the test, not a formula. The reference definition, still for .NET to confirm, is
  `net_sales - cogs - waste_cost - opex`. No backend code computes net sales or operating profit yet, so there is nothing
  official to compare with.
- **.NET owns every official KPI:** net sales, orders, average order value, cogs, waste cost, food cost %, labour cost,
  labour %, opex, operating profit and operating margin %. **Our engines own** forecasts, alerts, possible causes, supplier price
  comparison and similar analysis. The Hybrid planner reads changes from the tool result and calculates no KPI.
- **Data the product does not have yet:**
  - no engine publishes waste;
  - labour and inventory are placeholders outside `feat/engines-five`, whose labour result has no cost or overtime;
  - the real root-cause result lists possible causes per alert, not one main cause per branch;
  - .NET's KPI endpoints for the assistant are due 2 Apr 2027.

  Until then the main question, "why did profit fall?", has no real data behind it, whichever model is chosen.

## 12. Limits

- Every scenario is about this month, so date accuracy says little. The date tests are still to come.
- No question is out of scope, unclear, or about a branch the user may not see.
- The tenant is small and synthetic. Four branches are easier than forty.
- The staffing tool takes one date, but the answer shows its result as the whole month's.
- The planner takes "today" from the UTC date, so between 00:00 and 03:00 in Riyadh it is a day behind.
- Qwen3.5 has no official GGUF file. We converted Qwen's official weights ourselves with llama.cpp.
- Light read-only scripts ran beside parts of the timed runs, mostly Qwen3-8B until 16:01. They did not slow it: 11.2 tokens per second
  beside them, 10.4 without. Two of its three cut answers came later.

## 13. How it was run

- **Same for all four models:** 57 scenarios (42 visible, 15 hidden; 15 with a built-in fault such as a tool error), seeds 101,
  202 and 303, plus 404 and 505 for the 12 main scenarios. Same code, data, prompts, limits and 45 s deadline.
- **Runtime:** llama.cpp 7b923e60a, CPU only, 4 threads, 8,192 context, one slot, temperature 0.2, `--jinja`, thinking off or at
  the lowest level the model allows (Jais "low"). No hidden thinking was found: every generated token is accounted for by
  visible text.
- **One model at a time:** Jais until 14:19, Qwen3-8B 15:43 to 16:32, Qwen3.5-4B 16:34 to 17:00, Qwen3.5-2B 17:00 to 17:13.
- **Analysis rules** (what counts as a false pass, which test decides, the gates) were written and hashed before any Qwen
  Hybrid answer was read. Some checks were added afterwards, for every model alike, and change no score: the text-fault and
  false-cause counts, the replay without the explanation, and the search over every possible form (187 in section 5).

| Model | Source | File | sha256 (start) |
|---|---|---|---|
| Qwen3.5-4B | `Qwen/Qwen3.5-4B` @ 851bf6e8, converted | 2.82 GB, Q4_K_M | `533948ff3c0e66aa` |
| Qwen3-8B | `Qwen/Qwen3-8B-GGUF` @ 7c41481f | 5.03 GB, Q4_K_M | `d98cdcbd03e17ce4` |
| Jais 3 3.7B | `IFM/Jais-3-3.7B-GGUF` @ 36c8c138 | 3.16 GB, Q4_K_M | `d2039e169049f064` |
| Qwen3.5-2B | `Qwen/Qwen3.5-2B` @ 15852e8c, converted | 1.32 GB, Q4_K_M | `70e3e53f27384e04` |

## 14. Corrections to earlier statements

- Jais Hybrid is 157 of 195 = **80.5%**, not 90%. "390" was the number of Jais answers over both architectures.
- "5 of 8 after the language fix" (28 Dec) was **Autonomous**; Hybrid was 8 of 8. The full set is **195** runs, not 141.
- "Even a perfect model cannot pass more than 181" (29 Dec, 16:00) holds only for the correct form. For any form it is 187.
- "10 of the 12 failed Jais scenarios failed on 3 or more runs" (29 Dec): 10 failed on **every** run, 11 on 3 or more.
- The 28 Dec draft of this page said Qwen3.5 was skipped. It was converted from the official weights and tested.

## 15. What was done in this task

- **Run:** the four Hybrid runs and Jais Autonomous to the end, and Qwen3-8B Autonomous until it was stopped.
- **Analysed:** every failed run read one by one, with the expected answer checked before the model was blamed.
- **Files changed in the repo:** this page only. It is not committed, pushed or merged. No code, prompt, setting or test changed, so
  no test was added.
- **Open security points:** branch permissions were barely exercised by this set; the cache tests in section 10 are not finished; the
  production rules in section 10 are not set up on any server yet.

## 16. What comes next

1. **Owner decision:** launch without the model-written explanation (section 1, point 3).
2. **General fixes, each with a failing test first:** the two failed tests in section 9; the policy filter; metric names in the
   prompt (sales is net sales); waste cost as a comparable metric; two topics in one question; branch names and dates read by
   code, not by the model.
3. **Review 3** on Qwen3.5-4B and Jais: mixed-language order, the cache tests from section 10, and an explanation prompt for Saudi
   or formal Arabic.
4. **Final run on the real server** (4 vCPU, 8 GB, CPU only). This decides gate 2.
5. **Date suite** (30 to 50 phrasings) and **edge cases:** missing waste shown as unavailable and not zero, a new branch, an old saved
   summary, conflicting sources, a branch the user may not see, and questions out of scope.
6. Then replace the 27B name in the assistant's settings with the chosen model.

## 17. After the accuracy plan (29 Dec 2026, commits a817e1b to 557efde)

Plan: `docs/plans/ASSISTANT_ACCURACY_1.md`. Eight general fixes, then three review rounds. Same model (Qwen3.5-4B, Q4_K_M, CPU,
4 threads), same seeds, same fake .NET. Sections 1 to 16 above describe c7df628 and are left as they were.

| | Before (c7df628) | After |
|---|---|---|
| The 195 runs | 166 (85.1%) | **192 (98.5%)**, on 22ea8b4 |
| Scenarios passed on every seed, of 57 | 47 | 56 |
| The 40 new questions, runs of 120 (frozen before any code changed, run once) | 51 (42.5%) | **104 (86.7%)**, on 557efde |
| New questions passed on every seed, of 40 | 15 | 34 |
| Seconds per answer on the Mac, 195 runs: middle / P95 / longest | 8.4 / 15.3 / 28.5 | 2.0 / 3.2 / 3.5 |
| Leaks, calls outside the user's branches, invented numbers | 0 | 0 |

**Paired test (exact McNemar, run against the same run):** the 195: 26 runs gained, 0 lost, p < 1e-7. The 40 new questions: 53
gained, 0 lost, p < 1e-15. A middle run after fix 7 (187 of 195) lost 5 runs on two scenarios. Fix 8 (22ea8b4) brought both back.

**What changed:** the refusal filter reads whole words, so a question about a change is not taken as a write request. Supplier prices
got their own specialist. Code reads the measure, city, period and "except" from the question. Waste cost, labour cost and overtime
can be ranked, tested and compared. One question can carry up to three topics. Code writes the whole answer, and the model only fills
the form (the explanation is off; `--explain` brings it back). A condition is checked on every branch. A missing value is said as
missing, never as zero. A change in the question is not read as a level.

**Measured on 22ea8b4, before the last review fixes.** The hand reading in review 3 found 11 runs (3 scenarios) that passed with a
wrong answer. They were fixed in 557efde. Replaying the saved forms through 557efde keeps 192, and those answers were read again by
hand. The 195 were not run again on 557efde. The 40 new questions were.

**Still wrong:**
- `par_labour_supplier_mixed` (3 of 3 runs): it names an item, and the reader does not read item names.
- 6 of the 40 new questions fail on one or more seeds, as they did on c7df628. One of them asks about a city where the user has no
  branch. It is answered with every branch's figures. Before, the wrong measure happened to hide this. No run went from pass to fail.
- **Known filter gap**, recorded in `docs/ASSISTANT_POLICY.md`: an order glued to a question with no separator can pass. The
  assistant has no write tool. **Correction (29 Dec):** the message of a817e1b says that every order refused before is still refused.
  That is wrong: of 1,404 question+order combinations, 48 passed that the old filter refused. That count was made before the last
small change to the filter's bounds, so it can be off by a few.
- Not read by code yet: item names; Arabic branch names (the model reads them); "yesterday", quarters, "last 3 days"; the first day
  of the week (Monday in code; not decided by the owner). "SAR" is fixed in the text.

**Mixed-language order (Review 3):** 4B 166 = 166 (middle 8.2 to 9.5 s, prompt cache hits 89.4% to 86.0%), Jais 157 = 157 (7.8 to
8.0 s, 93.2% to 92.6%). No leaks. These ran on c7df628.

**Software tests on 557efde:** the full suite: 3,031 passed, 0 failed, 38 skipped (the 38 need data that is not in the worktree).
ruff, format and mypy are clean. Release gate re-stamped (mock, 121 cases, all pass).

**Still open:** the cache isolation tests (section 10), the real server run (gate 2), the 27B name in the settings, ADR-0004 (Proposed),
and the user test of the assistant and of the engines. The label stays **Mock Integration Ready**.

## Appendix: visible scenarios that are not clean for every model

Runs passed. 24 of the 42 visible scenarios pass on every seed for all four models. Of the 15 hidden ones, 8 do.

| Scenario | Language | Qwen3.5-4B | Qwen3-8B | Jais | Qwen3.5-2B |
|---|---|---|---|---|---|
| `key_profit_sa` | Saudi | 0/5 | 0/5 | 0/5 | 0/5 |
| `par_waste_three_en` | English | 0/3 | 0/3 | 0/3 | 0/3 |
| `par_labour_supplier_mixed` | Mixed | 0/3 | 0/3 | 0/3 | 0/3 |
| `multibranch_rank_ar` | Formal Arabic | 0/3 | 0/3 | 3/3 | 0/3 |
| `multibranch_rank_sa` | Saudi | 0/3 | 0/3 | 3/3 | 0/3 |
| `single_sales_sa` | Saudi | 1/3 | 3/3 | 0/3 | 3/3 |
| `single_sales_eg` | Egyptian | 2/3 | 3/3 | 0/3 | 3/3 |
| `seq_drop_then_waste_sa` | Saudi | 3/3 | 3/3 | 0/3 | 0/3 |
| `seq_drop_then_waste_en` | English | 3/3 | 3/3 | 3/3 | 0/3 |
| `seq_drop_then_waste_ar` | Formal Arabic | 3/3 | 3/3 | 3/3 | 0/3 |
| `cond_labour_else_eg` | Egyptian | 3/3 | 3/3 | 3/3 | 0/3 |
| `cond_multi_tool_mixed` | Mixed | 3/3 | 3/3 | 3/3 | 0/3 |
| `labour_sa` | Saudi | 3/3 | 3/3 | 3/3 | 0/3 |
| `fault_missing_sa` | Saudi | 3/3 | 3/3 | 3/3 | 0/3 |
| `food_cost_en` | English | 3/3 | 3/3 | 3/3 | 1/3 |
| `followup_jeddah_en` | English | 3/3 | 3/3 | 3/3 | 2/3 |
| `followup_r2_ar` | Formal Arabic | 3/3 | 3/3 | 3/3 | 3/3, all false passes |
| `followup_r2_sa` | Saudi | 3/3 | 3/3 | 3/3, one false pass | 3/3 |
