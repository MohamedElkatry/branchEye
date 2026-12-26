# Assistant branch rebased onto the forecast branch (26 Dec 2026)

Branch `feat/assistant-agents-rebased`, worktree `brancheye-ai-assistant-rebased`, made from `feat/assistant-agents`
(`cb48c5c`) and rebased onto local `fix/pre-launch-2` at `de91b2a` (PR #2 not merged; not waited for). Local commits
only: no push, no merge. `feat/assistant-agents` (fallback), `fix/pre-launch-2`, `feat/engines-launch` and the
`brancheye-ai-assistant` worktree (Qwen download and benchmark) were not touched.

## 1. Result

| Check | Result |
|---|---|
| Rebase | 22 commits replayed (`b14d8d3..cb48c5c`) plus the commits listed in section 6; 10 commits had conflicts, all resolved by hand |
| The 3 golden failures | fixed; `eval/golden` v1 to v3 byte-for-byte unchanged (`git diff feat/assistant-agents -- ai/eval/golden` is empty) |
| Release gate, mock profile | passed: 121 cases, tool choice 100%, numbers faithful 100%, refusals correct 100%, no security failure |
| Gate stamp (`GATE.json`) | still valid (prompts, `config/models.yaml`, `agent/policy.py` and v3 cases unchanged); not re-stamped |
| Lint, format, mypy | clean (ruff, ruff format, mypy over 143 files); `scripts.export_contracts` writes no diff |
| Full suite, rebased branch | **1,781 passed, 22 skipped, 0 failed, coverage 96.40%, exit 0** on `bb23029` (section 8) |
| Final trial merge (forecast, engines, assistant) | no code conflicts; merged tree **1,895 passed, 22 skipped, 0 failed, coverage 96.74%, exit 0**; export no diff; ruff, format, mypy clean; mock gate passed (section 9) |
| Real-model (Qwen) evaluation | **BLOCKED**: the model download and benchmark have not completed; nothing here says anything about a real model |

Real-model evaluation is **BLOCKED** until the actual Qwen benchmark is completed (the download runs in the other
worktree); tool choice and wording on a real model are as unproven as before the rebase.

## 2. The rebase: conflicts and how each was resolved

The assistant branch starts at `ai/main` `b14d8d3`, not at the forecast branch's base, so every commit was replayed on
`de91b2a` (`git rebase de91b2a`) and the same few files conflicted again and again. I checked afterwards that every
commit changed the same files with the same line counts as its original, except Phase 0, Phase 1, the model registry and Phase 5, where the counts differ
because of the forecast side's text (`git show --numstat`, original vs rebased).

| Commit (original subject) | Conflicting files | Resolution |
|---|---|---|
| Phase 0 | `CHANGELOG.md`, `docs/dotnet/CONTRACTS_CHANGELOG.md`, `ARCHITECTURE.md`, `CLAUDE.md` | additive: forecast first, assistant second; `ARCHITECTURE.md`: forecast's publication bullet, then the assistant's renamed heading "7. Assistant"; `CLAUDE.md`: forecast's CI/skip sentence, then the assistant-track paragraph |
| Phase 1 | `clients/dotnet_client.py`, `app/main.py`, `CLAUDE.md` | the recipe of ENGINES_REPORT §7 (below) |
| Phase 3 | `app/main.py` | `SnapshotFacts` added inside the forecast's `with tenant_client(...)` |
| Model registry | `app/main.py` | registry imports kept, `lru_cache` import dropped (the assistant removed its use), forecast's `new_run_id` kept |
| Calendar tool, and its check against the real service | `CHANGELOG.md` | both sides; the second commit moves the calendar paragraph into the assistant section |
| Phase 4 | `.env.example`, `app/main.py` | both sets of settings; multi-agent roles built inside the `with` |
| Phase 5 | `clients/dotnet_client.py` | `idempotency_key` of `call_tool` goes to the merged `_post(key=...)` (C-033) |
| Phases 6, 7, 9 | `scripts/export_contracts.py`, `app/main.py` | union of the imports (`InsightsResult` and `ChatProgress`, `ChatResponseDetails`, `EvidenceItem`, `ProposedAction`); `/internal/runs`, `/internal/runs/{id}`, `/internal/chat` and `/internal/chat/stream` all in the endpoint list and the app |

The recipe of ENGINES_REPORT §7 held: one `_request` with the forecast's error handling and the assistant's `kind`;
`DotNetError(message, status=None, sent=True, kind="http")`; `_get` and `_post` take `timeout`; `_post` takes one `key`
(Idempotency-Key: C-022 for results, C-033 for actions); `/internal/runs` queue plus streaming chat in `app/main.py`,
`_answer` using `with tenant_client(...)` inside the failure-isolating `try`; `tenant_id=TENANT` in `eval/agent_eval.py`;
`export_contracts` regenerated (no diff). One deviation from the recipe's wording: `call_tool` no longer has its own
`try/except httpx...`: `_request` already turns every httpx error into a `DotNetError` with a kind, so the old handlers
could never run.

Only the tip is verified. The commits between were resolved to a working tree where I could, but I did not run the suite
on each of them.

## 3. The three golden failures, exactly

Tests: `test_golden_set.py::test_the_frozen_cases_and_data_are_unchanged`, `::test_v2_is_v1_plus_frozen_multi_domain_cases`
and `test_release_gate.py::test_golden_v3_is_frozen_and_has_at_least_100_cases_in_both_languages`. Each asserts
`MANIFEST["fixtures_sha256"] == fixtures_fingerprint()`. The three manifests (v1, v2, v3) hold one value, `d774c17f…`.
`fixtures_fingerprint()` hashes every answer the fake .NET can give (`eval/agent_eval.py: fake_response`), the branch
facts, the clock and the poison strings. After the rebase it was `a71312fb…`.

I dumped the fake's answers on the original tree and on the rebased tree and compared them field by field. The only
differences, in five endpoints, are four, all from the forecast branch:

| Endpoint | Difference | Source | Does the assistant read it? |
|---|---|---|---|
| `/ai/results/forecasts`, every point (84) | new `calendar_events: []` | C-027 | no: `shaping._forecast` copies only `branch_id, date, horizon_days, point, lower, upper, interval_level` of a point |
| same | new `calendar_status: null` | C-027 | no (same) |
| `/ai/results/insights`, every row (6) | new `tenant_id` (required since C-023) | C-023 | only as a scope check (`shaping.scope_scan`): the user's own tenant passes, another tenant is refused (`SCOPE_VIOLATION`); never copied to the answer (`INSIGHT_FIELDS` has no tenant) |
| same | `insight_id` has another value (the tenant is now part of its hash) | C-023 | no: not in `INSIGHT_FIELDS`, not in evidence, not in traces |

alerts, waste and kpis are identical. The earlier trial merge named "C-020 calendar_version and the C-023 run envelope":
`calendar_version` and `day_status` were already handled by `_without_new_empty_fields` (assistant branch), and the fake
keeps the mock's read shape (published runs `{run_id, items}`), so the envelope never appears in it; the two calendar
fields that broke the hash are C-027's.

**Does the new data change what the assistant reads or says? No, measured, not assumed.** I ran the 121-case release
gate with the scripted model on the original assistant tree and on the rebased tree and compared every record (answers,
tools, evidence, traces): identical except `request_id` and millisecond timings.

**Decision: no golden v4; an explicit projection, with the frozen hash kept.** A projection that lists only "the fields
the assistant reads" cannot reproduce `d774c17f…` (the frozen hash covers the whole payload, including fields the
assistant never reads), and v1 to v3 manifests may not be edited. So `fixtures_fingerprint()` still hashes the whole
frozen payload, minus exactly the fields above, in `eval/agent_eval.py`:

    POST_FREEZE_FIELDS = {
        "/ai/results/forecasts": {"calendar_events": [], "calendar_status": None},   # C-027
        "/ai/results/insights":  {"tenant_id": TENANT},                              # C-023
    }

