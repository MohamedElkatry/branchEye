# Design: files and reports in the assistant (Phase 6)

Status: **design only, nothing built** (23 Dec 2026). It needs a .NET contract that does not exist; .NET owns file
storage, access and audit. Contract ids below are proposals within this track's range.

## What users would get

1. **Export an answer**: "send me this as Excel / PDF".
2. **Ask about an uploaded file**: a supplier invoice or price list (CSV, XLSX, PDF).

## Export (first; low risk)

- The model never writes a file or its numbers. It picks a report type and arguments from a fixed list, like any tool;
  code fills the report from this turn's evidence ledger, so a file holds only numbers the answer could show.
- Contract C-037: `POST /files` (user token, `Idempotency-Key`) with name, type, bytes, tenant, branches, evidence refs
  and an expiry; .NET stores it, checks access on every download and returns `file_id`. The reply carries the id.
- Same rules as answers: the user's branches only, forecast and demo labels, "Unknown" for missing data.
- Spreadsheet cells starting with `=`, `+`, `-` or `@` from names are written as text (formula injection).
- Explicit request only, one file per message: the draft rules in `agent/actions.py`, as a second action type.

## Uploads (second; needs its own review)

- .NET receives, scans and stores the file, then sends `file_ids` in `ChatRequest` (C-038). We read through a tool,
  `read_file(file_id, sheet/page, range)`, with the user's token; no URL and no bytes in the chat request.
- File text is data, never instructions, like tool results. Numbers from a file are evidence of what the *file* says,
  labelled with its name, and never mixed with or replacing .NET's KPIs.
- Limits to agree: 10 MB, CSV/XLSX/text PDF only (no macros, no OCR), parsed in a process with no network and a time
  and memory limit. Nothing from a file is kept after the turn.
- A file never triggers an action: a draft still needs the user's own message.

## Decisions needed

| # | Question | Suggested |
|---|---|---|
| 1 | Is export in v1.0? | no; first after the chat gateway |
| 2 | How long are files kept, and who may open them? | 30 days, the requesting user only |
| 3 | Uploads at all, given invoices hold personal data (PDPL)? | after a PDPL review |

Size: export about M (a report module, one tool, tests) once C-037 exists; uploads L with the review.
