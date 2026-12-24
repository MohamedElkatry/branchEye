# For the assistant session: the engines' results (not applied here)

`agent/` is owned by the assistant session, so this branch does not edit it. Changes it should make:

1. `agent/tools/catalog.py`, tool `get_alerts`: its severity enum is `["critical", "high", "medium", "low"]`, but the
   alerts result (C-040) uses `medium` and `high` only (`contracts.results.ALERT_SEVERITIES`; high is shown as
   "Critical"). A request for `critical` or `low` finds nothing. Proposed change (was drafted on this branch, then
   reverted):

   ```text
   from contracts.results import ALERT_SEVERITIES
   ...
   description="Current alerts (sales drop or spike, product decline, food cost %, waste %, forecast drift) with "
   "severity, threshold, estimated impact and evidence. Severity high is what the screen calls Critical.",
   input_schema={"type": "object",
                 "properties": {"branch_id": BRANCH, "severity": {"enum": list(ALERT_SEVERITIES)}}},
   ```
2. New result kinds the assistant may read once .NET serves them (each a `GET /ai/results/{kind}`, branch-scoped
   by .NET): `forecast-screen` (C-041), `root-causes` (C-042, hypotheses: say so), `action-plans` (C-043, drafts),
   `menu-engineering` (C-044), `weekly-summaries` (C-045), and the engines added later in this branch (listed in
   `docs/review/ENGINES_REPORT.md`).