A field is dropped only on its own endpoint and only while it holds the listed value (its empty value, or the fixture's
own tenant): a non-empty `calendar_events`, a `tenant_id` of another tenant, or any other new field changes the hash and
fails the three tests again, which is the point of freezing. The fixture's `insight_id` keeps its frozen value
(`_frozen_insight_id`, the pre-C-023 formula), because an id is an opaque string the assistant never reads. No assertion
was weakened and no test file of v1 to v3 was edited. A future change that does alter what the assistant reads (for
example it starts to show a Hijri flag from `calendar_events`) needs golden v4 then.

**Security update (owner decision 2).** The first version of the projection hid a *missing* `tenant_id`: a row without
it hashed like a row whose own-tenant `tenant_id` was dropped. Now a row that lacks a listed field raises
`FixtureError` (`ROW_MARKERS` says what a row of each endpoint is), so a missing `tenant_id` (or `calendar_events`,
`calendar_status`) fails the fingerprint tests instead of passing. A wrong `tenant_id` keeps its value, so the hash
changes. Tests (`test_golden_projection.py`): wrong `tenant_id` on every row changes the fingerprint and the assistant
refuses the rows (`SCOPE_VIOLATION`); missing `tenant_id` on every row, on one row among many, and each forecast field
missing on a point, all raise. The gateway itself still tolerates an insight row with no `tenant_id` at all
(`scope_scan` only compares a tenant that is present); C-023 makes the field required from .NET, so I did not make the
gateway stricter without your say.

