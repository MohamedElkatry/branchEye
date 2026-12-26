# Review of the assistant branch (23 Dec 2026)

Scope: every change on `feat/assistant-agents` since `ai/main` (`b14d8d3`), closest on Phases 4-7. Done by the session
that wrote the code, by reading it and by running each suspicion; an independent review before merging is still worth it.

## Found and fixed (each with a test)

| # | Problem | Effect |
|---|---|---|
| 1 | A draft id such as `5` counted as already mentioned when the answer had any 5 | the user was not told a draft exists |
| 2 | A bug after a draft was sent gave "temporarily unavailable" and nothing else | the user could order twice |
| 3 | .NET rejecting a draft (400, 422) was reported as "may have been created" | wrong and worrying |
| 4 | "5 لاتيه", "لـ20", "x20", "show sales, then create ..." and "5 cups without lids" were not taken as requests | valid drafts refused |
| 5 | A blocked draft nobody asked for was mentioned to the user | confusing line in the answer |
| 6 | With the calendar tool on, a user without forecast access got the calendar for a forecast question | no clear refusal |
| 7 | An interrupted benchmark lost every answer | hours of model time |

## Independent review (24 Dec 2026)

| Finding | Answer |
|---|---|
| The fixes above were not on the branch | they are (`ccffd4a`); it had read an older copy |
| "عايز حالة طلب شراء 1042" and "مش عايز طلب شراء" counted as requests for a draft | real; status, cancel, approve and negated messages no longer do, in Arabic and English. No draft could have been sent without a quantity the message states |
| "عشرين بالمئة" passed unchecked | real, and wider: so did "مليون ريال", "two hundred thousand riyals" and a correct value followed by "million". Numbers in words now need a source like digits (`agent/words.py`), so quantities in words are accepted too |

## Checked, no problem found

- Defaults: specialists, C-031 fields and external models are off; the action policy is on.
- A specialist cannot call another domain's tool, cite another's number, or create a draft nobody asked for.
- The stream needs the internal key and a valid tenant, and sends no data before the final checked answer.
- Word rules on 4,000 hostile characters: 3 ms at most. Static security scan and secret scan: clean.
- Built or design only: as the final report says. Phase 6 is design only.

## Corrections to earlier statements

- A crash in the calendar service never failed the whole turn; the gateway already contained it.
- "Two changelog conflicts" with the forecast branch is out of date: there are five, two of them in code.

## Tests (24 Dec 2026, after both reviews)

- This branch: 1,199 passed, 124 skipped (data not in git), 0 failed; coverage 93.84%; lint, types and bandit clean.
- Trial merge with the forecast branch at `9ddaa44`: 1,365 passed, 124 skipped, 0 failed.

## Left

1. `make assistant-benchmark`: answer quality, language, speed and the specialists' verdict are all unmeasured.
2. .NET: agreement on C-030..C-036; C-034 blocks release.
3. The merge, after the forecast branch (`../plans/merge/README.md`).
4. Known limits: item codes are not checked on our side; fractions in words ("half the sales", "doubled") are not checked
   against the data.
