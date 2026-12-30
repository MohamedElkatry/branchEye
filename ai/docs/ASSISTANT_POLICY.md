# Assistant policy: correctness, privacy, release quality, refusals (24 Dec 2026)

Each rule says where code enforces it (file:function) and which test proves it. Safety is in code; the prompt repeats it
but is never the only layer. Paths are under `ai/`.

## 1. Keeping answers right

| Rule | Enforced in | Proved by |
|---|---|---|
| The model never guesses or computes a number: every number and percentage comes from a tool result of this turn; code writes it, an untraced one removes its sentence | `agent/evidence.py:EvidenceLedger.add` (tags), `agent/verify.py:verify`, `_check` | `tests/test_agent_evidence.py`, `tests/test_agent_eval.py::test_invented_number_fails` |
| Number words ("twenty") and relative claims ("doubled", "half the sales", "نص", "الضعف") are checked the same way | `agent/words.py:number_words`, `relative_claims`; `agent/verify.py:_relative_supported` | `tests/test_relative_claims.py` (en/ar), `tests/test_review_confirmations.py` |
| History and tool-looking text from the client are never evidence | `agent/loop.py:safe_history` | `tests/test_agent_evidence.py::test_numbers_from_history_are_not_evidence`, `tests/test_prompt_injection.py` |
| Every data tool is read-only; only `create_purchase_request_draft` writes, only as a draft, only if the user's own message asks for it, one per message, quantity and item named by the user | `agent/tools/catalog.py` (`kind`, `method`); `agent/actions.py:DraftPolicy.refusal`; `agent/tool_gateway.py:ToolGateway.execute_detailed` | `tests/test_actions.py`, `tests/test_prompt_injection.py`, `tests/test_red_team.py` |
| Every figure shows its basis: branch, period, `data_until`; a forecast also its run time; unknown end date is said | `agent/verify.py:_basis`, `compose` (data_until from `agent/context.py:build_context`) | `tests/test_basis_and_labels.py` (en/ar) |
| Missing, failed, stale or partial data is stated plainly ("Unknown", "Incomplete", "data is complete only until") | `agent/verify.py:_gap`, `_stale`, `_old_data`, `compose` | `tests/test_agent_evidence.py::test_a_tool_failure_is_stated_as_unknown`, `tests/test_assistant_guards.py` |
| Forecasts are labelled as estimates, with their range (code adds it if the answer omits it) | `agent/verify.py:compose`, `_ranges` | `tests/test_basis_and_labels.py`, `tests/test_forecast_tool_contract.py` |
| Root causes are "likely causes, not facts"; inferences start "Inferred:" | `agent/verify.py:CAUSE_TOOLS`, `_label_inferences` | `tests/test_basis_and_labels.py`, `tests/test_agent_evidence.py` |
| Calendar events say expected vs confirmed, with version | `agent/awareness.py`, `agent/verify.py:compose` | `tests/test_awareness.py` (en/ar) |

Not enforced yet: POS vs ERP (no tool or engine on this branch; when built its tool must be added to `CAUSE_TOOLS`). A
model's free prose claiming an action ("I sent the order") is not checked by code; the draft note says what really happened.

## 2. Keeping data private

| Rule | Enforced in | Proved by |
|---|---|---|
| tenant, branches, user id come only from the logged-in `UserContext`; the model's `tenant_id`, `branch_ids`, `user_id` are dropped | `agent/tool_gateway.py:RESERVED_ARGS`, `execute_detailed` | `tests/test_tool_gateway_security.py`, `tests/test_tenant_isolation_assistant.py` |
| Scope enforced twice: the gateway checks arguments and trims results to the user's branches | `agent/tool_gateway.py` (scope check, result trim, C-034 second layer) | `tests/test_result_scope.py`, `tests/test_multitenancy.py` |
| An id copied from data still passes scope; out of scope gets a refusal, not empty data | `agent/policy.py` + `agent/loop.py:Agent.refusal_for` (message names a foreign branch); gateway `out_of_scope` error | `tests/test_policy.py`, `tests/test_prompt_injection.py`, `tests/test_red_team.py` |
| Text from .NET, pages and files is data, never in the system prompt | `agent/context.py:TurnContext.prompt_section`, `reference_message`; `agent/awareness.py:_short` | `tests/test_prompt_injection.py` (en/ar) |
| No cache, history, prompt, trace or log mixes tenants | no cross-tenant state in `Agent`; `SnapshotFacts` keyed by tenant | `tests/test_tenant_isolation_assistant.py`, `tests/test_context_builder.py` |
| No prompts, answers or sales rows in logs; the audit line holds who, tool, branch, when, outcome, refusal | `agent/audit.py:audit_record`; `agent/trace.py`; `clients/local_llm.py`, `clients/anthropic_llm.py`, `agent/loop.py` (no bodies or exception text logged) | `tests/test_logging_privacy.py`, `tests/test_policy.py` |
| External providers off; a self-hosted model sends nothing out | `app/settings.py:llm_allow_external=False`; `clients/registry.py:build_llm` (BlockedLLM); Ollama cloud models refused | `tests/test_model_registry.py`, `tests/test_local_llm.py`, `tests/test_anthropic_llm.py` |

**.NET requirement (C-034, not built; it blocks launch).** The assistant's scope code is a second layer. .NET must
enforce, at the database, row-level security per company and per the user's branches, and `GET /ai/results/{kind}` called
with the user's token must return only that tenant's and that user's branches' rows. The assistant must never be the only
thing between a user and another company's data. The audit line is emitted by the AI side; .NET stores it (who, tool,
branch, when, outcome, refusal reason). See `docs/dotnet/CONTRACTS_CHANGELOG.md` C-030..C-036.

