# BranchEye AI Assistant: final report, Phases 0-9 (23 Dec 2026)

**Status: Mock Integration Ready in code; answer quality not measured.** No capable model has run the golden set: the
Qwen download was stopped on Mohamed's word. Not production-ready and not launch-ready.
Branch `feat/assistant-agents`, local commits only, nothing pushed or merged.

## Phases

| Phase | Result | On by default |
|---|---|---|
| 1-3 Fixes, evidence, context | done (`ASSISTANT_PHASE_1.md` to `_3.md`) | yes |
| 4 Router, orchestrator, 3 specialists | done (`ASSISTANT_PHASE_4.md`) | **no**: `BE_ASSISTANT_MULTI_AGENT` |
| 5 Action policy | done | yes |
| 6 Files and reports | design only (`../plans/ASSISTANT_FILES.md`) | - |
| 7 Streaming, `POST /internal/chat/stream` | done; .NET chooses to call it | endpoint available |
| 8 Model registry | done (`ASSISTANT_MODELS.md`) | yes |
| 9 .NET handoff | C-030..C-036 written, contracts exported | C-031 fields off |

## Release gates

| Gate | Result |
|---|---|
| No tenant or branch leak, no unauthorized action | tests pass; .NET's own check (C-034) does not exist yet |
| Golden values exact, claims traceable | exact with a scripted model that uses the tags; **real model: not run** |
| Routing >= 90% | right on every golden case, but the 16 multi-domain cases and the router have one author; real wording unknown |
| Language >= 90%, p95 under 60 s | **not run** (the 45 s turn limit is enforced and tested) |
| Specialists beat the single agent by >= 10 points | **not run**, so they stay off |

## Action policy (Phase 5), in short

A purchase request draft needs the user's current message to ask for it, with the quantities in digits; one per message,
never retried. A request in unusual words or with "twenty" spelled out is refused with an example of how to ask. The
model's item code is not checked by us: .NET must reject unknown items, and the user confirms the draft.

## Assumptions (Mohamed agreed on 23 Dec; can change)

1. .NET stores and shows our insights and does not compute its own.
2. The model is self-hosted by default; an external provider is a setting that stays off.
3. No launch date in the code. `MILESTONES.md` (26-31 Jan) and `DOTNET_INTEGRATION.md` (23 Apr) still disagree.

## To do, in order

1. **Benchmark on a real model.** The partial Qwen file is kept and the pull resumes from it:
   `caffeinate -ims ollama pull hf.co/unsloth/Qwen3.8-27B-GGUF:UD-Q3_K_XL`, then
   `python -m eval.benchmark --profile qwen-local` (93 cases twice; writes the verdict).
2. **.NET agreement** on C-030..C-036. C-034 (results trimmed to the user's branches) is a release blocker.
3. **Merge with the forecast branch**: steps in the plan §6.4 (calendar service, tool visibility, golden fingerprint, two
   changelog conflicts). The trial merge used `b303152`; that branch has moved since, so repeat it.
4. Staging: contract tests against real endpoints, load test (one Ollama slot serves one request at a time).
5. PDPL review before any external model or file upload.
