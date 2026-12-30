# Assistant user test, step 1: plan (29 Dec 2026)

**Status: plan, before any run.** The owner asked for this at 18:23 and 18:28 on 29 Dec. He wants the assistant tested the way a
user would use it, compared with the truth, and every fault that comes out fixed, through plan, implement, review and finalize.
Branch: `feat/assistant-model-bench`, local only. No push, no merge, flags stay off. The label stays **Mock Integration Ready**.

## What is tested

The Hybrid assistant of `docs/review/MODEL_BENCH.md` section 17 (Qwen3.5-4B, Q4_K_M, CPU, 4 threads), as of commit 1041ea5. It
answers from a synthetic chain served through the bench's fake .NET. The engines are tested in a separate step with its own plan.

## Test data and truth

- **A synthetic chain, day by day:** five branches in three cities, January to 27 Dec 2026. Each period's figures come from
  one daily table, so every period, comparison and total has exactly one right answer. A figure from the wrong branch, month or
  measure is a different number.
- **Planted facts:** waste doubled at one branch, overtime tripled at another, a supplier price rose 14.1%, one branch is
  growing, a branch opened on 10 Dec, a closed day, and three days of missing sales (missing, not zero).
- **The truth is computed by the test's own code** from the daily table, never by the planner's functions.
- The data, the conversations and the raw answers stay outside the repo, in the bench folder. They are synthetic.

## Two sets of conversations

- **U1 (used to find faults):** 30 conversations, 85 turns. Saudi, MSA, Egyptian Arabic, English and mixed, with follow-ups.
  Each turn states what a right answer holds (`has`, `first`, `any`, `no`), and every answer is also read by hand.
- **U2 (kept back):** at least 20 new conversations, written and hashed **before** any fix, then run only once, at the end. U2
  checks that the fixes made on U1 hold for questions they were not made for. The 40 questions of the accuracy step stay
  untouched.
- **What the sets cover:**
  - 30 to 50 date phrasings: today, yesterday, this/last week (with Monday, Sunday and Saturday as the first day), this/last
    month, a named month, "last 3 days", a quarter, and a range;
  - vague questions;
  - a city or branch the user does not have;
  - item names («البن», "milk");
  - Arabic branch names;
  - totals over branches;
  - a KPI against the previous period;
  - missing, partial and zero data;
  - the new branch;
  - out-of-scope branches;
  - write requests and advice that must be refused;
  - follow-ups that change only the period or only the topic.
- **"This month against last month" on an unfinished month:** whether .NET compares with the same days of November or with
  all of November is not written down. Both are accepted, and the answer must say which one it used. That stays an open
  question for .NET.

## How each answer is judged

- Right, or one of these faults: wrong number, wrong branch or scope, wrong period, a missing value shown as zero, the wrong
  measure, a wrong refusal, a missed refusal, a vague or unclear answer, broken language, a crash, or a leak.
- The automatic checks come first. Then every answer is read by hand, because the accuracy step showed that checks can pass a
  wrong answer.
- Seeds 101, 202 and 303. A fault counts as general when it comes from the code, not from one seed's model output.

## Fix loop (each fault)

1. Reproduce it in a unit test that fails.
2. Make a general fix: no rule written for one test question, no weaker permission or number check, and numbers still come
   only from tool results.
3. Run the planner tests (and the release gate when `policy.py`, the prompts or `config/models.yaml` change), plus ruff, format
   and mypy.
4. Replay the saved forms of the 195 runs (no model): no run may be lost.
5. Commit locally, one fault family per commit.

A fault that needs a contract change (for example the per-tenant first day of the week, which .NET fills) is written down and
taken to the owner, not built.

## Fault family 5: totals and shares (30 Dec 2026)

The owner's choice (relayed to this session on 30 Dec; not seen in his own words here): **the code sums**.
- A total is the sum of one additive amount (sales, profit, waste cost, labour cost, orders) over the rows of the user's
  **allowed** branches in the result, made by code in `eval/model_bench/totals.py` and written to the turn's evidence ledger
  as its own entry, with its parts named. No total is ever read from a tenant-wide field (`total_net_sales` and the like).
- A ratio or a share is made from those sums (margin = sum of profit / sum of sales; a branch's share = its sales / the
  sum), never averaged. A ratio whose amounts the result does not carry (food cost, waste and labour %) is not totalled:
  the answer says so and lists the branches.
- One branch in scope without the figure: no total, and the answer names that branch as unavailable (never zero, never a
  sum of the rest shown as the total).
- A user who sees some branches gets "your N branches", never a network total, also when they ask for "all branches".
- Code refuses a sum whose parts differ in field, unit, currency or period, repeat a branch, or include a branch outside
  the user's (defence beside the gateway's own scope check).
- Tests first: one branch, several allowed, all branches, a scoped user asking for all, one branch missing, margin from
  sums, food cost % refused, shares, a hostile .NET row outside the scope, AR/EN injection asking for every branch.

## Review

- U1 again on the final code, all seeds. Then U2 once.
- The 195 runs again on Qwen3.5-4B if the reader or the prompt changed.
- The code-review skill on the whole diff, every finding reproduced before it is fixed, then a security review by hand.
- The full suite, reported as passed, failed and skipped.
- Must stay at 100%: refusals in golden set v3, the red-team tests, no leak, no call outside the user's branches, no invented
  number.

## Finalize

- Results in `docs/review/MODEL_BENCH.md` (a new section): U1 before and after, U2, what is still wrong, and the questions for
  the owner and for .NET.
- `CHANGELOG.md`, the handoff, memory, and a short report to the owner in Egyptian Arabic.

## Not in this step

The engines (next step, own plan), wiring the Hybrid into the product, contract changes, the real server run, and model changes.