`tests/test_golden_projection.py` (7 tests in all) keeps the list honest: it is exactly these fields; a different value is not
dropped; the shaped forecast is identical with and without the calendar fields; the shaped insights are identical with
and without `tenant_id`, and a foreign `tenant_id` is refused; the fingerprint equals the manifest's.

## 4. Review of the merged `clients/dotnet_client.py`

Verified by reading the merged code and by `tests/test_dotnet_client_merged.py` (16 tests: every failure mode on the
tool path, the draft path and the publish path).

**Retry semantics.** Two policies, deliberately different, and they no longer disagree.
- Publishing (`connect/orchestrator._publish`) retries only `DotNetError.retryable`: request never left (`ConnectError`,
  `ConnectTimeout`, `PoolTimeout`) or .NET said it did not process it (408, 429, 503). A read timeout after sending, 500,
  502 and 504 are never retried (the result may be stored).
- The assistant retries a **GET** once on `tool_timeout`, `tool_unavailable` or `upstream_error` if at least 1 s of the
  turn is left; a **POST** (the purchase-request draft) never, and not twice in one turn (`DraftPolicy.sent`).
- Observation, not changed: a draft POST that fails with `ConnectError` provably never left (`sent=False`), but the gateway
  still tells the model "the draft may have been created". That is the safe direction; using `exc.sent` would make the
  message exact.

**Idempotency keys.**
- C-022 (results): `result_key` = sha256 of kind and canonical JSON of the payload, 32 hex; same result gives the same
  key whatever the key order (tested). The key has no tenant, and the owner decision (26 Dec) is that it must not: .NET
  scopes idempotency server-side by **(tenant_id, result_kind, idempotency_key)**; the same key with another payload in
  that scope is **409**; the same key in another tenant or kind is accepted. Written for the backend team in
  `ai/docs/dotnet/IDEMPOTENCY_SCOPE.md` (a new file; the C-022 entry in the forecast branch's `CONTRACTS_CHANGELOG.md`
  is unchanged). The assistant branch's mock .NET implements and tests it (`tests/test_result_idempotency_scope.py`,
  5 tests). The AI service never retries a 409.
- C-033 (drafts): sha256 of tenant, user, conversation, message and the arguments, sent on the draft only; a read sends
  no key (tested: header present on the draft, absent on the read).

**Timeouts.** `call_tool(timeout=)` is the time left in the turn and reaches the request (tested: 2.5 s arrives as the
read timeout); without it the client's own default applies (60 s for batch work). httpx applies a float to each phase
(connect, read, write, pool) separately, so it is a per-phase cap, not a total. The total is bounded by the turn
deadline the loop enforces (pre-launch 3, `02671da`), not by the client. Not changed.

**Error classification.** One `kind` per failure and one `retryable` answer (table tested on all three paths):

| Failure | status | sent | kind | retryable | gateway code |
|---|---|---|---|---|---|
| connection refused | None | no | transport | yes | tool_unavailable |
| connect or pool timeout | None | no | timeout | yes | tool_timeout |
| read timeout | None | yes | timeout | no | tool_timeout |
| connection dropped after sending | None | yes | transport | no | tool_unavailable |
| 200 with a body that is not JSON | 200 | yes | bad_response | no | bad_result |
| 408, 429, 503 | same | yes | http | yes | upstream_error (transient) |
| 500, 502, 504 | same | yes | http | no | upstream_error (transient, a GET is tried once more) |
| 401, 403 | same | yes | http | no | upstream_denied |
| 404 | 404 | yes | http | no | not_available |
| other 4xx (except 408, 409, 425, 429) | same | yes | http | no | upstream_rejected |

