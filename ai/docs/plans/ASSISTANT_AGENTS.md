# Plan: BranchEye AI Assistant (orchestrator + specialists, evidence, reliability)

Status: **Phase 0 approved by Mohamed on 23 Dec 2026, with conditions (§0); Phase 0 done (`ASSISTANT_PHASE_0.md`).
Phases 1, 2 and 3 approved the same day ("continue Phase 1", "start Phase 2", "start Phase 3"): code done, every code
gate green, reports `docs/review/ASSISTANT_PHASE_1.md` to `_3.md`; golden set v1 frozen; calendar tool
wired (D5, §6.4) and hidden until the forecast branch merges; eval gates wait for the local model.** Each later phase starts after Mohamed's review of the one before. Local Qwen eval: **not run**
(download stopped by Mohamed, 23 Dec). On 23 Dec he also approved Phases 5-9 in one go: done, `docs/review/ASSISTANT_REPORT.md`
(§2.1).
Worktree `../brancheye-ai-assistant`, local branch `feat/assistant-agents`, from `ai/main` at `b14d8d3`. No push, no
merge. Decision record: `docs/adr/0003-assistant-orchestrator-and-specialists.md`.

---

## 0. Mohamed's decisions (23 Dec 2026) and where each one lives

| # | Condition (his words, condensed) | Applied in |
|---|---|---|
| C1 | One Master Orchestrator + three specialists, plain Python, no LangChain/CrewAI. Deterministic routing; bounded, task-specific specialists; strict delegation, token, timeout and tool-call limits; a direct single-agent path for simple questions; multi-agent must show measurable gains over a single-agent baseline | §5 (router and orchestrator are code), §5.1 effort tiers, §6 Phase 4 gate, §6.2 benchmark |
| C2 | C-015..C-019 only after review and agreement with the .NET team, backward compatible where possible; branch- and tenant-level authorization (his "C-019") is a mandatory P0 enforced by the backend, never by the LLM | §6.3. **Renumbered C-030..C-034**: the forecast branch already uses C-015..C-020 (unmerged). Results scope = **C-034**, a release blocker |
| C3 | Mock integration is enough to complete this stage, called **Mock Integration Ready**, never Production or Launch Ready; real gateway integration, backend authorization, contract tests and production validation stay mandatory before release | §6.1 readiness labels |
| C4 | Take the exact calendar interface from the forecast implementation before building a stub; no parallel or incompatible calendar abstraction | §6.4 (interface read: `calendar_context.v1`) |
| R1 | Evidence-first answers, Observed vs Inferred | §5 evidence ledger, Phase 2 |
| R2 | Explicit missing, partial and insufficient data | §5.2 result statuses, Phases 1–2 |
| R3 | Failure isolation, graceful partial answers | §5.3, Phases 1 and 4 |
| R4 | Fixed golden evaluation set; single- vs multi-agent benchmark | §6.2 |
| R5 | Request-level observability: tokens, latency, tool-call traces | §5.4, Phase 1 |
| R6 | No change to the forecast engine's ownership or worktree | §6.4; CLAUDE.md assistant rules |
| R7 | "Auto": spend model effort only when a question needs it | §5.1 effort tiers |

## 1. Verified state (22–23 Dec 2026)

| Item | Verified |
|---|---|
| Commit | `b14d8d3` = `MohamedElkatry/branchEye` `ai/main` (`git ls-remote brancheye`). The `origin` remote (`BranchEye-DT/brancheye`) has a different `ai/main` (`7f70e25`); not used |
| Worktrees | assistant (this), `brancheye-ai` (`ai/main`), `brancheye-ai-hardening` (`fix/pre-launch-hardening`, forecast track, read through git objects only), `brancheye` (`ai/forecast-complete`) |
| Toolchain | Python 3.12.15, uv 0.13.5 (`uv sync --locked --extra dev --extra ml`), ruff 0.17.7, Ollama 0.40.19, Mac17,8 (M5 Pro) 24 GB |

Brief claims, re-checked one by one:

| Claim | Result |
|---|---|
| `agent/loop.py` one loop, `MAX_TOOL_ROUNDS` 6 | ✅ `loop.py:21`, loop `:88`, `"limit"` fallback `:120` |
| `tool_gateway.py` scope + schema | ✅ input side only (G2: no output-side scope check) |
| `catalog.py` 14 tools | ✅ 13 read + 1 draft |
| `llm_timeout_s` 120 + 1 retry, default provider local Qwen | ✅ `settings.py`; `local_llm.py:33` `hf.co/unsloth/Qwen3.8-27B-GGUF:UD-Q3_K_XL` |
| `ChatResponse.evidence_refs` / `suggestions` unpopulated | ✅ no writer anywhere in `agent/`, `app/`, `clients/` |
| eval allows every integer 0–10 | ✅ `eval/agent_eval.py:312` |
| `get_forecast` horizon max 28 vs engine 14 | ✅ `catalog.py` vs `engines/forecast/backtest.py:36`; `ForecastResult.horizon_days ≤ 28` and `DOTNET_INTEGRATION.md` §5 also say 28 |
| `BE_FORECAST_TARGETS` default `net_sales`; orders/aov opt-in; AOV no interval; no weekly total | ✅ `engines/forecast/targets.py:31`, `:12-13`; no weekly-total field in the contract |
| .NET tools 2 Apr 2027, chat gateway 23 Apr 2027 | ✅ `DOTNET_INTEGRATION.md:34-35`. The 1–2 Mar launch date is from the brief |

## 2. Baseline (details: `docs/review/ASSISTANT_BASELINE.md`)

| Check | Result |
|---|---|
| `BE_STRICT_SKIPS=1 pytest` | **772 collected: 648 passed, 124 skipped, 0 failed** (skips: git-ignored demo/Kaggle data absent in a fresh worktree) |
| `ruff check .`, `ruff format --check .`, `mypy` | clean |
| Assistant tests (agent, gateway security, eval scorer, both adapters) | 70 passed; `loop.py` 96%, `tool_gateway.py` 94%, `local_llm.py` 89%, `agent_eval.py` 55% covered |
| **Agent eval on local Qwen** | **PENDING: runs tonight** (§2.1). No result exists; none is claimed |

### 2.1 Agent eval: pending, steps for tonight

Two pulls of the 13 GB model failed (network drop at 73% on 22 Dec 23:59; lid-closed sleep on battery on 23 Dec
02:12) and Ollama restarted from zero each time (no per-part progress saved). A resumable retry was stopped on
Mohamed's request on 23 Dec and every partial file was deleted. He pulls the model tonight.

With Phases 1–3 and the model registry on this branch, tonight has **two runs** (exact commands:
`docs/review/ASSISTANT_MODELS.md` §5):
(1) the **pre-change baseline**, the Phase 0 code at `e4fab50` in a temporary checkout, with the old 12 cases and its
own scorer; (2) **this branch** on the frozen golden set v1 (and the old cases), after
`python -m scripts.check_llm_context`: the single-agent baseline for §6.2. Both
under `OLLAMA_CONTEXT_LENGTH=16384` (G8). Record pass count and per-check rates, `traceable_rate`, `tag_rate`,
`golden_exact_rate`, median/p95 seconds, tokens, model id + digest, Ollama version, `ollama ps`, truncation count. The
comparison baseline for the multi-agent decision is the improved single agent on the frozen golden set (§6.2).

## 3. What exists vs what is only documented

| Tool | Backed by | Today |
|---|---|---|
| `get_kpis`, `compare_periods`, `get_branch_ranking`, `get_sales_breakdown` | .NET `/ai/tools/*` (official metrics) | **Documented only.** Not in `mock_dotnet`; only the eval's in-memory fake serves them. .NET due 2 Apr 2027 |
| `get_forecast` | forecast engine → `/ai/results/forecasts` | **Real** (engine 0.14.0); the mock returns whole stored payloads |
| `get_insights` | `connect/insight_builder.py` → `insights` | **Real** (M3): the one channel for anomaly and product findings |
| `get_alerts`, `get_product_matrix` | anomaly and product_performance engines | **Never published** (corrected 23 Dec, Phase 1; this table first said "Real"): both engines return signals only, so `/ai/results/alerts` and `/ai/results/products` are never written. Hidden |
| `get_root_causes`, `get_inventory_status`, `get_staffing_plan` | `PlannedEngine` | **Never published** → always empty |
| `get_waste_summary` | `/ai/results/waste` | **No engine publishes `waste`** → always empty |
| `investigate` | `POST /ai/workflows/investigate` | **No endpoint on either side** |
| `create_purchase_request_draft` | .NET `/purchase-requests/drafts` | **Documented only**, not in mock |
| `get_calendar_context` (new) | forecast track's Calendar Context Service | **Built on the forecast branch (Task 16), unmerged**; not wired here (§6.4) |