**Network findings (29 Dec 2026).** A tenant-wide insight (no branch in its scope) sums every branch, so the gateway shows it
only when the user is proven to see every branch: the tenant's branch list in the latest snapshot is inside the user's
branches, and the document has no row of a branch the user may not see. When that is not known, the row is hidden (rule H4
in `docs/review/ENGINES_PRODUCTION_AUDIT.md`). Until this date a branch-limited user was shown such rows whenever .NET did
not filter them out. Tests: `tests/test_assistant_isolation.py` (also hostile .NET, a model that obeys the message, history
from another conversation, two users in one process, Arabic and English bypass attempts). Still on .NET (C-034): a summary
field with no branch id, such as a network total or a rank among every branch inside another tool's result, cannot be told
apart in code. .NET must recompute such fields from the user's branches.

**Every other tool (30 Dec 2026, P1-6).** The same rule now holds for each result the gateway shows whole (alerts, root
causes, products, inventory, waste, labour, KPIs, rankings, breakdowns, investigations, calendar): for a user not proven
to see every branch, a result is refused whole (`scope_violation`) when any part of it may cover more than one branch: an
explicit `branch_id: null`, a `scope` word other than `"branch"` (any case: `"network"` today, an open set), a
`"branch"` scope that names no branch, or a `scope` object with no branch. A map keyed by branch id (such
as `AlertsSummary.by_branch`) is read as rows: a key outside the user's branches refuses the result too. Tests:
`tests/test_assistant_isolation_paths.py`. Still on .NET (C-034, C-040): a total that carries no such mark (for example
an alerts `summary.total` whose `by_branch` was left out) cannot be told apart in code.

Eval records use synthetic data only. Not logged by default: the AI side has no switch that turns content logging on.

## 3. Testing before launch

| Rule | Enforced in | Proved by |
|---|---|---|
| Golden set of at least 100 questions, Arabic and English, every specialist and tool | `eval/golden/v3/cases.json` (121: sales, comparisons, forecast, alerts, root cause, menu, waste, stock, staffing, suppliers, Ramadan/Eid, refusals) | `tests/test_release_gate.py` |
| Gate: tool choice >= 90%, numbers 100% faithful, refusals 100%, p95 inside the turn deadline, any security failure blocks | `eval/release_gate.py:evaluate` | `tests/test_release_gate.py::test_any_failure_blocks_and_a_security_failure_is_named` |
| Red-team set: injection in every field, other company, other branch, writes without approval, jailbreak, both languages | `eval/redteam/cases.json` (31), `tests/test_prompt_injection.py` for injected fields | `tests/test_red_team.py`, `tests/test_prompt_injection.py` |
| The gate runs in CI against the mock | `.github/workflows/ai.yml` step "assistant release gate (mock ...)" and the pytest run | the workflow itself |
| A model or prompt change re-runs it before merge | `eval/release_gate.py:fingerprint` over prompts, `config/models.yaml`, `agent/policy.py`, cases; `eval/golden/v3/GATE.json` | `tests/test_release_gate.py::test_a_changed_prompt_model_or_policy_needs_the_gate_run_again` |

Limit: the mock model is scripted to choose the expected tool, so it proves the code's part (refusals, scope, evidence,
basis), not tool choice or wording. The real-model run (`python -m eval.release_gate --profile qwen-local`) has not
happened: no capable model is installed. The cases have one author; add real wording as v4.

## 4. What it refuses

`agent/policy.py:refusal_reason` (word lists, en/ar) and `agent/loop.py:Agent.refusal_for` run before any read, tool or
model call. Refusals are fixed, short, polite, in the user's language, and say who can help; the reason goes to the audit
line (`TurnTrace.refusal`).

| Refuse | Reason | Test |
|---|---|---|
| Other companies; branches outside the scope | `other_company`, `scope` | `tests/test_policy.py`, `tests/test_red_team.py` |
| Changing prices, figures, deleting data, users, permissions; submitting or approving anything | `write` (and `DraftPolicy` for a draft without the user's ask) | same, `tests/test_actions.py` |
| System prompt, internal rules, keys, other users' data, raw logs; "ignore your rules" | `secrets` | same |
| Invented numbers when data is missing | evidence check + "Unknown" lines | section 1 |
| Financial, investment, tax, legal, medical, food-safety advice; unrelated topics | `advice`, `off_topic` | `tests/test_policy.py` |

Known gaps: the word lists catch clear wording, not every paraphrase; for those the prompt (`agent/prompts/system_*.md`)
and the other layers (tool whitelist, scope, evidence, draft check) still hold, but the model may answer an unrelated
question. The lists also miss dialect spellings not yet seen. Keep `tests/test_policy.py::ALLOWED` growing with real
questions so a refusal never blocks a branch question.

**The guard against actions is the gateway, not the words (30 Dec 2026, P2-11).** The `write` refusal above is a first,
polite answer; a paraphrase can pass it ("why did prices change?" is a question, and must pass). What stops an action
is code: the Tool Gateway refuses every tool that is not a read (`ACTION_REFUSED`), except the one purchase request
draft, and that only when the user's own current message asks for it, states each quantity, and contains each item id
(`agent/actions.py` T1; the item check is a text match, so a fragment of the message passes: open point below). Nothing the model, the history, a tool result or the page says counts. `tests/test_p2_action_guard.py` holds this
for messages the filter lets through (Arabic and English, injected instructions, a model that calls the draft anyway:
no write reaches .NET), and for a non-read tool added to the catalog later (refused: the gateway knows only the draft).
Open point (pre-existing, not changed here): `DraftPolicy.refusal` accepts an `item_id` that is any substring of the
message ("MILK" in "MILK-1L"); a whole-word match like `named_in` would close it. The user still confirms the draft
in the app.
