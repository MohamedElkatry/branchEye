# ADR-0003: Assistant = deterministic orchestrator + bounded specialists, with a direct single-agent path

Date: 23 Dec 2026 · Status: accepted (Mohamed, with conditions; plan `docs/plans/ASSISTANT_AGENTS.md` §0). Built in
Phases 1–4; the multi-agent path stays off until it beats the single-agent baseline.

## Context
The assistant is one tool-calling loop (`agent/loop.py`): the LLM picks among 14 tools for every question, up to 6
rounds, with no deadline, no evidence check at run time and no output-side scope check (gaps G1–G8 in the plan).
Questions differ a lot: "net sales of branch 5 last month" needs one tool, while "why did branch 8 drop, what does next
week look like, and what should I order?" crosses three domains. A local 27B model costs seconds per round, the chat
gateway allows 60 s, and the fixed prompt (rules + 14 tool schemas) is already ~10k characters per round.

## Options
1. **Keep one agent, fix its gaps.** Simplest. Every question still pays for all 14 tool schemas and an open loop;
   multi-domain questions stretch one context and one budget.
2. **An agent framework (LangChain, CrewAI or similar).** Rejected: a new dependency and abstraction over a 120-line
   loop, against CLAUDE.md rule 4, and routing that is hard to make deterministic or to test.
3. **An LLM that routes to sub-agents.** Rejected: routing becomes non-deterministic and costs an extra LLM round on
   every question.
4. **Code routes; bounded specialists work; one synthesis call merges.** A deterministic router sends each question
   to a tier: template answer, one direct tool, the single-agent loop with a domain's tools, or a code orchestrator that
   delegates (depth 1) to Analytics & Investigation, Forecast & Calendar and Operations (drafts only).

## Decision
Option 4, in plain Python inside `agent/`. Conditions, from Mohamed:
- routing deterministic; specialists bounded and task-specific; strict delegation, token, timeout and tool-call limits;
- a direct single-agent path for simple questions; model effort spent only when the question needs it;
- the multi-agent path must show measurable gains over a single-agent baseline on a fixed golden set, else it stays off;
- evidence-first answers (Observed vs Inferred), explicit missing/partial/insufficient data, failure isolation with
  partial answers, request-level observability (tokens, latency, tool-call traces);
- tenant and branch authorization enforced by .NET (C-034), checked again by the Tool Gateway in code, never by an LLM;
- calendar facts only through the forecast track's Calendar Context Service (`calendar_context.v1`).

## Consequences
- No LLM routes, delegates or authorizes. The LLM phrases answers, runs bounded specialist loops and writes one
  synthesis; numbers are rendered by code from the evidence ledger.
- `BE_ASSISTANT_MULTI_AGENT` stays off until the benchmark rule in the plan (§6.2) is met; the single-agent path is
  always available.
- More code paths to test: each tier and specialist gets its own tests, and the golden set is frozen before the
  comparison so the result can't be tuned after the fact.
- Results on `mock_dotnet` give at most **Mock Integration Ready**; release needs the real gateway, backend
  authorization, contract tests and production validation.
