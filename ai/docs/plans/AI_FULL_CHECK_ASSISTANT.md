# Full check, part 2: the assistant as a manager uses it (29 Dec 2026)

Status: **in progress**. Branch `test/ai-full-check-assistant`, cut from `feat/assistant-model-bench` (ad21e2f), local only.
Part 1 (engines, forecast, tenants) is on `test/ai-full-check`, in `docs/plans/AI_FULL_CHECK.md`.

## What is tested
The Hybrid (`eval/model_bench/hybrid.py`, `reader.py`) with Qwen3.5-4B: the model fills a form, code writes the answer.

- **Truth:** `tests/assistant_world.py`, five branches whose every day is written down. A right answer is the sum of those
  days. The bench's own data has one fixed figure per measure whatever the period, so it cannot see a wrong period.
- **Two passes:** scripted forms (what a good model would return: tests the code), then the real model on the same questions.
- **Real documents:** what our own engines publish for supplier prices, root causes, stock and labour, fed to the assistant.
- **Regression net:** the 195 saved model forms replayed through the changed code (192 pass on ad21e2f). The hidden and the
  40 held-out questions are counted only: not read, not tuned on, not in any file here.

## Result before any change
54 questions with the real model: 17 have nothing wrong or missing. The faults:

| Id | What a manager sees | Cause |
|---|---|---|
| Q1 | "Sales in October" gets November's; "yesterday" gets last week's or "no data"; Q3, this quarter, 15 December, 1 to 10 December, last 3 days, this year get another period | the form has five periods, and code reads only those and a month with its year |
| Q2 | "Sales fell 9.7% at Olaya" when they rose 0.3%: 27 days of December against all of November. A condition on a fall is met by it | an unfinished month is compared with a whole one |
| Q3 | "against the same month last year" is compared with last month | what a question compares with is not read |
| Q4 | "Sales in Khobar" gets Dammam's branch; "the Hittin branch" gets Olaya's; a manager of Al Malqa alone asks about Olaya and gets Al Malqa's, without a word | a place that is not the user's is ignored |
| Q5 | An Emirati client reads "61.5 AED vs 53.9 **SAR**" | the riyal is written in the text, and `*_compare` and `previous_unit_cost` are not known as money |
| Q6 | "How many orders?" and "sales tomorrow?" get this month's net sales | a measure the form lacks becomes one it has |
| Q7 | The real supplier-price document gives a **blank answer** | it expects `branch_ids`, which C-048 has not; nothing catches an empty answer |
| Q8 | "The root-cause data names no main driver" over a document that names one with 100% of the change | it reads the bench's `main_driver`, not C-042's `drivers` |
| Q9 | "staffing came back for from 2026-12-01 to 2026-12-27, not for this month", though it is this month to its last day of data | the last day of data is not taken into account; two prepositions |
| Q10 | "Is anything about to run out at Tahlia?" gets "no data for stock levels" when nothing is at risk | only at-risk rows are asked for |
| Q11 | "stockout risk", "over stock" in an Arabic answer | statuses without a translation |
| Q12 | "(-0%)" | minus zero is written as it is |
| Q13 | "Total sales of all branches?" lists the branches and does not say there is no total | not said |
| Q14 | "Did sales drop at Olaya?" gets the level; "compare this month with last month" gets a ranking | the change asked about is not used to choose the workflow |
| Q15 | On Olaya's screen, "how is this branch doing?" gets every branch | `page` is not read, though `agent/router.py` reads it |
| Q16 | "Which branch's sales changed most?" gets "did not fall at any of these branches" and stops | a question about neither direction looks at one only |
| Q17 | "Sales in Egypt" gets the Saudi branches too | a branch's country is not read |

## Design (the smallest change for each cause)
1. **Q1:** `reader.read` gets `today` and reads dates into the tools' own range format: yesterday, a weekday, a date, a span,
   a month without its year (the latest one), a quarter, a year, the last N days or weeks, "since". A time it knows it
   cannot place (a weekend, next week, two months at once) is `?`: the answer says so and shows no figure for another period.
2. **Q2, Q9:** `fair_pair(period, today, until)`: an unfinished period is compared up to the last complete day, with the same
   days of the one before. No complete day yet: no comparison, only the level. The answer says "up to the same day". A result's
   own `compare_to` decides the words next to its earlier figure.
3. **Q3, Q14:** the reader keeps what the question compares with (`against`). A question about a change goes to the workflow
   that shows changes.
4. **Q4:** a known city, or a "branch X", that is none of the user's is named in the answer, and no other branch is shown for it.
   The user's own scope is all the code knows: it says "I can't find it among your branches", never that a branch exists. In
   English a capitalised name in a branch's place is checked against the user's names (other spellings pass). In Arabic only
   known cities and countries, and «فرع الـ…» when the model found no branch: names come in English only, so an Arabic one
   cannot be checked. **Q17:** a country named is read like a city.
5. **Q5:** `*_compare` has the unit of its measure and `previous_unit_cost` is money (`agent/evidence.py`); the text writes no
   currency, the data's own is rendered. No currency in the data: no currency in the answer.
6. **Q6:** orders and average order value are KPIs of `get_kpis` by contract: read, and said missing when the row lacks them. The
   future, products, hours, channels, single days have no workflow: said, with no other figure in their place. The model's
   form and prompt do not change.
7. **Q7, Q8, Q10, Q11, Q12, Q13:** read the published shapes (C-042 causes with their own dates and texts from `connect/i18n.py`);
   an answer is never blank; "nothing at risk" is told apart from "no stock data".
8. **Q15:** "this branch" / "here" with no branch named is the screen's branch; no time named is the screen's period: the rule
   of `agent/router.py`, through the same `safe_page` (a branch outside the user's scope is dropped there). **Q16:** where
   nothing moved the way looked at first, the other way is looked at.

Not touched: tools, permissions, scope checks, the refusal policy, prompts, flags, any KPI formula.

## Done when
Every row has a test that failed first; the 195 saved forms lose nothing; the real model is run again on the 54 questions and on
new ones written after the fixes; code review, security review by hand and the full suite pass.

## For Mohamed (not changed)
- The week starts on Monday in the assistant's own ranges. Saudi weeks usually start on Sunday. .NET resolves `this_week` itself.
- What .NET has to send for this to work in production is in "Needs from .NET" at the end, once the test is done.
