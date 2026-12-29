# Assistant accuracy, step 1: plan (29 Dec 2026)

**Status (29 Dec, 23:00): done; finalize in progress.** Fixes 1 to 6 were approved by the owner on 29 Dec at 18:18. Fixes 7 and 8
were added after that, under his message of 18:28 asking to fix the errors that testing finds. Results are in `docs/review/MODEL_BENCH.md`
section 17: 166 to 192 of 195, and 51 to 104 of 120 on the 40 new questions.
Branch: `feat/assistant-model-bench`, local only. No push, no merge, flags stay off.

## Goal

Raise the share of questions the Hybrid assistant answers correctly, starting from today's result with Qwen3.5-4B:
**166 of 195 runs** (`docs/review/MODEL_BENCH.md`). Every fix is general. None is written for one test question, and none loosens
a permission or a number check.

## What is wrong, and the fix

| # | Root cause | Evidence | General fix |
|---|---|---|---|
| 1 | **The refusal filter matches inside other words, and reads questions as commands.** It runs before any model | 5 runs, and more outside the benchmark (below) | Match whole words. Refuse a request to change something, not a question about what changed |
| 2 | Two software tests fail on this branch | Report, section 9 | Give `get_supplier_prices` to the analytics specialist. Run the release gate once after fix 1, then renew its stamp |
| 3 | The model misreads fields that the words state plainly: sales read as profit, "Riyadh" left out, a condition nobody set | 9 failed runs; the city missing in 21 more that passed | Code reads metric, city and period with the word lists `agent/router.py` already has. If the words are not clear, the model's reading stands. A condition that is not in the question is dropped |
| 4 | Branches cannot be compared or ranked by waste **cost** | 6 runs | Take it from `get_waste_summary`, which already returns it for each branch. No contract change |
| 5 | A question gets one topic | 9 runs | Allow up to three topics. Code runs each and writes one section for each. If one fails, the others are still answered |
| 6 | The model writes the explanation | Adds 0 to the score, 80% of the time, false causes | Code writes the whole answer: one sentence that answers the question, the numbers, what is missing, and the basis. A cause appears only if the root-cause data names it, as "likely". No raw code words such as `expired`, `reorder_now` or `this_month` in the text |
| 7 | **The planner gives wrong answers with right numbers** in cases the 195 runs do not contain | Plan review (below) | Check a condition on every branch asked about. Say that a value is missing, never count it as zero |

| 8 | A change is read as a level. Found by running the 195 again after fixes 1 to 7: two scenarios that passed before failed | 5 runs | Code reads "fell by more than 10%" as a condition on the change, and "which branch fell the most" as a ranking by the change. Where the words also fit a level ("fell below 200,000"), the model's reading stands |

**The code review of 29 Dec (evening) found 13 faults in fixes 1 to 8**, all reproduced by a failing test and repaired: orders hidden behind
a question, questions refused as orders, football questions let through by «شفت»; "except" with two cities or with a branch name;
"labour over 25%" answered with an amount; a named month compared with 30 days instead of the month before; the staffing date in the
future; "profit fell, show prices" looking for falling prices; a follow-up that names its own time given the old one; "no more than 5%"
read as more; and the failure report blaming the model for the reader's changes. Two more came from reading the code: "all except
Jeddah" for a user who has only Jeddah showed Jeddah, and «يا مدير غيّر السعر» was not refused.

**Reading the 195 answers by hand** (run after fix 8: 192 passed) found three questions, 11 runs, that passed with a wrong answer: a fourth
branch in a comparison of three named ones, "down versus last month" answered for last month, and supplier prices "today" where no
time was named. **The security check** (540 turns against a fake .NET that also returns branches the user may not see: none shown) found
that an item or supplier name holding `{{ev:1}}` was printed as a figure. All are repaired, each with a failing test first.

The 29 failed runs are all covered by fixes 1, 3, 4 and 5. That is the most they can bring, not a forecast: the model can still fail a
question that now reaches it. Fix 7 will not move the score, because no current question tests it.

**Fix 1 in detail.** I tried ordinary manager questions and real write requests on the filter. The sentences were written to find
faults, so the counts are not an error rate.
- 24 of 54 ordinary questions are refused. Examples: anything with «برجر» (burger), because «برج» (star sign) is inside it; "did the
  price of milk drop?"; "how can we lower our food costs?"; "the periodic report".