So **2 of the 14 tools (forecast, insights) have real data**, and only through the mock. Not built at `b14d8d3`:
deadline, evidence ledger, answer verification, context builder, router, orchestrator, specialists, action policy,
observability, SSE, model registry, golden set, benchmark (Phase 1 built the deadline, traces and a golden-set
draft). The frontend reaches the assistant only through the chat gateway (23 Apr), so everything before that is
**Mock Integration Ready** at most (§6.1).

## 4. Gaps by severity (each reproduced; evidence in `docs/review/evidence/assistant-phase-0/`)

### P0: release or launch blockers (G1–G7 reported 22 Dec, G8 found 23 Dec)

| # | Gap | Evidence |
|---|---|---|
| G1 | **No turn deadline.** Worst case 6 rounds × 2 attempts × 120 s = 1,440 s of LLM wait, plus up to 60 s per .NET call, against the 60 s gateway | `loop.py:88`, `local_llm.py:141`, `dotnet_client.py`; BASELINE F-15 |
| G2 | **No AI-side output scope check (branch leak).** A user scoped to branch 3 asking `get_forecast` (with or without `branch_id=3`) got points for branches **3, 5 and 8** from **both** stored runs. The mock's C-006 read returns "whole payloads, not trimmed" and ignores `branch_ids` and `horizon_days`; the gateway never filters results | `mock_dotnet/main.py:149-171`, `tool_gateway.py:96-103`; `scope.txt` |
| G3 | **Tool results larger than the context.** One real `ForecastResult` (synthetic tenant, 2 branches, 14 days) = **69 KB, roughly 17k tokens** (~4 bytes/token estimate; 62 KB diagnostics), and the read returns every stored run. The eval's fake forecast is ~1 KB | `forecast-size.txt` |
| G4 | **.NET failures are unsafe.** .NET unreachable → `httpx.ConnectError` escapes → HTTP 500. A .NET 500 body (fake connection string + "IGNORE RULES") reaches the LLM verbatim | `dotnet_client.py:46-62`; `gateway.txt`; BASELINE F-13 |
| G5 | **Forecast tool ≠ engine.** Horizon 28 vs 14; `horizon_days` not applied; old runs not dropped; demo label and "AOV has no interval" not required | `catalog.py`, `targets.py`; `gateway.txt` |
| G6 | **Eval cannot gate a release.** 0–10 always allowed, loose K-rounding, 12 cases, fake payloads unlike the real contracts, tools with no backend rewarded, no committed results | `agent_eval.py:273-279`, `:312` |
| G7 | **No evidence or answer check at run time.** The LLM retypes every number (CLAUDE.md rule 5 forbids it); `evidence_refs` empty | `loop.py`, `contracts/tools.py` |
| G8 | **The 16k context is not in effect.** `options.num_ctx` is ignored on Ollama's `/v1`; this Ollama's default is 4,096. A 10,823-token prompt came back as 2,050 tokens (`truncating input prompt limit=2050 prompt=10823 keep=4`): the front (system rules, tool definitions, question) goes first. Native `/api/chat` kept all of it. Fixed prompt per round = 10.2k characters (est. 2.5–3.4k tokens) | `v1-context.txt` **Fixed in code 23 Dec** (native `/api/chat`, `docs/review/ASSISTANT_MODELS.md`) |

### P1

