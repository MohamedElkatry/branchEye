# Assistant Phase 0: baseline and plan

Approved by Mohamed on 23 Dec 2026, with the conditions in `ASSISTANT_AGENTS.md` §0. Branch `feat/assistant-agents`
(worktree `../brancheye-ai-assistant`), local commits only. **No runtime code changes in this phase.** The forecast
track's worktree and engine are not touched; its branch is read through git objects only.

## Scope

1. Record Mohamed's decisions and the acceptance criteria before anything else:
   `docs/plans/ASSISTANT_AGENTS.md` (plan, gates, readiness labels), this file, `docs/adr/0003-...md` (decision
   record), `CLAUDE.md` (rule 4 and assistant rules), `ARCHITECTURE.md` (§1, §7, §8, §9).
2. Log the assistant's contract proposals for the .NET developer as **proposed, pending .NET agreement, not built**
   (`docs/dotnet/CONTRACTS_CHANGELOG.md`, C-030..C-034).
3. Write the measured baseline: `docs/review/ASSISTANT_BASELINE.md`.
4. Keep the reproductions of G1–G8 as evidence: `docs/review/evidence/assistant-phase-0/` (scripts + outputs, mock
   and synthetic data only). Phase 1 turns each into a failing test before fixing it.
5. Run the local Qwen eval (tonight, by Mohamed, steps in `ASSISTANT_AGENTS.md` §2.1) and commit its results under
   `eval/results/`.

Out of scope: any change under `agent/`, `app/`, `clients/`, `contracts/`, `engines/`, `mock_dotnet/`, `eval/*.py`;
the golden set (Phases 1–3); any contract being marked agreed.

## Acceptance criteria

| # | Criterion | Check |
|---|---|---|
| A1 | Plan, Phase 0 plan, ADR, CLAUDE.md and ARCHITECTURE.md state the approved architecture and conditions C1–C4, R1–R7 | review of the diff |
| A2 | Readiness labels defined; nothing calls the assistant production- or launch-ready | `grep -ri "production ready\|launch ready"` shows only the label definitions and prohibitions |
| A3 | C-030..C-034 logged as proposed, pending .NET agreement, not built; C-034 marked mandatory P0 | `CONTRACTS_CHANGELOG.md` |
| A4 | Calendar interface taken from the forecast track, read-only; open points listed (D5) | `ASSISTANT_AGENTS.md` §6.4 |
| A5 | Baseline measured, with commands and versions; every number from a real run | `ASSISTANT_BASELINE.md` |
| A6 | G1–G8 reproducible from committed scripts; outputs committed; no secrets, no client data | evidence folder, gitleaks via pre-commit |
| A7 | No runtime code changed; full suite, ruff, format and mypy unchanged and green | `git diff --stat`, gates below |
| A8 | Local Qwen eval run and committed, with model id, digest, context and truncation count | `eval/results/` (**open until tonight's run**) |

Gates before the Phase 0 checkpoint: `BE_STRICT_SKIPS=1 pytest`, `ruff check .`, `ruff format --check .`, `mypy`.

## Stop point

At the end of Phase 0: stop for Mohamed's review. Phase 1 starts only after he says so.