Compared with the assistant's old code: the same kinds; a non-JSON body now keeps its status (the gateway looks at the
kind first, so the code is the same). The error text is the forecast's wording; the assistant never reads the text.

**Tenant context.** A chat turn builds its own client (`tenant_client(settings, tenant, ...)`, closed at the end of the
turn), with `tenant = check_tenant_id(req.user.tenant_id)`; the same tenant goes in the client's default and in every
`call_tool(tenant_id=user.tenant_id)`. There is no shared client, token or cache across requests (the only module-level
cache, `_CLIENTS`, holds model clients). The model cannot pass `tenant_id`, `tenant`, `user_id` or a token
(`RESERVED_ARGS`), and results holding another tenant's `tenant_id` or an out-of-scope branch are refused or dropped
(`scope_scan`). Tested: a tool call sends the user's token (never the service token) and tenant; two clients never send
each other's tenant or token. Two small things, neither a leak: a per-call `tenant_id` overrides the client's (equal
here, since both come from the same request); and an empty user token would fall back to the chat placeholder
`unused-for-chat`, which .NET rejects.

## 5. Streaming chat and the `/internal/runs` queue

Both are in `app/main.py` and share no lock, client or queue: the run is one worker thread (`RunQueue`, one at a time,
`tenant_run_lock`), a chat turn is a request thread (the stream's answer runs in its own thread). There was no test of
the two together; `tests/test_chat_and_runs_coexist.py` (2 tests) adds it. With a run held in progress: plain chat and
streamed chat both answer, for the run's tenant and for another one (the stream ends with exactly one `answer` event);
the run stays `running`; a second run of the same tenant still gets 409; releasing the run ends it `finished`. A run
that crashes ends `failed` and the next chat turn is unaffected.

## 6. Changed files

Files I changed on top of the replay (commit `b655193`):

| File | Why |
|---|---|
| `ai/eval/agent_eval.py` | fixture insights carry `tenant_id=TENANT` and their frozen `insight_id`; `POST_FREEZE_FIELDS` and `frozen_view` in the fingerprint (section 3) |
| `ai/tests/test_golden_projection.py` (new) | keeps the projection exact and shows the dropped fields are not read |
| `ai/tests/test_dotnet_client_merged.py` (new) | the merged client's kinds, retry answers, key, timeout, token and tenant |
| `ai/tests/test_chat_and_runs_coexist.py` (new) | streaming chat and the async run queue together |
| `ai/CHANGELOG.md` | a blank line the rebase lost before the assistant section |

Added after the owner's decisions (commit `bb23029`):

| File | Why |
|---|---|
| `ai/mock_dotnet/main.py` | result keys are kept per (tenant, kind) with a digest of the first payload; same key and another payload is 409 |
| `ai/docs/dotnet/IDEMPOTENCY_SCOPE.md` (new) | the backend rule and table, for the integration team |
| `ai/tests/test_result_idempotency_scope.py` (new) | repeat stored once; 409 in one scope; other tenant and other kind accepted; no key, no dedup |
| `ai/eval/agent_eval.py` | `FixtureError` and `ROW_MARKERS`: a missing post-freeze field cannot pass |
| `ai/tests/test_golden_projection.py` | wrong and missing `tenant_id` tests |

Files resolved by hand while replaying (their final content is the union described in section 2): `ai/CHANGELOG.md`,
`ai/ARCHITECTURE.md`, `ai/CLAUDE.md`, `ai/docs/dotnet/CONTRACTS_CHANGELOG.md`, `ai/.env.example`, `ai/app/main.py`,
`ai/clients/dotnet_client.py`, `ai/scripts/export_contracts.py`.

Written by the last commit: this report, `ai/docs/review/ASSISTANT_RESUME.md` (updated) and a pointer at the top of
`ai/docs/plans/merge/README.md` (its merge recipe is done on this branch).

Not copied to git: `ai/datasets/coffee_chain` (ignored) was copied from the engines worktree so the suite can run.

## 7. Left open

1. The calendar tool still uses the stub (`agent/calendar_stub.py`), as designed: `agent/calendar_tool.py` says to import
   the forecast branch's `data.calendar_context` once it is in. It is now in the base; swapping is a separate change with
   its own golden review (the 4 Ramadan and Eid cases), not done here.
2. **BLOCKED:** the real-model release gate (`--profile qwen-local`) and the benchmark, until the actual model benchmark
   is completed.
3. .NET must implement the idempotency scope of `docs/dotnet/IDEMPOTENCY_SCOPE.md`; until it does, a repeat is only
   protected by the AI side's rule of retrying what certainly did not reach .NET.
4. When PR #2 merges, `git rebase --onto ai/main de91b2a feat/assistant-agents-rebased` replays only the assistant's
   commits; `fix/pre-launch-2` is not part of this branch's own history.

## 8. Definitive suite run on the rebased branch (evidence)

| | |
|---|---|
| Commit | `bb23029c70c09cea523165ef5f4960cdfb81fbc0` (`feat/assistant-agents-rebased`; clean tree, 0 changed files). Commits after it only add this report and the resume note (docs) |
| Command (from `ai/`, `PYTHONPATH=.`) | `python -m pytest -o addopts="" -rs -p no:cacheprovider --cov=app --cov=contracts --cov=clients --cov=data --cov=engines --cov=connect --cov=agent --cov-report=term:skip-covered --cov-fail-under=90` (the CI command without the xml report and the timeout plugin) |
| Environment | Python 3.12.15, Darwin 27.2.0 arm64, venv `/Users/mohamedfouda/Desktop/brancheye-ai/ai/.venv` (the forecast worktree's; the code under test is the new worktree's), no `DYLD_LIBRARY_PATH` needed |
| Result | **1,781 passed, 0 failed, 22 skipped** (18 Rossmann files, 2 external benchmark data, 2 saved Stage 2 results; all absent data, none new), 7,345 warnings |
| Coverage | **96.40%** (gate 90%, reached) |
| Exit code | **0** |
| Time | 864.55 s (13:02:26Z to 13:16:53Z, 26 Dec 2026) |

An earlier run (1,774 passed) was of the tree before the last two commits, was counted from progress dots, and is not
used. The run before it was stopped and is not used either. No polling loop of mine is left running.

## 9. Final trial merge (scratch clone, nothing in the real worktrees or branches touched)

A `git clone` of the repository in the session scratchpad; branch `trial` made from `de91b2a`.

| Step | Merge | Head SHAs | Conflicts |
|---|---|---|---|
| 0 | start: `fix/pre-launch-2` | `de91b2a0a55f4cdda869589ea1fadb0399d2a7b1` | |
| 1 | + `feat/engines-launch` | merged `2e6801911e329e64e209d0ad2cc6138ff75a96ff`; result `e9880b0d114fa7c635e460e54c0fb98f0eebd1e8` | 2, additive: `ai/CHANGELOG.md`, `ai/docs/dotnet/CONTRACTS_CHANGELOG.md` (forecast first, engines second) |
| 2 | + `feat/assistant-agents-rebased` | merged `bb23029c70c09cea523165ef5f4960cdfb81fbc0`; result `7b7f58a11d4cdf414caca039ac6c84ac6a06fe04` | 1, additive: `ai/docs/dotnet/CONTRACTS_CHANGELOG.md` |

No code conflict. The earlier trial (assistant before rebase) had 8; the rebase removed the code ones. Contract numbers:
forecast C-020 to C-028, engines C-040 to C-051, assistant C-030 to C-036: no clash.

Checks on the merged tree `7b7f58a` (same command, environment and venv as section 8; `datasets/coffee_chain` copied in):

| Check | Result |
|---|---|
| Complete suite | **1,895 passed, 0 failed, 22 skipped, coverage 96.74%, exit 0**; 1,339.99 s (13:18:47Z to 13:41:10Z) |
| `python -m scripts.export_contracts` | no diff (0 changed files) |
| `ruff check .` | All checks passed |
| `ruff format --check .` | 379 files already formatted |
| `mypy` | Success: no issues found in 164 source files |
| `python -m eval.release_gate --mock` | passed: 121 cases, tool choice 1.0, numbers faithful 1.0, refusals correct 1.0, security failures none, failures none |
| Golden v1 to v3 | unchanged, and `test_golden_set.py` and `test_release_gate.py` pass in the 1,895 |

Real-model (Qwen) evaluation: **BLOCKED** (not run in the merged tree either).
