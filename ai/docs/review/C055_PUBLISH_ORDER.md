# C-055: publishing order, `RESULT_SUPERSEDED` and the Graphify PR #3 findings (28 Dec 2026)

Branch `fix/c055-graphify`, from `ai/main` (9518b43). Local and pushed to the `brancheye` remote; not merged, no PR.
Scope: `ai/` only. No flag changed (`BE_FORECAST_CALENDAR`, `BE_EXPECTED_IMPACT`, `BE_ASSISTANT_MULTI_AGENT` stay off).
Forecast numbers are untouched: no file under `engines/forecast/` changed.

## 1. What C-055 promises, and what was missing

.NET stores a result for `(tenant_id, kind, target)` only if `(run.data_as_of, run.result_version)` is not older than
the stored one; otherwise it answers `409 {"error": "older_result"}`. Two gaps on our side:

| Gap | Fix | Commit |
|---|---|---|
| `result_version` could tie (same microsecond) or go back (clock step) inside one process | `max(last + 1, now_us)`, strictly increasing per process. Across containers it is only as good as their clocks (NTP); .NET orders by `(data_as_of, result_version)`. Sentence added to C-055 in `CONTRACTS_CHANGELOG.md` | `cdeaede` |
| A `409 older_result` was treated as a failed publish (`PUBLISH_FAILED`, engine `unpublished`, later engines starved) | New closed code `RESULT_SUPERSEDED` (C-029). The engine stays `completed`; a run warning says the result was not stored. A key-reuse 409 stays `PUBLISH_FAILED` | `30c71bc` |

### How a 409 is read
* `DotNetError.error_code` is `.NET's` `detail.error` (or `error`) **only** when it is a short token (`[a-z_]{1,40}`); any
  other body gives `None`. The body text is never copied into a warning, a log line of the report or the run endpoint.
* `status == 409 and error_code == "older_result"` -> `RESULT_SUPERSEDED`, no retry (nothing would change).
* Any other 409 (for example `Idempotency-Key` reused for another payload), 4xx or 5xx keeps the old path.
* The same rule applies to an engine's extra results (each is its own scope). Warnings read
  `things result not stored: RESULT_SUPERSEDED: DotNetError (HTTP 409)`.

Known limit: a superseded result is a **successful** run for the orchestrator, so `ctx.unpublished` does not list it and
later engines build from the result this process computed. That is correct: .NET holds a newer one of the same scope.

## 2. Small fixes (commit `3e0561f`)
* `connect/envelope.py`: the `stamp` docstring now says what it keeps (`created_at`, `data_as_of`, `period`,
  `contract_version`, `result_version`) and what it always overwrites (`inputs`, `input_result_ids`, `coverage`).
* `weekly_summary._alert_lines`: default `status` is `not_evaluated`, so a caller that forgets it gets
  `alerts_unknown`, never the all-clear line.
* `eval/agent_eval._without_new_empty_fields`: the empty envelope fields are dropped from the frozen fingerprint only inside
  a `run` block (`ENVELOPE_EMPTY_FIELDS`); the two calendar fields still go anywhere. The fingerprint value is unchanged.

## 3. Graphify PR #3 findings
Graphify posted six inline threads on PR #3 (read through the GitHub connector; the Graphify workspace itself has no
repository enabled, so its API could not be queried). Every one was reproduced with a failing test first.

| Finding | Fix | Commit | Test |
|---|---|---|---|
| `RunCoverage` defaults to `complete` | default `partial` | `7615fd7` | `test_graphify_run_coverage_default.py` |
| `ForecastScreenScope` defaults to `available` | default `not_forecast`; the engine now says `available` for a served scope | `ebbfcf1` | `test_graphify_forecast_screen_default.py` |
| English `action.forecast_over` says "tell .NET" | "report closures and events" (Arabic already did) | `0df043d` | `test_graphify_i18n_text.py` (no user text contains `.NET`) |
| "the change in revenue" refused as a write | `change` is a verb only when not a noun | `69589a5` | `test_policy_change_question.py` |
| "which stocks will run out ... sell" refused as investment advice | the market-`stocks` pattern needs no inventory word nearby | `b5fe4c8` | `test_policy_inventory_stocks.py` |
| "Sales were five." kept by the verifier | unitless 2 to 10 is plain only before `of`/`or`/`more` or a plain noun; `one` stays plain | `7fba704` | `test_verify_small_number_words.py` |

Both default changes alter the generated schema (`docs/dotnet/contracts.schema.json`, default values only); no
producer changes its output, because the stamp and the engine always set the status.

**Not found:** the brief mentions two `agent_eval` P3 findings. Graphify posted none on PR #3 (none inline, none in the
review summary). The third item above (`_without_new_empty_fields`) is the one `agent_eval` item known from the brief;
if the two P3s live in the Graphify app only, they need to be pasted.

## 4. Review of the `ai/CLAUDE.md` change Graphify flagged
Graphify flags it because AI tools obey that file. The diff between `e38eeeb` and `9518b43` was read line by line.
* It adds no instruction to disclose data, skip review, push, merge or disable a check. The "Stop and ask" list grew
  (multi-agent path, contract flags, any readiness label above Mock Integration Ready). Rule 12 (report passed, failed and
  skipped separately) matches the owner's rule.
* Rule 4 now allows the assistant's own orchestrator in plain Python and still forbids any agent framework: fine.
* Stale facts corrected here: the engine line (it said 12 engines, 5 real; the registry has 22, 17 real, 5 planned) and the
  test count (see CLAUDE.md). The Phase-0 "Known state" paragraph is history and was left as it is.
* Tension to know about: rule 1 says "write a plan and wait for approval before changing code". The owner's brief of
  28 Dec says to work without stopping for approval, so this branch follows the brief; rule 1 itself was not edited.

## 5. What .NET must do
Nothing new beyond C-055: keep answering `409` with `{"error": "older_result"}` (or `{"detail": {"error": "older_result"}}`)
for an older result and any other 409 for a reused key. Keep the body short: we read only the token.