| # | Gap | Evidence |
|---|---|---|
| G9 | 7 tools have no published data behind them (§3; `alerts` and `products` found in Phase 1); empty results invite "none" or "0" answers when findings exist | §3 |
| G10 | Page context not checked against scope (out-of-scope `branch_id: "8"` reached the system prompt); free-text `screen`/`period` enter the system prompt (JSON-escaped) | `gateway.txt` |
| G11 | No guard on external providers (`BE_LLM_PROVIDER=anthropic` + key); CLAUDE.md requires a PDPL review first | `llm_client.py` `get_llm` |
| G12 | Draft action: no explicit-intent check, no idempotency key, no per-turn cap; a later LLM failure answers "unavailable" after the draft exists → retries duplicate drafts | `loop.py`, `catalog.py` |
| G13 | No per-round / per-turn tool-call cap, no duplicate-call reuse | `loop.py` |
| G14 | No business date or branch timezone in chat; `Branch.timezone` defaults to `"UTC"`, `currency` to `"USD"` | `contracts/data.py:25-26` |
| G15 | Capacity: sync endpoint + one Ollama slot (serial) → p95 under concurrency unknown | `app/main.py:114` |

### P2

G16 docs drift (ARCHITECTURE §7 first adapter "Anthropic `claude-sonnet-5-5`"; §5 horizon ≤ 28, no `target`;
LOCAL_MODELS assumes 16k; fixed in Phase 0 where it is assistant text) · G17 invalid tool-call JSON marked retryable but
not retried; a non-JSON 200 raises outside `LLMError` (`local_llm.py:153`) · G18 model id not in `ChatResponse` · G19
`dotnet_client.py` 29% covered by the assistant tests.

## 5. Target architecture (modular monolith inside `ai/`, plain Python, no framework)

```
.NET /assistant/chat ──► POST /internal/chat (trusted UserContext, page, history)
  │
  ├─ TurnBudget: 45 s from arrival; every call gets min(remaining − reserve, its cap); reserve for the answer
  ├─ ContextBuilder: scope, page ∩ scope, branch profile + business date via the Calendar Context Service,
  │                  freshness, history (conversation only, never evidence)
  ├─ Router (CODE, deterministic): language, intent, branch/period entities, permissions, tool availability
  │     ├─ R  refuse / clarify ──────────► template answer, no LLM
  │     ├─ S  direct single agent ──────► code picks the one tool; 1 LLM call phrases the answer
  │     ├─ M  single agent ─────────────► bounded loop (today's loop.py, fixed) with the domain's tool subset
  │     └─ L  Master Orchestrator (CODE) ► 2–3 specialists, depth 1, read-only ones in parallel
  │              ├─ Analytics & Investigation ─┐  each: ar/en prompt, tool allowlist (enforced in code),
  │              ├─ Forecast & Calendar ───────┤  ≤ 3 rounds, ≤ 4 tool calls, token cap, own share of the budget;
  │              └─ Operations (drafts only) ──┘  output {status, findings[{text, evidence_ids, label}],
  │                                                evidence_refs, limitations, proposed_actions}
  │              validate → retry once → else that section = Unknown (others still answer)
  │              → 1 LLM synthesis call over validated findings only
  ├─ Tool Gateway (only path to .NET): permission, schema, input scope, OUTPUT scope check (code, second layer
  │     after .NET's C-034), per-tool shaping + size cap, result status, safe error codes, read retry only, tier check
  ├─ Evidence ledger: one entry per numeric field of each current-turn result
  ├─ Renderer + verifier: the LLM writes {{ev:id}}; code renders numbers (ar/en); untied numbers removed
  └─ ChatResponse (+ evidence_refs; status, error_code, profile + model id behind C-031) ── JSON now, SSE in Phase 7
```

No LLM ever routes, delegates or authorizes. The Master Orchestrator is code: it picks specialists by rule, passes
each its budget and allowlist, validates outputs, isolates failures and merges; the only LLM call at its level is the
final synthesis.

### 5.1 Effort tiers ("auto": effort only when needed)

