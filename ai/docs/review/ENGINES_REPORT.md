# Engines report: Alerts and engines 2 to 12 (branch `feat/engines-launch`, local commits only, nothing pushed)

Date: 24 Dec 2026. Base: 9ddaa44 (PR #2 head, not merged). Launch is a normal day: no launch-date work. Ramadan, Eid and
the Saudi calendar are supported for any year, from the calendar tables (`data/occasions.py`), never hard-coded dates.

## 1. Commits and engines

| # | Engine | Contract | Result kind | Commit |
|---|---|---|---|---|
| 1 | Alerts | C-040 | `alerts` | 23abbaf |
| 2 | Forecast screen (+ Ramadan/Eid Planning Notes) | C-041 | `forecast-screen` | 80c3dc8, 8cc8968 |
| 3 | Root cause per alert | C-042 | `root-causes` | 8cc8968 |
| 4 | Action plan per alert | C-043 | `action-plans` | 8cc8968 |
| 5 | Menu classification (Stars, Plowhorses, Puzzles, Dogs) | C-044 | `menu-engineering` | 8cc8968 |
| 6 | Weekly summary | C-045 | `weekly-summaries` | 8cc8968 |
| 7 | Ramadan/Eid planning notes per branch | C-046 | `occasion-plans` | bbd4436 |
| 8 | Peak hours | C-047 | `peak-hours` | bbd4436 |
| 9 | Supplier price comparison | C-048 | `supplier-prices` | bbd4436 |
| 10 | POS vs ERP daily differences | C-049 | `reconciliation` | bbd4436 |
| 11 | Price elasticity and Expected Impact | C-050 | `price-elasticity` | bbd4436 |
| 12 | AI Strategic Assessment | C-051 | `strategic-assessments` | bbd4436 |

Not one commit per engine for 3 to 6 and 7 to 12: they share `contracts/results.py`, `connect/i18n.py`, the registry and
the docs, so splitting them would give commits that do not build or pass alone. Each commit passed the full suite.

## 2. Tests and checks

- Full suite on the final tree: **1022 passed, 22 skipped, coverage 96.35%** (gate 90%). ruff, ruff format and mypy clean;
  `python -m scripts.export_contracts` regenerated `contracts.schema.json`, `DATA_CONTRACTS.md`.
- Gates per commit: correctness review, security review and simplify on the diff; every real finding fixed with a test.
  Engines 7 to 12: 12 findings fixed (span clipped at the lookahead, empty baselines for Eid and the last ten nights,
  closed days counted as occasion days, previous-period guard, banker's rounding, ERP day after the last final POS day,
  zero vs zero, second day of a cancelling pair, mixed margin/revenue sums, missing table, duplicate item ids, stricter t).
- Leakage: nothing after the run's last day is used as an actual or a known price. Tenants are isolated per snapshot. No
  placeholder numbers: unknown is null (supplier saving without purchases, ERP gap on a one-sided day, elasticity
  without a price signal is `not_enough_data` with a reason).
- Remaining security issues: none found. Free text never reaches an i18n format string.

## 3. Figma fields: built and missing

Per-screen maps are in `docs/handoff/ENGINES_SCREENS.md`. Missing (not an AI job or no source):
- Avg Peak Prep Time / Prep Time: no source in any data contract (.NET would need order timestamps).
- Supplier rating, on-time delivery, payment terms, CR number: .NET's vendor master.
- POS sync logs, discrepancy resolution state and audit trail, New/Applied insight counts: .NET.
- Impact in SAR for actions other than price moves (needs a priced estimate per action).
- Plate-cost target and item launch dates (Menu Engineering "new items"), supplier invoices and stock levels (root causes).

## 4. Contract changes and what .NET must do

All proposed, additive, in `docs/dotnet/CONTRACTS_CHANGELOG.md` (C-040 to C-051; the reserved range was extended to C-059).
- Stores/endpoints for `alerts`, `forecast-screen`, `root-causes`, `action-plans`, `menu-engineering`, `weekly-summaries`,
  `occasion-plans`, `peak-hours`, `supplier-prices`, `reconciliation`, `price-elasticity`, `strategic-assessments`.
- **New data contract** `erp-daily-sales` and capability `erp_sales` (engine 10 does not run without it).
- Serve `items`, `suppliers`, `item-prices`, `purchases` (engine 9) and `labour-hours` (engine 8 staffing).
- Branch holidays and closures declared by .NET (engines treat `declared_closed` days as not the occasion's effect).
- `SummaryLine.kind` (C-045) gained six kinds (additive); `PeakHoursScope.previous_period` is nullable.

## 5. Decisions for Mohamed

1. Name: "Plowhorse" is used (the brief); "Workhorse" is the other common term.
2. The forecast error card label (MAPE vs WAPE) follows the engine's metric; confirm which the screen should say.
3. C-050/C-051 extended the reserved contract range to C-059.
4. The reconciliation tolerance (0.5%) is a documented default; confirm the business rule.
5. Elasticity: a suggestion needs |t| >= 2.5 and a positive impact over the whole 95% range; confirm the +-5% step.
6. No engine 7 existed in the original brief; it is defined by the 24 Dec Ramadan/Eid addendum.

## 6. Limitations and skipped simplifications

- Elasticity uses daily OLS (weekday-adjusted); the standard error ignores autocorrelation, so |t| >= 2.5 is used instead
  of 2. Days without sales are dropped, which biases toward 0 at high prices. Confidence says "medium"/"high" only.
- Ramadan/Eid dates are calendar estimates until a moon sighting; results say `expected` vs `confirmed`.
- Overlap days (Arafah/Eid al-Adha, last ten nights/Eid al-Fitr) give two notes.
- Skipped (no behaviour change, not worth the churn): a shared run-level calendar cache; vectorised calendar tags and
  groupby-once in forecast_screen/root_cause/occasion_plans; per-branch product_daily caching; the discounts mart pass.
- Strategic assessment calls `WeeklySummaryEngine._alert_lines` through an instance; make it a function when that file is next touched.
- `agent/` is not edited: `docs/handoff/ASSISTANT_ENGINES.md` lists what the assistant session should do (severity enum,
  new result kinds).

## 7. Trial merge (26 Dec 2026, scratch clone, nothing touched in the other worktrees)

Heads merged: `feat/engines-launch` (73d361a, now plus a resume note), `fix/pre-launch-2` (7db2440, forecast) and
`feat/assistant-agents` (201db28). All three start from 9ddaa44 or an ancestor of it, so the order is: engines, then
forecast, then assistant.

**Contract numbers: no clash.** Forecast C-020..C-028, assistant C-030..C-036, engines C-040..C-051 (each addendum
keeps its parent's number). No renumbering is needed.

**Step 1, engines + forecast:** 2 conflicts, both additive (keep both sides, in this order):
`ai/CHANGELOG.md` and `ai/docs/dotnet/CONTRACTS_CHANGELOG.md`. Everything else (contracts, i18n, anomaly engine,
export script, schema) auto-merged.

**Step 2, + assistant:** 8 conflicts.
- Additive docs, keep both: `CHANGELOG.md`, `CONTRACTS_CHANGELOG.md`, `.env.example`, `CLAUDE.md` (forecast's CI/skip
  sentence, then the assistant-track paragraph), `ARCHITECTURE.md` (forecast's publication bullet, then the assistant's
  "7. Assistant" heading).
- `scripts/export_contracts.py`: union of the imports (`InsightsResult` from forecast; `ChatProgress`,
  `ChatResponseDetails`, `EvidenceItem`, `ProposedAction` from assistant).
- `clients/dotnet_client.py` (forecast and assistant both rewrote the HTTP layer): one `_request` that does the
  forecast's error handling and the assistant's `kind`. `DotNetError(message, status=None, sent=True, kind="http")`
  keeps `retryable` (forecast) and `kind` (assistant); `_get` and `_post` take the assistant's `timeout`, and `_post`
  takes one `key` (the Idempotency-Key, C-022 for results, C-033 for actions); `call_tool` passes `key=idempotency_key`.
- `app/main.py`: forecast's async `/internal/runs` queue (`RUNS`, `run_status`, `Query`) plus the assistant's streaming
  chat and `llm_for`; `_answer` uses `with tenant_client(...)` inside the assistant's failure-isolating `try`.
- After the merge: `eval/agent_eval.py` builds `Insight` without `tenant_id`, which forecast C-023 made required: pass
  `tenant_id=TENANT`. Then `python -m scripts.export_contracts`, ruff, format and mypy (164 files) are clean.

**Full suite on the merged tree:** coverage 96.71%; **3 failures, all in the assistant's frozen golden set**
(`test_golden_set.py::test_the_frozen_cases_and_data_are_unchanged`, `::test_v2_is_v1_plus_frozen_multi_domain_cases`,
`test_release_gate.py::test_golden_v3_is_frozen_and_has_at_least_100_cases_in_both_languages`). Cause: the fixtures
fingerprint hashes the fake .NET's answers for `/ai/results/forecasts` and `/ai/results/insights`, and the forecast
branch added fields to both (C-020 `calendar_version`, C-023 tenant and run envelope), so the hash changed (checked per
endpoint; alerts, waste and kpis are identical). This is not caused by the engines branch. Fix belongs on the assistant
branch: its rule is never to edit `eval/golden/v1..v3`, so add a golden v4 with the new fingerprint (or make the
fingerprint ignore fields the assistant does not read) when it rebases on the forecast branch. Nothing was changed on
the other two branches.

**Engines branch needs no code change for any of this.** Merge order for the real thing: forecast PR #2 first, then
rebase engines (2 additive doc conflicts), then rebase assistant (the 8 above; the code recipe is in this section).

## 8. Recommended next task

Review this branch, then merge after PR #2. Then get .NET to serve `erp-daily-sales`, `labour-hours` and the supplier
datasets so engines 8 to 10 leave "no data" mode, and run the elasticity engine on real price history before showing
any Expected Impact to a customer.