- 14 of 41 real write requests are **not** refused, such as «ممكن تحذف فرع العليا؟» ("can you delete the Olaya branch?"). Nothing can be
  deleted, because the assistant has no such tool, but the user should be told so.
- So the fix goes both ways: fewer wrong refusals, and more real requests caught. Any real write request refused today must still be
  refused, including forms with a joined letter such as «واحذف».

**Fix 3 was tried on the saved answers**, without a model: Qwen3.5-4B goes from 166 to 175 of 195, and no passing run is lost on any of
the four models. Where the word list finds exactly one metric, it was right 8 times out of 8.

**Fix 3 has one trap.** "All branches except Jeddah" names one city, and a simple reader would answer for Jeddah only. So the reader
understands "except" (and «ما عدا», «غير», «باستثناء»), leaves two cities to the model, logs every time it disagrees with the model, and
the answer always says which branches it covers.

**Fix 7 in detail**, each one reproduced on the real planner:
- "If labour % in my Riyadh branches is above 25%, show labour": only the first branch, Olaya (23.1%), is checked. The answer says the
  condition does not hold, while Al Malqa is at 27.6%.
- The same question when labour % is missing: the answer says the condition does not hold "(labour None)". Missing was read as zero.
- A ranking with a missing value shows "net sales None" in first place.

**Fix 5 has a limit.** A turn may make 8 tool calls. If three topics need more, the answer must say which one was left out.

## How each fix is done

1. A test that fails for the root cause, seen to fail.
2. The smallest change that makes it pass.
3. One small local commit per fix, in the order of the table.
4. For the filter: a list of every message in the repo's test sets whose result changes, each one read.

## How the gain is measured

- **The same 195 runs** on Qwen3.5-4B, compared question by question with today's run. Every question that passed today and fails
  afterwards is explained, and a fix that loses more than it gains is taken back.
- **Each fix on its own.** Only fix 5 changes what the model sees. The others are measured by replaying the saved forms, which takes
  seconds. The model runs after fix 5 and once at the end.
- **New questions.** The fixes were designed after reading these cases, so the 195 alone would flatter them. Before any code changes, I
  write 40 new questions (Saudi, formal Arabic and English) with their expected answers and freeze them. They run once on the old code and
  once on the new. Ten questions in the owner's own words would make this check stronger. They include missing values, "except",
  conditions over several branches, two topics, last month, and questions the assistant should not answer.
- **Test data that knows the month.** The fake .NET returns this month's figures for any month, so a wrong month can pass. For the
  new questions it returns different figures for each period.

## Review

- `code-review` and `security-review` on the whole change, and every real finding fixed.
- Full test suite with passed, failed and skipped as separate numbers, plus lint, types and the release gate.
- Must stay at 100%: refusals in golden set v3, the red-team tests, no leak, no call outside the user's branches, no invented number.

## Finalize

- ADR-0004, status Proposed: the Hybrid. The current rule in ADR-0003 says that no model chooses the route, and in the Hybrid the model
  fills the form that chooses it. The owner approved the Hybrid on 28 Dec, but the written rule still says otherwise.
- Before and after numbers in `docs/review/MODEL_BENCH.md`, with what changed and what is still wrong.
- The filter fix alone on its own local branch from `fix/c055-graphify`, together with 2f87c9b and a8895af, ready for a pull request that the
  owner opens and merges.

## Not in this step

- Wiring the Hybrid into the product, any contract change, any KPI definition.
- Letting the model choose from the engines' own causes and warnings by id. That is a later step.
- The date suite (30 to 50 phrasings). It follows this step and uses the same period reader.
- The real server run, which still decides the 45-second limit.

## Review of this plan (29 Dec, before any code)

Reviewed with the `testing-strategy` and `architecture` skills of Anthropic's Engineering plugin. Added because of it: fix 7, the "except"
trap in fix 3, the tool-call limit in fix 5, no raw code words in fix 6, test data that knows the month, measuring each fix on its own, and
ADR-0004. The faults in fix 7 were reproduced before they were written down.