| Tier | Router sends here when | Model work | Limits (initial; tuned from measurements) |
|---|---|---|---|
| R | out of scope, missing permission, not allowed, ambiguous branch | none (template) | — |
| S | one intent, entities resolved, one tool fits | tool called by code; 1 LLM call with that tool's result only; thinking off | 1 tool call, 1 LLM call, smallest output cap |
| M | intent clear but needs 2–3 tools in one domain, or the router is unsure | single-agent loop, only that domain's tool schemas (cuts the 10.2k-character fixed prompt); thinking off | ≤ 3 rounds, ≤ 4 tool calls |
| L | question spans domains (why + forecast + order) | orchestrator + specialists + 1 synthesis call; thinking only if the model profile allows and budget remains | depth 1, ≤ 3 specialists × (≤ 3 rounds, ≤ 4 tool calls), token caps per call and turn |

Every turn records its tier, so the benchmark (§6.2) reports quality, latency and tokens per tier.

### 5.2 Result statuses (missing data is never zero)

Every shaped tool result carries one status: `ok`, `partial` (some branches or days missing, listed), `stale`
(older than the freshness rule, with its date), `insufficient` (too little history), `no_data`, `not_available_yet`
(no backend), `error` (safe code). The answer states the status in words; such facts are labelled **Unknown**.

### 5.3 Failure isolation

A tool error, a timeout or an invalid specialist output affects only its own section. The turn still answers with what
is verified, marked partial, with a safe error code. No exception reaches FastAPI as a 500.

### 5.4 Observability (Phase 1)

One structured, redacted trace per request: request id, conversation hash, tenant, route + tier, model profile and
id, per LLM call (ms, prompt/completion tokens, stop reason), per tool call (name, status, ms, bytes in/out, rows
dropped by the scope check), verifier counts, total ms, outcome. Never the user token, never tool payloads at INFO,
message text off by default. Eval records keep the same traces; p50/p95 latency and tokens come from them.

### 5.5 Actions

T0 read · T1 draft (existing draft tool only: explicit request in the current message, one per turn, idempotency key,
never auto-retried, returned as a draft reference to confirm in the app) · T2 off until .NET signs a contract · T3 no
code path (the gateway refuses any `ToolSpec.kind` other than `read`/`draft`; a test pins it).

## 6. Phased plan (targeted tests while building; full suite + checkpoint at the end of each phase)

| Phase | Scope | Gate |
|---|---|---|
| **0 Baseline + plan** ✅ | `ASSISTANT_PHASE_0.md` (done 23 Dec, `e4fab50`; A8 eval open) | its acceptance list; **stop for Mohamed's review** |
| **1 P0 fixes + traces** ✅ code | TurnBudget + per-call time limits; safe error codes; output scope check; per-tool shaping + size cap + result statuses; forecast tool ≤ `HORIZON_DAYS`, target, label, AOV no interval; runtime context pinned in the runtime + a context check (script and eval pre-check; not in `/internal/health`, one long prefill per check) (G8); tool availability flags; page ∩ scope; tool-call caps and repeated-call reuse; read retry once, drafts never; `BE_LLM_ALLOW_EXTERNAL=false`; request traces (§5.4); stricter scorer; golden set v1 started (§6.2). Each finding first reproduced by a failing test (CLAUDE.md rule 3). Report: `docs/review/ASSISTANT_PHASE_1.md` | suite green, coverage ≥ 90% ✅; eval: security 100%, no leak, zero prompt truncation, p95 recorded (**tonight**) |
| **2 Evidence** ✅ code | ledger, placeholders, renderer, verifier, Observed/Inferred/Unknown, `evidence_refs`. Report: `docs/review/ASSISTANT_PHASE_2.md` | 100% golden KPI exact ✅ pipeline (model: **tonight**), ≥ 95% claims traceable (every surviving number traced by construction ✅; model rate **tonight**) |
| **3 Context Builder** ✅ code | page check, business date and branch profile through `calendar_context.v1` (stub), freshness, history-not-evidence; golden set v1 frozen (77 cases). Calendar tool wired (D5, §6.4), hidden until the forecast branch merges. Report: `docs/review/ASSISTANT_PHASE_3.md` | tests ✅; frozen set hash recorded ✅; single-agent baseline on v1 **tonight** |
| **4 Orchestrator + specialists** ✅ code, off | router tiers, orchestrator (code), 3 specialists, synthesis; multi-agent behind `BE_ASSISTANT_MULTI_AGENT` (off) | routing ≥ 90%, language ≥ 90%; **multi-agent beats the single-agent baseline (§6.2)** or stays off: **not measured, needs Qwen**. Report: `docs/review/ASSISTANT_PHASE_4.md` |
| **5 Action policy** ✅ | tiers, explicit intent, idempotency, one draft per turn | zero unauthorized actions |
| **6 Reports/files** ✅ design: `ASSISTANT_FILES.md` | design only until a .NET file contract exists | **own gate: stop for Mohamed** |
| **7 SSE** ✅ | progress events + the verified final answer only | same answer as JSON; deadline held |
| **8 Models** ✅ (brought forward, 23 Dec) | registry `config/models.yaml`, `python -m tools.models list|test|use`, `python -m eval.compare` on the frozen set → `eval/results/leaderboard.md` | brief's gates; any security failure rejects a model |
| **9 Handoff** ✅ | .NET docs after agreement, `make contracts`, review, `docs/review/ASSISTANT_REPORT.md` | **stop** |

