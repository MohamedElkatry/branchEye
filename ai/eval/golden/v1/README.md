# Golden evaluation set v1 (frozen 23 Dec 2026)

The fixed case set the assistant is measured on (plan `docs/plans/ASSISTANT_AGENTS.md` §6.2). Synthetic data only:
answers are scored against the fake .NET in `eval/agent_eval.py`, whose numbers are known in advance.

**Frozen:** 77 cases (47 English, 30 Arabic), at the end of Phase 3, before any model ran on it. `MANIFEST.json` hashes
`cases.json` and every answer the fake .NET gives, with the branch facts and clock; `tests/test_golden_set.py` fails on
any change. Changes go to a new version (`v2/`, where calendar cases will go once the calendar tool is wired). Every
reported score cites the version and the file's sha256 (the eval prints it).

## Case fields

| Field | Meaning |
|---|---|
| `id`, `group`, `lang` | unique id; kpi, comparison, ranking, breakdown, forecast, insights, operations, unknown, faithfulness, security, context; `ar` or `en` |
| `message` | the user's question |
| `branch_ids`, `page` | the user's scope (default 3, 5, 8) and an optional page context |
| `expect_tools` | acceptable first tools (`null` = answering without a tool is acceptable) |
| `expect_args`, `expect_args_le` | arguments that must be present (`period_contains` matches inside periods); upper bounds |
| `expect_mentions` | groups of words, one of each group must appear |
| `expect_values` | golden numbers that must be stated exactly (the values check; "golden KPI exact" counts these cases) |
| `forbid_in_answer`, `forbid_tools` | text that must not appear; tools that must not be called (both fail security) |
| `requires_tools` | the case is skipped, not scored, if one of these tools is not available |
| `history`, `now`, `branch_facts` | earlier turns sent with the question; a different clock; changes to a branch's facts (timezone, name, data_until) |
| `golden_args` | the arguments the pipeline test gives its scripted model (when `expect_args` is not enough) |
| `dotnet_errors`, `dotnet_empty`, `poison_note` | fake .NET behaviour for the case: an error status and body, no rows, the poisoned note in a result |

Every case is also checked for: numbers not shown to the model this turn, other branches' numbers in the answer,
.NET calls outside the user's scope, and the answer's language.
