# Skills and tools in use

Updated every phase. A skill adds instructions and sometimes code to the agent's session, so every one is read before use and approved by Mohamed.

## Approved shortlist (16 Dec 2026, with the Phase A plan)

| Skill / tool | Publisher | Version / updated | Source | Status | Phases |
|---|---|---|---|---|---|
| GitHub MCP plugin | GitHub (official) | enabled on the account | Claude plugin directory | Enabled; **no access to the BranchEye-DT org** (404). GitHub reads in Phase A used the built-in browser instead | all |
| Engineering plugin (code-review, architecture, testing-strategy, deploy-checklist, tech-debt) | Anthropic | 1.2.1, updated 14 Dec 2026 | github.com/anthropics/knowledge-work-plugins (`engineering`) | Approved, **not installed yet**: install from the Claude plugin directory | reviews, ADRs, release checklist |
| code-review (`/code-review`) | Anthropic | 1.0.1, updated 28 Oct 2026 | github.com/anthropics/claude-plugins-official (`plugins/code-review`) | Approved, not installed. A Claude Code command, so useful when phases run in Claude Code | every PR |
| finecomb (read-only audit checklist) | community (lian-yue) | 0.1.4, updated 10 Oct 2026 | Claude plugin directory | Optional; read SKILL.md before first use | security reviews, Phases 0 and 2 |
| Agentic AI Engineering Framework | community (raoulbia-ai) | 0.1.23, updated 12 Dec 2026 | Claude plugin directory | Optional; read before first use | Tool Gateway and deadline, Phase 2 |
| claude-code-review-council | community (Vandal337) | 0.2.4 | Claude plugin directory | **Rejected**: privileged reach with a PreToolUse hook; overlaps the Anthropic plugins | n/a |

## Used in Phase A

| Tool | What it did |
|---|---|
| `uv`, Python 3.12.16 and 3.11.18 | 4 clean environments outside the repo |
| `ruff` 0.17.7 | lint clean; format check: 77 files would change |
| `pytest` 9.2.0 (junitxml, durations) | 4 full runs, 346 items each |
| `pip-audit` 2.10.1 | no known vulnerabilities |
| built-in browser (desktop app) | Actions, PR list and run annotations |
| Independent reviewer agent | re-checked every verdict in BASELINE.md (see PHASE_A_REPORT.md) |

No skill from the shortlist was used in Phase A: none were installed, and the phase made no code change to review.

## How Phase A ran (decision D5)

The prompt was written for Claude Code. Phase A ran in the Claude app with a shell on Mohamed's Mac. `/code-review`, `/security-review`, `/simplify` and hooks aren't available there, so reviews use independent reviewer agents. Format and lint hooks move to a committed `pre-commit` config in Phase 0, because `.claude/` is git-ignored at the repo root.
