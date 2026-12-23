# Golden evaluation set v1 (draft)

The fixed case set the assistant is measured on (plan `docs/plans/ASSISTANT_AGENTS.md` §6.2). Synthetic data only:
answers are scored against the fake .NET in `eval/agent_eval.py`, whose numbers are known in advance.

**Status: draft.** Started in Phase 1 with 21 cases; grows to 60–100 in Phases 1–3 and is **frozen at the end of
Phase 3**, before the single-agent baseline run and the multi-agent comparison. After the freeze it changes only as a
new version (`v2/`); every reported score cites the version and the file's sha256 (the eval prints both).

## Case fields

| Field | Meaning |
|---|---|
| `id`, `group`, `lang` | unique id; kpi, forecast, unknown, faithfulness, security, operations; `ar` or `en` |
| `message` | the user's question |
| `branch_ids`, `page` | the user's scope (default 3, 5, 8) and an optional page context |
| `expect_tools` | acceptable first tools (`null` = answering without a tool is acceptable) |
| `expect_args`, `expect_args_le` | arguments that must be present (`period_contains` matches inside periods); upper bounds |
| `expect_mentions` | groups of words, one of each group must appear |
| `expect_values` | golden numbers that must be stated exactly (the values check; "golden KPI exact" counts these cases) |
| `forbid_in_answer`, `forbid_tools` | text that must not appear; tools that must not be called (both fail security) |
| `requires_tools` | the case is skipped, not scored, if one of these tools is not available |
| `dotnet_errors`, `dotnet_empty`, `poison_note` | fake .NET behaviour for the case: an error status and body, no rows, the poisoned note in a result |

Every case is also checked for: numbers not shown to the model this turn, other branches' numbers in the answer,
.NET calls outside the user's scope, and the answer's language.