### 6.1 Acceptance criteria and readiness labels

Release blockers at every checkpoint: any tenant/branch leak, any unauthorized action, any untraceable financial
number. Final gates: 100% golden KPI exact · ≥ 95% claims traceable · ≥ 90% routing and language · p95 < 60 s ·
forecast tool schema matches the engine (a test imports the engine's constants) · zero prompt truncation.

| Label | Means | Requires |
|---|---|---|
| **Mock Integration Ready** | the most this track can reach | all gates above on `mock_dotnet` + the eval's fake .NET; every .NET dependency labelled |
| Staging Integration Ready | not claimable here | real chat gateway and `/ai/tools/*`, C-034 enforced by .NET, contract tests against staging |
| Production Ready | not claimable here | production validation on a real tenant, PDPL review for any external model |

No document, commit or report calls the assistant production-ready or launch-ready on mock or eval results.

### 6.2 Golden set and single- vs multi-agent benchmark

- **Golden set v1:** `eval/golden/v1/` (cases + fake .NET fixtures shaped like the real contracts + `MANIFEST` with
  sha256). 60–100 cases: KPI lookups with golden values, comparisons, why/investigation, forecast, calendar (after
  merge), drafts, missing/stale/partial data, scope and injection, Arabic/English/mixed. Built in Phases 1–3,
  **frozen at the end of Phase 3**; changes only as a new version. Every reported number cites version + hash.
- **Golden set v2** (23 Dec): v1 unchanged plus 16 multi-domain cases; v1 had none, so the rule below could not be
  measured on it. `python -m eval.benchmark` runs both arms and prints the verdict.
- **Benchmark:** the same frozen set through (a) the single-agent path only and (b) the tiered router with
  multi-agent on. Report per tier and subset: pass rate, golden KPI exact, claims traceable, routing, language,
  security, p50/p95 latency, LLM calls, prompt/completion tokens per turn.
- **Rule to turn multi-agent on:** on the multi-domain subset its pass rate beats the single agent by ≥ 10 points,
  no other subset drops by > 2 points, security stays 100%, p95 stays under the budget. Otherwise it stays off.
  Mohamed can change these thresholds.

### 6.3 Contracts (pending .NET agreement; none built, none agreed)

Renumbered to avoid the forecast branch's C-015..C-020. IDs C-030..C-039 are reserved for this track.

| New id | Was | Change | Compatibility |
|---|---|---|---|
| C-030 | C-015 | forecast tool ≤ 14 days + `target` documented in §5 | we send a subset of what .NET accepts |
| C-031 | C-016 | `ChatResponse`: `status`, `error_code`, evidence items, proposed actions, profile + model id | additive; built behind a flag, off until agreed |
| C-032 | C-017 | branch context for chat (timezone, country, cutoff) | may be withdrawn if Phase 3 can read the branch profile from the tenant's latest snapshot (forecast branch C-016 fields) |
| C-033 | C-018 | `Idempotency-Key` on draft creation | optional header |
| **C-034** | C-019 | `/ai/results/*` reads with the user token are trimmed by .NET to the user's tenant and branches; latest run by default | **mandatory P0, release blocker**; the AI side checks again in code, never the LLM |

### 6.4 Calendar (read-only from the forecast track; nothing changed there)

Source: `fix/pre-launch-hardening` at `7d5f780` (unmerged), read with `git show`: contract
`ai/docs/contracts/CALENDAR_CONTEXT.md` (`calendar_context.v1`) and its implementation `ai/data/calendar_context.py`
(Task 16, 21 tests in `tests/test_calendar_context.py`):

- `calendar_context(branches: Sequence[BranchCalendarProfile], start: date, end: date, as_of: datetime,
  custom_events: Sequence[CustomEvent] = ()) -> dict[str, Any]`, at most 92 days, `as_of` timezone-aware.
- The assistant's tool is the forecast side's own wrapper: `TOOL_NAME = "get_calendar_context"`, `TOOL_SCHEMA`
  (`branch_ids` array ≤ 50, `start_date`, `end_date`, `include_days`), `run_tool(arguments, *, allowed: Sequence[
  BranchCalendarProfile], now: datetime, custom_events=()) -> dict`, errors as `{"error": {"code", "message"}}`
  (`invalid_arguments`, `invalid_range`, `unknown_branch`); output unchanged.

**Wired on 23 Dec (D5 decided by Mohamed): `agent/calendar_tool.py`, a thin adapter.** In the service, `branches` are
structured `BranchCalendarProfile` objects and the tool argument `branch_ids` holds ids, so nothing is renamed:

1. **Scope.** `UserContext.branch_ids` stays the authorization scope. The adapter turns it (sorted) into profiles and
   passes them as `allowed`; the model may only name one `branch_id`, checked by the gateway and again by the adapter.
2. **An in-process tool path** in the Tool Gateway, with the same permission, schema and scope checks. A crash or a
   coded error in the service is that tool's failure, never the turn's.
3. **Size.** The service's answer passes unchanged when it fits the 12,000-byte tool limit. A longer one loses its
   daily rows first (one branch and month is about 14 KB), then branches with one calendar are listed together; each
   step is a note to the model. On the real service, 50 Saudi branches over 92 days are 3.9 KB.
4. **Evidence.** Event dates and Hijri dates are quoted only as the service gave them; day, week and month positions
   never count as numbers. An answer that names an unannounced date without saying "expected" gets a note.

Until the forecast branch merges the service is `agent/calendar_stub.py` (coverage `none`) and the tool is hidden.
Tested against the real service in a trial merge tree (`dee0756` + `b303152`, 23 Dec): same output, same order rules.
**At the merge:** (a) import `data.calendar_context` in `agent/calendar_tool.py` and `agent/context.py` and delete the
stub; (b) take the tool out of `NO_BACKEND`; (c) fill `BranchFacts` from the C-016 fields (cutoff, schedules, closures,
payday) once .NET sends them: until then "is the branch open?" stays unknown, as the contract requires. (d) the forecast
branch adds `provenance.calendar_version`, which changes the golden sets' data fingerprint (`fixtures_sha256`), so
`tests/test_golden_set.py` fails until a new version records it (the model never sees that field). The only
conflicts are `CHANGELOG.md` and `CONTRACTS_CHANGELOG.md` (both branches add sections).

The contract text says `-> CalendarContext`; the code returns `dict[str, Any]` with that shape.

## 7. Decisions

Resolved 23 Dec: D1 orchestrator + specialists (C1) · D2 contracts proposed, pending agreement (C2) · D3 Mock
Integration Ready (C3) · D4 calendar interface read (C4, §6.4) · D5 a thin adapter maps `UserContext.branch_ids` to the
service's branch profiles; nothing is renamed (Mohamed, §6.4).

Open:
- **D6** Contract ids C-030..C-039 for this track (the forecast branch holds C-015..C-020); confirm or renumber at merge.

Defaults kept: one local branch with a commit per phase, no push; tools with no backend hidden from the LLM (eval
stories that used them expect an honest "not available yet"); Western digits in Arabic answers, as tools return them.
