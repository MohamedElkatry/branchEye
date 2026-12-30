# Changelog: BranchEye AI service

Changes to `.NET`-facing contracts are recorded separately in `docs/dotnet/CONTRACTS_CHANGELOG.md`.

## Branch `test/ai-full-check` (29 Dec 2026, from `feat/engines-five` b4a23c8; local commits, not pushed)

Every AI part tested as a user would, against numbers worked out from the raw rows (plan and the list of faults:
`docs/plans/AI_FULL_CHECK.md`; tests `tests/test_truth_*.py` on the hand-countable tenant `tests/mini_tenant.py`).
- **Inventory item names are plain text (30 Dec 2026, P1-4 of the review):** `engines/inventory/engine.py` copied an
  item's `name` and `unit` as the tenant wrote them, and `engines/recipe_bom/engine.py` its `unit`; they now pass
  through `clean_text` like the other engines' names (P1-12). Tests: `tests/test_engine_blockers_p12.py` (inventory and
  recipe_bom guards). The same code is on `feat/engines-five`. Still open: `params.item` is the raw `item_id`.
- **Inventory says what it does not know (30 Dec 2026, P2-6):** no purchases table means `on_order` is unknown
  (`null`, `params.on_order_unknown`), not 0; forecast demand without usage history means `safety_stock` is unknown
  (`null`, `params.safety_stock_unknown`), not a silent 0. C-068 addendum. Test: `tests/test_p2_inventory_unknowns.py`.
- **Data gate and marts.** A normal client is no longer refused: no waste, purchases or suppliers rows or module, only
  urgent purchases, an unlisted supplier, recipes of products not sold, or an optional column left out. Refused by name
  instead of crashing: a number sent as text, a day with a time of its own, a missing or misnamed date column. A day
  sent as `2024-03-01T00:00:00Z` is the day as written. Sales, orders, counts, waste and ERP rows dated after tomorrow
  are left out with a warning (a wrong device clock moved every window and left no alert to judge). Columns the
  contract does not know are named in a warning.
- **Inventory 0.2.0, recipe_bom 0.2.0, labour 0.1.1 (C-072).** Demand, use and staffing come from the branch's own
  complete days (`Marts.own_days`): a new branch or a POS gap read as a quarter of its true demand. Days missing since
  the count are unknown: same advice either way, or "count again". An empty shelf is a stockout whatever the lead time;
  grams a day are a demand; no negative quantity; exactly enough staff is enough.
- **Patterns 0.2.0, peak hours 0.2.0 (C-072).** The network row weights each branch to the whole window
  (`network_weights`): a day one branch did not send read as a weak day of the network, and a weekday most branches
  close on was missing. One product per master id; occasions per branch and its own calendar (a branch that opened before
  Eid read as an Eid effect); shares of what was sold; a stray order opens no trading hour.
- **Alerts 0.1.1, anomaly 0.1.2, product performance 0.1.1, root cause 0.1.1 (C-072).** "Checked" means its engine could
  judge the branch: under 57 days, around Ramadan, or with nothing to compare, the branch was reported clear and its open
  alerts were closed. A product decline must be 3 times what chance does: 0.28 false declines per unchanged branch
  before, 0.00 to 0.01 now (8 products); the price: a fall of 70% in a product selling 0.8 a day is found in 49% of
  branches instead of 78%, at 1.5 a day 87% instead of 99%, from 3 a day all of them as before. Waste causes per trading
  day.
- **Anomaly 0.1.3: the weeks after Eid are watched.** The usual level is the latest 8 comparable weekdays (at most 16
  weeks back), not the last 8 weeks, which Ramadan and Eid fill. Simulated Saudi branches without served forecasts: 74
  days a year without a verdict -> 16 (the first two weeks of Ramadan), a 60% fall after Eid found in 0 of 40 -> 34 of
  40, false events 1.25 -> 1.43 a branch and year. Outside those weeks nothing changes.
- **Weekly summary 0.1.1, recommendations 0.1.1 (C-072).** The biggest loss is the top alert and the first card (a loss is
  a negative number and came last); every branch with a critical alert is counted; stock, staffing and labour cards are
  not buried by menu ideas.
- **Forecast 0.16.1 (C-015).** A weekly day off nobody declared is marked `suspected_closure` for a client that sends
  opening hours and `data_until` too: it read as a normal open day with a forecast of about 0.
- **Supplier prices 0.1.1 (C-072).** A price of 0 is a price nobody filled in, not the cheapest one; a saving is 0 only
  when every purchase could be compared.
- **Tenants.** Published results read back from .NET that name another tenant are refused in one place
  (`DotNetClient.published_results`, `TenantMismatch`): only the alerts engine checked. Two clients with the same branch,
  product and order ids run in one process get exactly the results they get alone (`tests/test_truth_tenants.py`).
- **Metrics.** A percentage of zero net sales is unknown (it was infinite, which is not valid JSON); labour cost and
  labour % are unknown until .NET declares `labour_account_codes` (they were 0).

## Branch `feat/engines-five` (28 Dec 2026, from `fix/c055-graphify`; pushed, not merged)

The five planned engines are built, tested on synthetic data and **off by default** (C-067 to C-071; what .NET must
send: `docs/dotnet/DOTNET_INTEGRATION.md` §4.1). One commit each; tests `tests/test_patterns.py`,
`test_inventory_engine.py`, `test_recipe_bom_engine.py`, `test_labour_engine.py`, `test_recommendations_engine.py`,
`test_planned_engines_texts.py`.
- **patterns** (`BE_PATTERNS`): weekday index, day parts, channels, top products, past Ramadan/last ten nights/Eid
  against normal days of the same weekday, from the calendar tables for any year (no date in code).
- **inventory** (`BE_INVENTORY`): on hand, on order, days of cover, reorder point, suggested quantity capped by
  shelf life; signals `stockout_risk`, `over_ordering`. No longer needs the forecast (recipe_bom brings it when on).
- **recipe_bom** (`BE_RECIPE_BOM`): ingredient demand from the net-sales forecast and the recipes, waste risk.
- **labour** (`BE_LABOUR`): staff needed per hour for the forecast days vs usual staffing.
- **recommendations** (`BE_RECOMMENDATIONS`): ranked draft cards from this run's results; own kind
  `recommendations` (no longer `insights`).

## Branch `fix/pre-launch-3` (26 Dec 2026, from `fix/pre-launch-2` de91b2a; local commits, not pushed)

The owner's review of de91b2a: three items, one commit each. Report `docs/review/PRE_LAUNCH_3_REPORT.md`. Tests:
`tests/test_pre_launch_3.py`.
- **A. Failures go out as codes (C-029):** everything sent to .NET says a failure as `<CODE>: <ExceptionType>`, from
  the closed list in `contracts/failures.py`. That covers branch `reasons`, `run.warnings`, a selection's `reason`,
  and the run report's `warnings` and `quality_errors`. Never the exception's message: it can hold a value of the
  tenant's data or a path. A failed engine no longer puts a traceback in the run report (at de91b2a it sent
  `traceback.format_exc(limit=3)`, with absolute paths and source lines). The message and traceback are logged by
  the AI service (`brancheye.failures`, level WARNING), with `tenant_id` and `run_id`, including from spawned
  workers. A result .NET refuses is reported by its HTTP status, not .NET's body. Paths changed: the forecast's data
  check, branch failure, backtest, live fit, cold start, foundation models, optional targets and live accuracy; the
  orchestrator's engine failure and publish failure; the anomaly calendar; promotion, schedule and closure rows; the
  quality checks. Branch `reasons` and warnings read differently; no forecast number changes.
- **B. Engine 0.16.0: `BE_FORECAST_CALENDAR` is the one gate for every model's calendar inputs.** Until 0.15.1 the
  pooled LightGBM took the Ramadan, last-ten-nights, Eid and payday dummies whatever the flag said
  (`features_for(..., force=True)`). The `force` parameter is gone. With the flag off (the default, which stays) the
  pooled model's event columns are NaN, as for a branch whose calendar is unknown, so a branch without a calendar is
  forecast exactly as before. Its Hijri-lag and distance inputs, both off by default, are gated too. The points'
  `calendar_events` and `calendar_status` (C-027) are shown whatever the flag says. **Forecast numbers change** where
  the pooled model takes part (served, or in the selection) for a branch with a known country or declared holidays:
  before/after on the dev benchmarks in `PRE_LAUNCH_3_REPORT.md`. Model selection logic is unchanged. Tests:
  `tests/test_forecast_calendar_gate.py`. With the flag off, moving Ramadan and Eid by announcement changes no
  forecast value, per-branch or pooled, serial or in the workers; the three pooled tests fail on de91b2a. With it on,
  the same move reaches ETS, Theta and the pooled model, and never the baselines.

## Branch `fix/pre-launch-2` (24 Dec 2026, from `fix/pre-launch-hardening` 9ddaa44; local commits, not pushed)

The rest of the launch fix list, one commit each; contract changes in `docs/dotnet/CONTRACTS_CHANGELOG.md`
(C-021, C-023 to C-025); report `docs/review/PRE_LAUNCH_2_REPORT.md`. Tests: `tests/test_pre_launch_2.py`.
- **Insights (C-023):** `Insight` carries `tenant_id`, and the tenant is part of `insight_id`, so the same finding
  in two tenants never shares an id. The `insights` result is now `InsightsResult` (the `EngineRun` envelope like
  every other result, then `items`); a document holding another tenant's insight is refused before it is sent.
  Insight builder 0.2.0. Every insight id changes once.
- **Anomaly 0.1.1:** a day's `expected` is the published forecast with the latest training cutoff before that day,
  whatever order .NET returns the results in (it was the last one read: newest-first served the oldest forecast); a
  rerun with the same cutoff is decided by the later `run.created_at` (UTC), then `run_id`.
- **Asynchronous runs (C-024):** `POST /internal/runs` answers `202` with a `run_id` at once and the run goes on in
  a background thread (`app/runs.py`); `GET /internal/runs/{run_id}?tenant_id=` reports `queued`, `running`,
  `finished` (with the unchanged run report) or `failed` (with a code: `dotnet_error`, `tenant_mismatch`,
  `internal_error`). A second run of a tenant that is queued or running is refused with `409`; a run of another
  tenant, or one this container does not know (restart), is `404`. `DOTNET_INTEGRATION.md` §7 rewritten (192
  branches take over 90 minutes; it said 10). The container smoke test posts, then polls.
- **Outcome `no_forecast` (C-025):** a run where nothing failed but the forecast engine ran and produced no point (no
  branch with enough recent history) said `completed`; it now says `no_forecast` (failures still decide first, and
  it wins over `nothing_to_do`). The orchestrator records which engines it really ran (`RunReport.ran`), so a
  forecast skipped for missing data or not asked for changes nothing. The forecast engine is untouched.
- **CI runs the demo tenant's end-to-end tests and the foundation extra:** without the git-ignored demo files, 102
  tests skipped on CI. `tests/conftest.py` now writes a seeded SYNTHETIC stand-in (`tests/synthetic_coffee_chain.py`:
  the same files, columns and branch ids, every number generated, the planted stories kept) to a temporary folder and
  points the mock at it (`BE_MOCK_DATA_DIR`) when the real files are absent; with them present nothing changes. On a
  data-free checkout 86 of the 102 now run; the 10 that compare with the real file's reference metrics, and 6 that
  check its exact facts (now marked `needs_real_demo_data`), still skip there and run wherever the data is. New CI
  job `test-foundation` (Python 3.12, `--extra foundation`, Hugging Face offline: no weights downloaded) runs the
  suite with torch, Chronos and TiRex installed.
- **C-021 written in full** (`CONTRACTS_CHANGELOG.md`): the shadow forecast storage Mohamed assigned to .NET on 23 Dec
  (`forecast_shadow.v1`: endpoint, every field, isolation, idempotency, retention, acceptance tests); the handoff
  `docs/handoff/FORECAST_SHADOW.md` is copied from `feat/chronos3-shadow`. Documentation only: nothing is published.
- **One run at a time per container (C-026):** every run waits in one queue and takes one process-wide slot
  (`app/runs.py`, `RUN_SLOT`), so two forecasts never run side by side in one process (each already uses every core);
  at most `BE_MAX_QUEUED_RUNS` (50) wait, one more is refused with `429` and `Retry-After`. The image starts one
  uvicorn process (`--workers 1`).
- **Forecast 0.15.1, Eid and the last ten nights flagged on every point (C-027):** `calendar_events` (`ramadan`,
  `last_10_nights`, `eid_al_fitr_eve`, `eid_al_fitr`, `eid_al_adha_eve`, `eid_al_adha`) and `calendar_status`
  (`expected` / `confirmed`), for any year, Hijri-calendar countries only, as known when the run was issued. The
  numbers do not change (version bumped because the points carry new fields). The policy (what adjusts the number on
  those days and what only flags it) is written in `docs/CALENDAR.md`.
- **Moon-sighting overrides from config (C-028):** `BE_CALENDAR_OVERRIDES` names a file the operator mounts (same columns
  as `data/calendars/sa_overrides.csv`), read after the bundled table, so an announcement counts without a new image;
  the latest announcement of a month wins, point in time as before. Every row is checked (`python -m data.calendar
  check FILE`); a missing or invalid file makes `/internal/health` answer 503 and never feeds a forecast.
  `calendar_version` hashes it. Runbook: `docs/runbooks/MOON_SIGHTING.md`.
- **`BE_FORECAST_CALENDAR` stays off (recommendation, not flipped):** re-measured on 0.15.1, dev windows only (public
  benchmarks, not client accuracy): relative MASE Sandwich −0.31%, Recruit +0.35%; holiday weeks worse on both
  (+0.44%, +0.62%; paired 95% intervals include 0). Fails §11.2 as in 0.8.0; neither dataset has Ramadan or Eid.
  Proposal: decide per tenant on its own backtest once it has a Ramadan and both Eids. `docs/review/CALENDAR_DEFAULT.md`.
- **A crashing data check excludes only its branch (launch audit A1, 26 Dec):** the parallel path checked every branch
  before any isolation, and `safe_forecast_branch`'s handler ran the same check again, so one branch whose
  `check_branch` raised failed the whole tenant. All three calls now go through `data_checks.safe_check_branch`: the
  branch is excluded with `forecast failed: data check failed: <error>`, the others are forecast unchanged, and a check
  crashing on every branch still fails the run visibly. No change to any forecast number. *(26 Dec, pre-launch 3:
  the reason is now `forecast failed: DATA_CHECK_FAILED: <ExceptionType>`, C-029. The commit message of de91b2a says
  "All three failed before the fix": true, but only the parallel test failed for the defect; the serial and
  every-branch tests failed for test-side reasons. See `PRE_LAUNCH_2_REPORT.md`, row 13 correction.)*

## Engines for launch, unreleased (branch `feat/engines-launch`, from `fix/pre-launch-hardening` 9ddaa44; not merged)

Review report: `docs/review/ENGINES_REPORT.md`; screen field map: `docs/handoff/ENGINES_SCREENS.md`. Forecast numbers are unchanged by this branch.

- **Alerts engine (`engines/alerts`, C-040, on: `BE_ALERTS=0` switches it off).** Publishes one `AlertsResult` per run
  to `POST /ai/results/alerts`: sales drop / spike (from the anomaly engine's unusual days), product decline (product
  performance), food cost % and waste % over the last 7 final days, forecast drift (live accuracy, when on). Each
  alert has type, severity, notify (bell), branch, value, threshold, period, a one-line reason key, an estimated
  impact in the reporting currency only where it can be counted (`impact_basis`, labelled estimate) and provenance.
  Thresholds come from the tenant (`GET /ai/data/alert-thresholds`, proposed, read only when capabilities list
  `alert_thresholds`), else documented defaults (`threshold_source: default`). The anomaly engine no longer claims
  the `alerts` result kind (it never published one). Each alert also carries `category`, `title_key`,
  `calendar_context` (`ramadan` / `holiday`) and `provenance.data_sources`; the result lists `types_evaluated`.
- **Forecast screen (`engines/forecast_screen`, C-041, on: `BE_FORECAST_SCREEN=0` switches it off).** Publishes one
  `ForecastScreenResult` per run from the served forecast only: per branch and for the network, the first forecast
  day's sales and orders, vs weekly average, next 7 days vs prior 7, the 14-day table with day status and tags (peak,
  quiet, weekend, payday, declared closed, suspected closure), Planning Notes as i18n keys, and the error card from
  the engine's live accuracy (WAPE 1-7 days; `collecting` below 28 scored days, `off` when live accuracy is off),
  never the design's placeholder. No Ramadan or Eid notes or tags (launch scope).
- **Engines 7 to 12 (C-046 to C-051), each on unless its `BE_*=0` switch is set.** Occasion plans (Ramadan, Eid and the
  Saudi calendar, expected vs confirmed, from the calendar for any year), peak hours with a staffing suggestion,
  supplier price comparison (replaces the planned stub), POS vs ERP daily differences with hypotheses (needs the new
  `erp-daily-sales` data contract and `erp_sales` capability), price elasticity with Expected Impact only where the
  data supports it, and the strategic assessment built from delivered results. Details and the .NET list:
  docs/dotnet/CONTRACTS_CHANGELOG.md.
- **Weekly summary (`engines/weekly_summary`, C-045, on: `BE_WEEKLY_SUMMARY=0` switches it off).** A few lines per
  branch and for the tenant, built only from the result documents this run delivered to .NET (new
  `RunContext.unpublished`, set by the orchestrator when a publish fails). No number of its own; a missing source
  leaves its line out.
- **Menu engineering (`engines/menu_engineering`, C-044, on: `BE_MENU_ENGINEERING=0` switches it off).** Per branch and
  for the network over the last 28 final days: each item's units, price, unit cost, margin and Kasavana & Smith class
  (star, plowhorse, puzzle, dog), plus the KPI-card figures. An unknown cost gives no class. The "plowhorse" name waits
  on Mohamed (the design says Workhorse).
- **Action plans (`engines/action_plans`, C-043, on: `BE_ACTION_PLANS=0` switches it off).** One draft plan per
  current alert: an action per root-cause driver and one for the alert itself, each with a check (metric, target,
  the day from which to judge). Deterministic texts, English and Arabic; nothing is executed or sent.
- **Ramadan, Eid and Saudi events on the forecast screen (C-041 addendum).** `data/occasions.py` turns the calendar
  tables into dated spans (Ramadan, the last ten nights, Eid al-Fitr and al-Adha, Arafah, Founding and National Day,
  school holidays) for any year, `expected` until the start is announced and `confirmed` after (Saudi branches).
  The screen tags those days and adds a planning note per span. No date is written in code.
- **Root cause (`engines/root_cause`, C-042, on: `BE_ROOT_CAUSE=0` switches it off).** Publishes one
  `RootCausesResult` per run: for each current alert the most likely drivers, always labelled a hypothesis to verify,
  each with the numbers behind it (value, baseline, period, source), a share of the change where it splits additively
  (orders vs order value; food cost mix vs rate) and a confidence. A level that did not change is said to be standing,
  not given an invented cause; a period with Ramadan or Eid days says the season first. Data only up to the alert's
  last day.
- **Product performance:** `product_decline` details gain `ramadan_shift` (the two 28-day windows differ by 25% or
  more in Ramadan days: the decline may be the season), `net_sales_now`, `net_sales_before`, `qty_before`.
- **Quality gate:** a tenant setting dataset (`alert-thresholds`) is read into its contract's types and checked, but
  never blocks the engines. Sales drops / spikes are current alerts only when they end in the branch's last 7 final
  days (code review: the first run would otherwise ring the bell for 13 weeks of history).
- `agent/` is untouched: the `get_alerts` tool's severity enum change is a handoff (`docs/handoff/ASSISTANT_ENGINES.md`).

## Engine 0.15.0, unreleased (branch `fix/pre-launch-hardening`, from `ai/main` b14d8d3; pull request for review, not merged)

**What changes in the output, against 0.14.0** (defaults unchanged: foundation + bias on, weekday intervals on,
`BE_FORECAST_WORKERS=auto`, calendar and cleaning off; Rule 7 unchanged):
- **Schema (additive, C-015):** every forecast point carries `day_status`. `model_version` reads `<model>@0.15.0`.
  The output hash changes on every run because of these two.
- **`config_hash` changes:** new entries `data_checks.MAX_DAYS_BEHIND`, `calendar_tables` (calendar version, F14),
  `foundation.cross_learning` and `foundation.chronos_batch_size` (both the values 0.14.0 used implicitly).
- **Numbers change only in these cases:** a branch with 14+ open days without usable sales before its source's
  confirmed date, or whose source is 14+ days behind the tenant, is excluded instead of forecast into the past (F7);
  a branch with several sales sources is complete only up to the earliest live `data_until`, a history import 14+
  days behind having ended (F10); a day with a sale before the declared opening can now be `partial` (F12); a declared closure
  date on a model-served branch is labelled `declared_closure` (its point was already 0); in a parallel run, a
  branch that failed or a dead worker no longer stops the others (F1, F2); an optional target or live accuracy
  that fails no longer discards net sales (F5, F6); a broken torch install leaves the foundation candidates out
  instead of failing the run (F3).
- **Branches in Kuwait, Qatar, Bahrain, Oman and Jordan** get Ramadan and Eid inputs (decision 2, F8): their
  forecasts change (per-country numbers in the decision 2 entry below).
- **No number changes from F9 today:** `data/calendars/sa_overrides.csv` holds only the observed 1447 starts, which
  equal Umm al-Qura (entered 23 Dec 2026, below), so Egyptian and Emirati branches got no different date before or after. What changes is what happens once an operator
  enters a Saudi announcement: before, it also moved Egyptian and Emirati calendar inputs (the pooled model takes the
  calendar whatever `BE_FORECAST_CALENDAR` says); now it moves Saudi branches only. That row now also changes the
  config hash (F14).
- **Unchanged:** every other branch's points, intervals, selected model and scores on single-source tenants without
  the cases above (the existing serial = parallel equivalence tests and the full suite pass unchanged).

### PR #2 review (Graphify, 12 findings) and service hardening (23 Dec 2026), each fixed with a failing test first
Tests: `tests/test_pr2_review.py` (the review), `tests/test_service_hardening.py` (the service). No production
forecast number changes: the Sandwich development benchmark rerun on this code matches 0.14.0 at production defaults
row for row (3,360 rows: points, bounds, served models), and synthetic 126/126 and demo 42/42 are identical. Full
suite 903 passed, 22 skipped, 0 failed (95.72%).
- **The holdout result stands:** the review warned that amounts like "Rp 1.500,00" would be misread. All 53,820 net
  sales in the approved holdout file are plain decimals (checked read-only on the saved file; the parser matches a
  plain float conversion on every row), so the −9.3% / −9.9% results were computed on correct amounts.
- **Calendar Context Service:** the latest known version of a custom event now decides where it applies (a version
  that drops a branch removes it there); a cancelled event stays listed but is never active on its days.
- **Weekly closures (switch off):** a date's one-offs apply in the order they were declared, never in row order; an
  `open` exception reopens a scheduled closure only from its declaration (`Closure.revoked_on`), so a backtest from
  before still sees it.
- **Promotions (switch off):** inputs cover only the requested days, not every day between the first and the last.
- **Holdout tools (eval):** amounts must be plain numbers (an accounting "(500)" is −500); anything else stops the run
  instead of being misread or counted as 0. The single-run marker is created atomically before the verification
  (an overlapping second call is refused; a failed verification leaves the run unused).
- **Interval diagnostics:** a closure comes only from the declared status, never from a 0 forecast alone; bootstrap
  blocks are cut by target day (blocks of origins 14 days apart overlapped by 7 days); a `|` in a group name no longer
  breaks a table. Recomputed: Sandwich sandwich-2 0.647 (0.544–0.765, was 0.518–0.771), every ten-store interval
  unchanged; holdout coverage 0.819 (0.756–0.874) and its comparisons (`docs/plans/NEW_HOLDOUT_PROPOSAL.md`).
- **CI:** the foundation test stubs chronos and tirex2 so only the torch import decides (it failed on CI, which has
  no foundation extra); the test job's limit is 35 minutes (3.11 was cancelled at 20) and lists the 25 slowest tests.
- **The internal key:** the built-in dev key is refused unless `BE_ENVIRONMENT=dev`; the image sets
  `BE_ENVIRONMENT=prod`, where the service does not start without a real key; keys are compared in constant time.
  The CI container smoke tests run with `BE_ENVIRONMENT=dev`; the health check runs in production mode with a
  random key.
- **Publication:** a result that gets no answer or a 5xx from .NET is retried with backoff (1, 2, 4 s); one that still
  fails is recorded (`RunReport.unpublished`, a warning, outcome `partial`) and the other engines go on, where one
  failure used to stop the run.
- **The .NET client:** a timeout, a network failure, an HTTP error or a body that is not JSON is a `DotNetError` with
  its status; the client closes the connection pool it opened (the run and chat endpoints use it as a context
  manager).
- **Graphify's second review (71b7fbf), fixed:** a retry could store a result twice (a timeout after .NET stored it):
  only failures .NET certainly did not process are retried now (never sent, 408, 429, 503; 429 and 408 were
  treated as permanent before), and every result POST carries an `Idempotency-Key` (proposed C-022; the mock honours
  it). The image smoke tests run in production mode with a random key, as shipped. The cgroup reads are bounded.

### In-session code review (high) and security review (23 Dec 2026): 10 findings, all fixed with a failing test
Each finding was reproduced by a test in `tests/test_hardening_code_review.py` that failed before its fix.
- **F7 measured from the wrong day (1):** "behind" used the trained cutoff, which counts declared closed days as known,
  so a branch with a declared closed weekday that stopped selling 40 days ago was still forecast. Now 14 **open** days
  from the last day with **known sales** (usable, or set aside by the cleaning: a lasting drop still trades); declared
  closures never count either way (a renovation is not a stopped branch).
- **A stalled source was never flagged (2):** with the source's own `data_until` 40 days old, "behind" came out 0 and
  the branch was forecast into the past. Now a source 14+ days behind the tenant's present is excluded with the
  reason. The tenant's present (`data_checks.tenant_until`, set once per run on `BranchMeta.tenant_until`) is the
  latest last-sold day over the branches, each capped at its source's `data_until` and at the day after the snapshot
  was taken.
- **One future-dated line made every unconfirmed branch `stale` (5):** the unconfirmed check now measures against
  the same tenant's present, so a line dated after the snapshot was taken moves nothing.
- **A lagging live source was treated as ended (6):** only a history import (`kind: "file"`) 14+ days behind has
  ended; a live source that lags holds completeness back (run warning names it).
- **Weekly closures crashed on an empty date (3)** (switch off): pandas' NaT is now empty; the per-version work stays
  inside its `try`; a closure with an empty `declared_on` is kept, known only from its own date.
- **A confirmed Ramadan record carried an estimated end (4):** a `confirmed` event now needs every date it spans
  announced (Ramadan and its last ten nights also need 1 Shawwal); until then the expected record stays.
- **Promotions read 0 where nothing is known (7)** (switch off): no contract declares promotions complete yet, so a
  horizon day without one is unknown (NaN), never 0 (CLAUDE.md rule 6).
- **Interval diagnostics left out every 0 forecast as closed (8):** with `day_status` or `method` present, only a
  declared closure is `closed`; a 0 on a day that sold is a miss.
- **The holdout guard took effect only once results were written (9):** opening now leaves a `.started` marker; a
  failed run cannot try again.
- **The calendar tool let a second tenant raise (10):** it returns `tenant_mismatch`, naming no other tenant's id.
- **Numbers:** change only for the F7 and F10 cases above (stale branches and sources, lagging live sources);
  numeric parity with 0.14.0 rerun after the fixes: synthetic 9-branch tenant 126/126 and demo tenant 42/42 points
  identical, same served models and statuses (foundation off).
- **Security review:** no high- or medium-severity vulnerability in the PR's 58 files (calendar tool scoping, the
  spawn pool's pickled state, Chronos-3 batches within one tenant, cgroup parsing, file reads); its one hygiene note
  (a research-only Rossmann figure in `docs/handoff/PROMOTIONS.md`) is fixed. Note for the assistant wiring:
  `TOOL_SCHEMA` declares `branch_ids`, which the gateway reserves; pass the user's scoped branches as `allowed`.

### After the gate, at Mohamed's request (23 Dec 2026; nothing here is based on the holdout result)
- **Observed Saudi 1447 month starts entered** in `data/calendars/sa_overrides.csv`, each with its official source
  (Supreme Court determination, published by SPA): 1 Ramadan **18 Feb 2026** (Royal Court statement,
  spa.gov.sa/en/N2516805); 1 Shawwal **20 Mar 2026** (crescent not sighted on 29 Ramadan, so Ramadan had 30 days;
  spa.gov.sa/en/N2541040); 1 Dhu al-Hijjah **18 May 2026** (Arafat 26 May; spa.gov.sa/en/N2587986). The pages show no
  announcement time, so each row uses the end of the announcement day (Riyadh), the conservative choice. All three
  equal Umm al-Qura: **no forecast or anomaly input changes** (verified: the calendar frame differs only in its
  `status` and `source` columns on those 88 days, and neither the forecast's calendar features nor the anomaly engine
  read them). The Calendar Context Service now returns those days as `confirmed` (observed) with the source, beside
  the `expected` (calculated) records it always keeps, and the 1447 maintenance warnings are gone. The calendar
  version is part of the config hash, so the engine key moves from `0.15.0-aad028fd-89e1c05e` (frozen for the
  holdout) to `0.15.0-a99a0923-89e1c05e`; the holdout's numbers still describe this engine because no input moved.
- **Hourly forecasting is unsupported in 0.15.0** (review finding F11, not fixed): with the production calendar
  setting the hourly split has no Ramadan or Eid day classes; it stays off, unpublished and unused. Conditions for
  supporting it: `docs/FORECAST_ENGINE.md` (hourly split).
- **macOS crash investigated** (development machines only; not fixed in code): torch and LightGBM in one process
  hang or segfault on macOS because three copies of the LLVM OpenMP runtime load together. Workaround (one runtime,
  every reproduction passes) and the evidence that Linux is not affected: `docs/FORECAST_ENGINE.md`, install and
  deployment.

### Final gate: the new holdout, run once (23 Dec 2026)
- Indonesian food-and-beverage POS data (Mendeley `kcgf45y24m` v2, CC BY 4.0), approved by Mohamed as the new final
  holdout; protocol, guard and checksums committed before the download; key frozen at the gate
  (`0.15.0-aad028fd-89e1c05e`); one run (PUBLIC_BENCHMARK, out of time; 3 outlets, 966 rows, 10 Apr–24 Sep 2025):
  engine as served −9.3% relative MASE against seasonal naive (CI −14.6 to −4.7); **Chronos-3 alone −9.9% against
  the engine** (CI −14.9 to −5.0); intervals calibrated (0.819).
- **Deviation:** origins started at the harness's 98 days of history, not the protocol's 56, so Ramadan and Eid
  al-Fitr were not forecast; the dataset is now opened (any later use is `CONTAMINATED_REUSE`). Nothing was rerun
  or changed because of the result. Details: `docs/plans/NEW_HOLDOUT_PROPOSAL.md`, `docs/review/PRE_LAUNCH_FINAL_REPORT.md`.

### Independent review of this branch (22 Dec 2026): 7 findings, all fixed with a test that failed before
- **History import + live POS excluded the branch (high; F10 + F7):** completeness took the earliest `data_until`
  over every sales source, so a CSV history confirmed to June made every later day `partial` and F7 excluded the
  branch. Now only LIVE sources count: a source more than `MAX_SOURCE_LAG_DAYS` (14) behind the most advanced has
  ended and owes no later day. Two live sources with normal lag still give the earliest date (F10 kept).
- **One future-dated line skipped the whole tenant (high; F7):** the snapshot's last day is the latest line of any
  branch, so one line dated 30 days ahead put every branch "30 days behind". F7 now excludes only when the source
  confirms completeness, measured against its own `data_until`; unconfirmed, it is `stale` with a warning (as the gap
  rule). A branch that stopped selling is still excluded when its source confirms the days.
- **A source without `data_until` switched off the partial-day protection (medium; F10):** it is now left out: it
  neither confirms nor holds back completeness. Both kinds of left-out source are named in the run's warnings.
- **Schedule versions were added up, never superseded (switch off):** each date now follows the latest-published
  version covering it, as the Calendar Context Service does.
- **Publication times read in their own UTC offset (switch off):** closures and promotions now use the branch's
  business date (its zone); promotions are known to the end of the snapshot's last day in that zone.
- **The Hijri country policy was missing from the config hash with the calendar switch off:** `calendar_policy`
  added (the pooled model uses it whatever the switch says).
- **A test claimed three years and checked one quarter:** the calendar parity test now covers 2025–2027 (1,095 days)
  with an announced month.
- Tests: `tests/test_hardening_review_fixes.py` (5), `tests/test_forecast_day_states.py` (3 rewritten, 1 new); all 8
  fail on 6a11cc9. The reviewer's reproduction scripts give the corrected outcomes.

### Decision 2 (Mohamed, 22 Dec 2026): the forecast's calendar inputs follow the Calendar Context Service; F8 fixed
- `calendar_features.HIJRI_COUNTRIES` and the announcements that apply now come from `data/calendar_context.py`:
  Saudi Arabia official, Egypt, the UAE, **Kuwait, Qatar, Bahrain, Oman and Jordan** on the unverified Umm al-Qura
  fallback. The last five got no Ramadan or Eid in the forecast before (F8). A parity test shows the forecast's
  Ramadan and Eid days equal the service's event days for all eight countries over 2025–2027.
- **Numbers change** for branches in KW, QA, BH, OM and JO: the pooled LightGBM (on by default) gains their Ramadan and
  Eid inputs, and so do the per-branch models when `BE_FORECAST_CALENDAR=1`. Saudi Arabia, Egypt and the UAE keep the
  same inputs (same table, same announcements). Per-country before/after: next entry.
- An announcement written without a UTC offset is read as Riyadh time (it stopped every forecast with an error in
  the first service version; the date-only reader before accepted it).
- Tests: `tests/test_calendar_context.py` (+10: the 8-country parity, a country outside the policy, the offset rule).

### Tasks 10 and 11: planned promotions and weekly schedules, AI side, switches OFF (C-017, C-018)
- `engines/forecast/schedules.py` (`BE_FORECAST_WEEKLY_CLOSURES=0`): reads the proposed `schedules` and `closures`
  tables and turns every scheduled closed weekday, and every one-off closure, into a DATED declared closure from
  its effective date, declared at its publication: the engine's existing point-in-time closure rules then apply
  (a backtest before the publication never sees it; the forecast day says `declared_closed`). An `open` exception
  removes that day's closure; a cancelled one-off removes nothing. Invalid rows are dropped with a warning.
- `engines/forecast/promotions.py` (`BE_FORECAST_PROMOTIONS=0`): validates promotion versions, keeps per promotion the
  latest version published by the origin (a cancellation removes it), never uses a backfilled promotion for its own
  days, and gives daily known-future inputs; without the data the answer is unknown, never "no promotion". Even on,
  **no model uses them yet** (in-process `data["promotions"]` only): that needs promotion data to evaluate.
- Off: numerically identical output even when the snapshot carries the tables (same output hash and config hash,
  test). On: the switch enters the config hash.
- **Reproduction of the review's weekly inflation (SYNTHETIC_TEST_ONLY):** one synthetic branch with no sales on
  Fridays, undeclared: the served model (`weekday_mean_4w`) forecast a normal Friday (15,471) and the 14-day total was
  **16.9%** above the same run with the Friday declared closed (point 0, `declared_closed`). The review reported about
  17% on 32 public retail shops; this reproduces the mechanism, not that figure.
- The datasets are not in `contracts/data.py` yet (C-017 and C-018 are pending .NET); the consumers read the tables
  when a snapshot carries them. Tests: `tests/test_forecast_schedules_promotions.py` (11),
  `tests/test_forecast_schedules_promotions_engine.py` (3).

### Task 9: forecast provenance and the original-issue rule for accuracy (C-020, additive)
- `provenance.calendar_version` (C-020): the calendar tables' version, so a forecast says which calendar it used.
- F13: `provenance.libraries` adds `torch`, `chronos-forecasting`, `tirex-2` when the foundation models are on.
- **Live accuracy scored a replacement:** two results for the same branch and cutoff (a retry, a calendar re-run):
  the last one in the store's list was scored. Now the forecast **originally issued** (earliest `run.created_at`)
  is scored, whatever order the store returns; a result without an issue time never displaces a dated one. Live
  accuracy is off by default, so default output is unchanged.
- Every other provenance item already existed; `docs/handoff/FORECAST_PERSISTENCE.md` maps each one (run, tenant,
  snapshot, issue time, watermarks, business date, horizon, model, engine, config hash, selection reason, quality,
  calendar, contract) and gives .NET the persistence, lineage (`supersedes_run_id`) and actual-revision rules.
  `DURABLE_SYNC.md` corrected: the backwards-`data_until` check is .NET's (it owns the run history).
- Tests: `tests/test_forecast_provenance.py` (3; all fail on db21ed8): internal consistency of every provenance
  item on a synthetic run (`date = training_cutoff + horizon_days`, ids and hashes agree, UTC issue time), the
  foundation library versions, and the original-issue rule in both store orders.

### Task 16: Calendar Context Service and the `get_calendar_context` tool (`calendar_context.v1`)
- `data/calendar_context.py`: one deterministic, point-in-time answer per branch and date (contract
  `docs/contracts/CALENDAR_CONTEXT.md`): local time and business date after the cutoff, ISO week, Hijri date with its
  authority and status, `is_weekend` / `is_open` / `is_closed` kept apart (only a declared schedule or closure sets
  the last two; POS data never does), events with phases, coverage with what is missing, `calendar_version`.
- Saudi moon-sighting announcements count from their `announced_at` **timestamp** (data/calendar.py counted from the
  date); an announcement adds a `confirmed` record and keeps the `expected` one (`superseded_by`).
- Egypt, the UAE, Kuwait, Qatar, Bahrain, Oman, Jordan: Umm al-Qura as an unverified `expected` fallback
  (`umm_al_qura_fallback`, coverage `partial`), the countries data/calendar.py already treats as Hijri-holiday
  countries. Sharjah (`AE-SH`): `is_weekend` null until its rule is verified. Other countries: no Hijri date.
- `maintenance_warnings`: an expected start that passed without a recorded announcement is flagged (on 22 Dec 2026
  the three Saudi movable months of 1447; cleared on 23 Dec when their observed starts were entered); a missing expected date is flagged.
- `run_tool` + `TOOL_SCHEMA`: the assistant's tool, validated arguments, the service output unchanged. The assistant
  wires it into its Tool Gateway on `feat/assistant-agents`; tenant and allowed branches come from the session.
- Consumers (forecast features, M3) are **not** moved yet: a parity test shows the service's Hijri dates and weekends
  equal `build_calendar`'s for Saudi Arabia; the move, and F8 with it, is a separate approved step. No forecast
  number changes.
- Tests: `tests/test_calendar_context.py` (21).

### Phase 8: interval diagnostics (measure only; the interval algorithm is unchanged)
- `engines/forecast/interval_diagnostics.py`: coverage against 80% with a cluster-bootstrap 95% interval (branches
  resampled, or origin blocks below 10 branches), above-upper and below-lower apart, width, error inside the interval,
  bias, row statuses (no actual, no interval, closed) counted apart, per horizon / weekday / branch / cohort /
  segment / origin month, and a verdict per group. `eval/interval_diagnostics.py` runs it on a benchmark development
  run and refuses test-window runs.
- Result on Sandwich, engine 0.14.0, development window (PUBLIC_BENCHMARK): overall calibrated (0.777, CI
  0.743–0.804), but July–October over-covers (0.84–0.89) and November–December under-covers (0.66–0.68), and
  holiday weeks are over-forecast by 8% (misses mostly below the lower bound); 30% of rows had no interval (rejected
  by the acceptance rule). `docs/review/INTERVAL_DIAGNOSTICS.md`. No interval change proposed on this alone.
- Tests: `tests/test_interval_diagnostics.py` (9).

### Task 3: POS output parity (contract fixtures; not end-to-end verified)
- `tests/pos_parity_fixtures.py` (`pos_parity_fixture.v1`): one set of synthetic business events (3 branches, one
  past midnight, one in Dubai in AED reported in SAR, refunds on their own date, line discounts, voids, late
  transactions) rendered as a Foodics-like, a Square-like (one line per unit) and a CSV-import source.
- `tests/test_pos_parity.py` (9): the same canonical facts (exact), the same quality-gate result, the same
  forecast-ready series and **the same forecasts** (every branch, point, interval, model and score) whatever the
  source, before and after the late lines arrive. Two non-compliant renderings pin the contract: an order discount
  sent as its own negative line changes the data checks (same numbers), and a void sent as a zero line turns a
  genuine zero into unusable activity. The provider normalisers are .NET's (handoffs).

### Task 2b: review findings F3, F4, F5, F6, F9, F15; Chronos-3 batch isolation measured and made explicit
- **F3:** a torch that fails to import with something other than `ImportError` (a broken native library) stopped
  every forecast; `foundation.unavailable_reason()` now reports it and the foundation candidates are left out with
  the warning `... on but the foundation models cannot be used (<reason>): not used`.
- **F4:** a foundation model failing while the parent redoes a branch made the whole target run again serially (a
  large tenant ran twice, the second time on one core); the pass without the failed model now goes through the
  workers again, repeated while a new failure appears (failures never clear, so it ends). Same output as serial.
- **F5:** an optional target (orders, AOV) that fails, or whose result cannot be built, no longer discards the
  finished net-sales forecast: warning `targets orders and aov not published: <error>`.
- **F6:** a failure while scoring past forecasts (live accuracy) no longer discards the forecast: warning
  `live accuracy: not scored (<error>)`; half-written accuracy notes are dropped.
- **F9:** Saudi moon-sighting overrides apply to Saudi branches only, in the calendar features and in the Hijri
  year-ago lag (`calendar_features.saudi_overrides`); Egypt and the UAE keep the Umm al-Qura table as a temporary,
  unverified fallback (stated in `docs/contracts/CALENDAR_CONTEXT.md` rule 4). No number changes today (no override
  rows exist).
- **F14:** `data.calendar.calendar_version()` (hash of every calendar table and the hijridate release) is in the
  config hash.
- **F15:** the worker count respects a container CPU limit (cgroup v2 `cpu.max`, else v1 quota/period), rounded up;
  before, a container limited to 2 CPUs on a 16-core host started 15 workers.
- **Chronos-3 batch isolation (`eval/foundation_isolation.py`, synthetic series, real pinned weights):** with
  `cross_learning` on (the library default 0.14.0 used) one branch's 14-day path moved by up to 1.1% when other
  branches of the same tenant were added or removed (branch order: 1e-7; repeat: exact); with it off, 1e-7. TiRex-2:
  identical (1e-7) across batches of 2 or more; a batch of exactly one branch takes another float32 kernel path
  (1.5e-4 relative). Now stated, not defaulted: `BE_FORECAST_FOUNDATION_CROSS_LEARNING` (default `1`, as 0.14.0) and
  `CHRONOS_BATCH_SIZE = 128` passed to the library and recorded in the config hash. **Decision for Mohamed:** keep
  cross-learning (a branch's forecast depends on its tenant's other eligible branches, and above 128 branches on the
  chunk it falls in) or turn it off (isolated; the review measured about 1% accuracy from it on Sandwich, to be
  re-measured in Experiment 1).
- **Benchmark harness:** the foundation forecast cache key now includes `cross_learning` and the Chronos batch size
  when they are not the defaults the cache was written with (existing files stay valid): before, a run with
  cross-learning off would have read the cached forecasts made with it on and reported no difference.
- **Deferred:** F8 (Kuwait, Qatar, Bahrain, Oman, Jordan get no Ramadan/Eid) to Task 16: adding them now would use
  another country's dates. F11 (hourly split ignores Ramadan): hourly is off and never published; it needs the
  tenant's own Ramadan history (plan decision). F13 (torch/chronos versions in `provenance.libraries`) to Task 9.
- **Tests:** `tests/test_forecast_review_findings.py` (16 cases, all 16 fail on 6589f21), plus the existing
  foundation, target, accuracy and calendar tests.

### Task 2: closure-day states are explicit; F7, F10, F12 fixed (contract C-015, additive)
- **Forecast day status (`ForecastPoint.day_status`, C-015):** `declared_closed`, `suspected_closure`, `expected_open`,
  `schedule_unknown`. An undeclared weekday that is usually empty was forecast as a normal day with no mark on the
  point (only a branch warning); it now says `suspected_closure`. The number is still published: publishing none is
  review decision 5, waiting for Mohamed. A declared closure date on a model-served branch said `method: model`
  with point 0; it now says `declared_closure`.
- **F7:** a branch whose last known day is 14+ days (the horizon) before the snapshot end forecast only past dates;
  it is now excluded with the reason (also when lines keep arriving after a `data_until` that lags 14+ days: those
  days are partial). A shorter lag still forecasts from its own cutoff, as before. `MAX_DAYS_BEHIND` is in the config
  hash, so the default `config_hash` changes.
- **F10:** with two sales sources on one branch, only the first source's `data_until` counted, so the other's
  half-received days were trusted; now the earliest over the sources that declare `sales` (none when any of them
  has none; a POS source that sends no sales does not count). Provenance now lists each source with its own
  `data_until` (it paired the branch's date with its first source).
- **F12:** with declared hours, a sale before opening no longer hides a late start from the short-day rule.
- History states were already distinct (`closed` declared only, `zero_sales` needs declared hours and a complete
  source, `missing` otherwise, `partial`, suspected closures reported with their days left `missing`): kept, and
  pinned by tests. Unchanged numbers where none of these cases occur; the output hash changes (new field).
- **Tests:** `tests/test_forecast_day_states.py` (14; 7 of the first 11 fail on b14d8d3, the 3 added in review pin
  the provenance, a non-sales source and the partial-day lag), and mixed states through the serial and parallel paths
  in `tests/test_forecast_parallel_faults.py`.

### Task 1: one failing branch or a dead worker no longer stops a tenant's forecast (review findings F1, F2)
- **Bug (confirmed, failing tests first):** from 8 branches up (`parallel.MIN_BRANCHES`), the worker called
  `forecast_branch`, not `safe_forecast_branch`: one branch's unexpected error escaped `executor.map` and the whole
  target failed, where the serial loop excludes only that branch. A killed worker (`BrokenProcessPool`) lost the
  tenant's forecast too. The parent's redo loop and the no-cutoff path had the same gap.
- **Fix (`engines/forecast/parallel.py`):** every branch, in a worker or in the parent, goes through
  `safe_forecast_branch`; a dead worker's unreturned branches are forecast in the parent, each with a warning
  ("a parallel worker stopped"); a pooled origin whose prefit fails is counted (`last_run["prefit_failed"]`) and left
  to the branch that needs it, which fits it on demand as the serial run does. A failure shared by every branch (a
  broken install) still fails every branch and so still fails the run ("every branch failed").
- **Tests:** `tests/test_forecast_parallel_faults.py` (10, fault injection in `tests/forecast_faults.py`): 7, 8 and 9
  branches with one failure; several failures; all failing; serial = parallel without failures, in sorted branch
  order, same output hash; a dead worker; workers that cannot start; a dependency broken everywhere; a failed pooled
  prefit. 8 of the 10 fail on b14d8d3. Output with no failure is unchanged (existing equivalence tests).
- **Known limit:** a branch that kills its process every time (a native crash on its data) also kills the parent when
  redone there: the run then fails, visibly, as before.

## Assistant, unreleased (branch `feat/assistant-agents`, from `ai/main` b14d8d3; not merged, not pushed)

### Pre-launch finish (24 Dec 2026, `docs/review/ASSISTANT_PRE_LAUNCH_REPORT.md`)
- Independent re-review fixes: insight text from .NET no longer reaches the system prompt (only numbers and one-word
  tokens); the heads-up line covers an event that starts today; a draft's item must be named by the user; a forecast
  without a branch summary is not "short history"; an unreadable 200 from the model is retried; no tool call starts after
  the turn has answered; `make assistant-model` is separate from `make assistant-benchmark`.
- Prompt-injection pass (`tests/test_prompt_injection.py`, en/ar): branch names and cities (written by the tenant) left
  the system prompt; they reach the model as a data message before the conversation (`TurnContext.reference_message()`),
  and the system prompt keeps only ids, dates, the role and the checked page. Every other text from .NET (names, reasons,
  root-cause and action-plan texts, notes, error bodies) was already tool-result data or reduced to fixed codes.
- Policy addendum (`docs/ASSISTANT_POLICY.md`): refusals by code before any model call (`agent/policy.py`), audit line
  (`agent/audit.py`), basis/range/cause lines under answers, golden v3 (121 cases), red-team set, `eval/release_gate.py`
  and its CI step; content is no longer logged on error paths.
- Review confirmations (`tests/test_review_confirmations.py`): a .NET error body never reaches the model, the page
  context is scope-checked and passed as JSON data, `get_forecast` allows at most 14 days. All three were already fixed here.
- Tools with no producer stay hidden (now also in `AgentConfig()`'s default; `BE_ASSISTANT_TOOLS=all` shows them), and a
  question about their topic (stock, waste by reason or item, staffing, product classes, the calendar) gets a fixed
  "Not available yet" line from code, in Arabic or English (`agent/tools/availability.py` `not_available`).
- `get_forecast`: at most 14 days (the schema already refused more; now no row past the horizon reaches the model either,
  even if the result holds 28) and at most 70 rows: more branches get fewer days each, the first branches keep one day
  when there are more than 70, and a note and status `partial` say so (`agent/tools/shaping.py` `MAX_FORECAST_ROWS`).
- One hard deadline per turn: the Master and every specialist share one budget, and a wall at `deadline + hard_grace_s`
  (real time, `agent/loop.py` `Agent.chat`) answers even when a model or .NET call ignores its own time limit: the findings
  already checked, "I ran out of time: this is only part of the answer", and what became of a draft. Progress stops after
  the answer. `POST /internal/chat/stream` has a second wall and always ends with an `answer` event (`app/stream.py`).
  Status `partial` with error code `turn_deadline` in the C-031 fields.
- Relative claims are checked like numbers (`agent/words.py` `relative_claims`, `agent/verify.py`): "half the sales",
  "a third of", "doubled", "tripled", "fell by half", "three times as high", and in Arabic "نص المبيعات", "ثلث", "اتضاعفت",
  "الضعف", "نزلت للنص". A share holds only if a percent field is about that share or two values of the same measure are
  in that ratio (a branch over the total); a change only if a change % field says so, or a value over its own earlier
  value in the same row (`net_sales` over `net_sales_compare`) is in that ratio, never the other way round and never
  two different measures. A sentence with an unsupported one is removed, like one with an invented number.
- Live awareness (`agent/awareness.py`): every turn the Context Builder reads the calendar (today's Gregorian and Hijri
  date, the events of the next 14 days with expected or confirmed status, authority, source and time; through the same
  adapter as `get_calendar_context`) and the latest open insights and alerts (through the Tool Gateway, scope-checked, with
  the user's token, at most 3 s each) and gives them to the model as data with evidence tags. The prompts tell the model to
  mention an event that affects the question, to say "expected" when it is, and never to guess an effect. The first answer of
  a conversation gets one line, written by code, about an event on now or in the next 7 days. Nothing is cached: a confirmed
  moon sighting is used on the next turn, and the `calendar_version` is in the trace and in `evidence_refs`. Until the
  forecast branch merges the calendar is the stub, which has no events, so nothing is added.
  `AgentConfig.context_reads` (default on) switches the reads off; the eval keeps them off so the frozen golden set still scores
  what the model itself asks .NET for.

### Independent review fixes (24 Dec 2026)
- Numbers written in words ("عشرين بالمئة", "two hundred thousand riyals") need a source like digits, and a value followed
  by "million" is removed (`agent/words.py`). Draft quantities may be written in words.
- Asking about, cancelling or not wanting a purchase request is no longer read as asking for one.

### Review fixes (23 Dec 2026, `docs/review/ASSISTANT_REVIEW_2026-12-23.md`)
- Drafts: a short id is always reported; a draft .NET rejected (4xx) is "not created", not "may have been"; a crash after
  sending still reports it; ordinary requests such as "5 لاتيه", "لـ20" and "show sales, then create ..." are recognised.
- A user without forecast access is refused a forecast even when the calendar tool is on.
- `make assistant-benchmark`: resumes the model download and an interrupted benchmark.
- `docs/plans/merge/`: tested steps and patch for merging with the forecast branch.

### Phases 6, 7 and 9: files (design), streaming, handoff (23 Dec 2026)
- `POST /internal/chat/stream` (C-036, proposed): progress events, then the checked answer; the same JSON as `/internal/chat`.
- `BE_ASSISTANT_RESPONSE_DETAILS` (off): the C-031 fields. Off, `/internal/chat` answers exactly as before.
- Files and reports are designed only: `docs/plans/ASSISTANT_FILES.md`.

### Phase 5: action policy (23 Dec 2026; on for every path)
- A purchase request draft is sent only when the user's current message asks for one, with quantities that message
  states in digits, at most once per turn (`agent/actions.py`, enforced in the Tool Gateway). Refusals tell the user how to ask.
- `Idempotency-Key` on draft creation (C-033, proposed; .NET may ignore it).
- Code always says whether a draft was created, was not, or may have been, also when the model fails afterwards (G12).

### Phase 4: router, orchestrator, specialists (23 Dec 2026; off: `BE_ASSISTANT_MULTI_AGENT`)
- Code routes each question to an effort tier; questions that span domains go to 2-3 bounded specialists whose findings
  are checked before one merging call. Off, nothing changes. `docs/review/ASSISTANT_PHASE_4.md`.
- Golden set v2 (v1 + 16 multi-domain cases) and `python -m eval.benchmark`, which applies the plan's §6.2 rule.

### Calendar tool (23 Dec 2026, D5 decided by Mohamed; hidden until the forecast branch merges)
- `get_calendar_context`: a thin adapter from the user's branch scope to the Calendar Context Service's branch
  profiles; nothing renamed. Same output as the service on the real code of `b303152` (trial merge tree).
- Long answers are cut to the tool limit in two stated steps (no daily rows, then branches grouped). Unannounced dates get a note unless the answer already says "expected".
- **Verifier fix (since Phase 2):** a comma after a number was read as part of it, so an answer opening with a date
  ("On 2023-06-30, net sales were ...") was deleted. It failed closed: no wrong number was ever shown.
  Also kept now: branch lists ("branches 3 and 5"), date ranges ("1-30 June 2023") and table cells under a "Branch" or
  "Rank" header, only for the user's branches, known dates and the row's own place.

### Models: registry and native Ollama (23 Dec 2026, Phase 8 brought forward; approved by Mohamed)
- **Any Ollama model by name** and other runtimes as profiles (`config/models.yaml`, a choice per role);
  `python -m tools.models list|show|test|use`; `python -m eval.compare` writes a leaderboard; `eval.agent_eval
  --profile`; traces carry profile and model.
- **G8 fixed in code:** Ollama's native `/api/chat` applies `num_ctx`; the context check defeats the prompt cache.
- **External models** also blocked for public URLs and Ollama cloud models (the Phase 1 block checked only the
  provider name). `.env.example` no longer overrides the registry. `pyyaml` declared. Report:
  `docs/review/ASSISTANT_MODELS.md`.

### Phase 3: context and golden set v1 (23 Dec 2026; approved by Mohamed; report `docs/review/ASSISTANT_PHASE_3.md`)
- **Context Builder** (`agent/context.py`): per branch in scope its name, city, timezone, local business date and how
  far its data goes, from the tenant's latest snapshot; unknown is left out; names are cut down and are data.
- **Stale data, forecasts and insights** are flagged by code; history is bounded and never evidence; very long messages
  get a fixed reply.
- **Calendar:** a stub with the forecast service's interface (coverage none). The `get_calendar_context` tool is not
  wired: blocked on D5.
- **Golden set v1 frozen:** 77 cases with a manifest hashing cases, fake data, branch facts and clock; calendar cases
  go in v2.
- Full suite 814 passed / 124 skipped, coverage 93.06%. The baseline on v1 waits for the local model.

### Phase 2: evidence-first answers (23 Dec 2026; approved by Mohamed; report `docs/review/ASSISTANT_PHASE_2.md`)
- **Evidence ledger:** every number in a tool result of the turn is tagged (`{{ev:N}}`); the model writes tags, code
  writes the digits and units; free-text numbers (notes, names) are never evidence.
- **Verifier:** every digit in the reply is checked (any script, glued or not); a number that isn't a field or narrow
  context removes its sentence; wrong currencies and "%" are corrected from the data.
- **Observed / Inferred / Unknown:** interpretations labelled "Inferred:" / "استنتاج:"; gaps written by code; forecast
  answers carry the estimate note and demo label.
- `ChatResponse.evidence_refs` is now filled (no schema change; C-035 logged for .NET); traces count written, retyped
  and removed numbers.
- **Eval:** new `grounded` and `values` checks, `traceable_rate` / `tag_rate` / `golden_exact_rate`; the scorer now
  catches digits glued to Arabic letters or "SAR" (a Phase 1 miss).
- Full suite 761 passed / 124 skipped, coverage 92.94%. The local Qwen eval is pending.

### Phase 1: P0 fixes and request traces (23 Dec 2026; approved by Mohamed; report `docs/review/ASSISTANT_PHASE_1.md`)
- **Turn budget (G1):** 45 s per turn (`BE_ASSISTANT_DEADLINE_S`); every LLM and .NET call gets only the time left; a
  turn out of time answers a fixed reply.
- **Safe failures (G4):** .NET failures become fixed error codes (`agent/errors.py`); the LLM never sees upstream text;
  reads retry once on a transient failure, drafts never; a failing tool, turn or chat request answers the fixed reply,
  never a 500.
- **Result scope and size (G2, G3, G5):** tool results are checked in code against the user's tenant and branches;
  generic results with another branch's rows are refused, forecasts are trimmed to the user's branches, the latest run,
  the asked horizon (≤ 14, the engine's) and < 12 KB; each result has a status (`ok`, `partial`, `insufficient`,
  `no_data`). Prompts: missing is never zero; forecasts show their validation label and are never added up.
- **Runtime context (G8):** the ignored `options.num_ctx` is gone; `python -m scripts.check_llm_context` and the eval
  refuse a runtime that cuts long prompts; LOCAL_MODELS explains `OLLAMA_CONTEXT_LENGTH=16384`.
- **Guards:** tools with no published data hidden (`BE_ASSISTANT_TOOLS`), including `get_alerts` and
  `get_product_matrix`: their engines publish signals only, never an `alerts` / `products` result (corrects the Phase 0
  table); insights keep the latest run and the user's branches; a draft is sent at most once per turn; page context
  checked against scope, 4 tool calls per
  round and 8 per turn, a repeated call reaches .NET once, external LLM providers blocked unless
  `BE_LLM_ALLOW_EXTERNAL=true`.
- **Traces:** one redacted JSON line per turn (`brancheye.assistant.trace`): model, tokens, latency, tool calls, codes.
- **Eval:** stricter scorer (no free small numbers, rounding by written decimals, other branches' numbers fail
  security), contract-shaped fake forecast, context pre-check, golden set v1 started (`eval/golden/v1/`, 21 cases).
- Tests: 8 new test files, 45 new tests; full suite 693 passed / 124 skipped, coverage 92.60%. No contract changed. The local Qwen eval is pending.

### Phase 0: plan, decision record and baseline (23 Dec 2026, docs only; approved by Mohamed with conditions)
- **Plan** `docs/plans/ASSISTANT_AGENTS.md` and **Phase 0 plan** `docs/plans/ASSISTANT_PHASE_0.md`: the approved
  architecture (code router with effort tiers R/S/M/L, code orchestrator, three bounded specialists, a direct
  single-agent path), Mohamed's conditions, gates, readiness labels (Mock Integration Ready is the most this track can
  reach), the golden set and the single- vs multi-agent benchmark rule.
- **ADR-0003**: why the router and orchestrator are code, why no agent framework, why multi-agent stays off until it
  beats the single agent.
- **Baseline** `docs/review/ASSISTANT_BASELINE.md`: 772 tests (648 passed, 124 skipped for absent data), lint and types
  clean; the eight P0 gaps G1–G8 reproduced, with scripts and outputs in `docs/review/evidence/assistant-phase-0/`.
  The local Qwen eval is pending (model not downloaded yet).
- **Contracts** C-030..C-034 logged as proposed, pending .NET agreement, none built (CONTRACTS_CHANGELOG); C-034
  (results trimmed to the user's scope) is a mandatory P0.
- `CLAUDE.md` rule 4 and assistant rules, `ARCHITECTURE.md` §1, §7 (today vs approved; the LLM provider line now names
  the local default), §8, §9. No runtime code changed.

## Unreleased (branch `ai/main`)

### CI: temporary pip-audit exception for CVE-2026-92786 (lightgbm 4.7.0), approved by Mohamed, 22 Dec 2026
- The first pip-audit step in `.github/workflows/ai.yml` ignores **only** CVE-2026-92786 (GHSA-fhjh-xqqj-cjf5): an
  out-of-bounds write when LightGBM <= 4.7.0 parses a crafted text model file during SHAP prediction. No fixed
  release exists yet (4.7.0 is the latest). Not reachable here: the forecast trains LightGBM in memory every run and
  never loads an external model file or computes SHAP contributions. **Remove the ignore as soon as LightGBM ships a
  fixed release** (upgrade the lock, drop `--ignore-vuln CVE-2026-92786`).

### Insights (M3) review of 0e7b6f3: labels, branch-relative declines, calendar days, CI coverage
- **Arabic texts:** the menu class codes no longer appear in English inside Arabic sentences: `menu_class.<code>`
  labels in Arabic and English, rendered in place of the code (params keep the codes). DOTNET_INTEGRATION.md §4:
  `branch_id` and `product_id` in params are shown as names, class codes as their labels.
- **Product decline relative to its branch:** a product must also fall at least 15 points more than its branch over
  the same windows (its share of the branch's units fell), so a branch-wide fall (Ramadan, summer) is not a product
  decline. Details add `branch_pct_change`, `share_now`, `share_before`.
- **Unusual days skip calendar days:** declared public holidays, both Eids from the eve to day 7 and 1 Ramadan
  (Hijri countries), Founding Day and National Day (Saudi branches), from `data/calendar.py` with the overrides known
  at the snapshot's end. A planted Eid spike gives no signal. Forecast calendar features unchanged (off).
- **CI runs the Phase 1 and M3 tests:** 22 tests needed the git-ignored coffee_chain data and skipped in CI; an
  in-repo synthetic tenant with all 13 tables (`tests/synthetic_tenant.py`) replaces it in those files.
- **Code review (high) of these changes, 8 findings, all fixed with a test first:** a product is compared with the
  rest of its branch (itself left out; a one-product branch falls back to the -30% rule); a calendar that cannot be
  built is a warning, not a failed engine, and is built only for Saudi and Hijri branches; Ramadan is its own regime
  (compared only with earlier Ramadan days of the same weekday, kept out of other baselines), so a lower month is
  not a run of drops; Saudi moon sightings apply to Saudi branches only; an outage on a calendar day (below 20% of
  the usual level) is still reported; KW, QA, BH, OM and JO skip Eid too; the display rules are logged as C-014; the
  fixture uses `day_of_week`.
- Unchanged on purpose: COGS between 95% and 100% cost coverage (D-P1) and the C-001 scope.

### Insights (M3): unusual days, products declining, menu class, under budget
Rule-based insights calculated from data. Synthetic demo data in tests only, never as accuracy. No contract change:
the engines write Signals; insights reach .NET as `Insight` items in the existing `insights` result.
- **Anomaly engine** (`engines/anomaly`, `BE_INSIGHTS_ANOMALY`, **on**): unusual sales days per branch. Expected =
  the served forecast published before the day (C-006 read-back), else the same-weekday median of 8 weeks; robust z
  (median/MAD of the previous 56 days), |z| >= 3.5; minimum history 28 days; never on missing or declared closed
  days or past the data the source confirms; consecutive days in one direction are one `unusual_day` signal.
  26 weeks of the multi-POS mock with 8 planted spikes and drops: **SYNTHETIC recall 1.00, precision 1.00**.
- **Product performance** (`engines/product_performance`, `BE_INSIGHTS_PRODUCTS`, **on**): `product_decline` (last 28
  days vs the 28 before, -30% or worse per trading day, at least 20 units, not for products launched inside the
  window) and the menu class (Kasavana-Smith; an unknown cost gives no class), `product_class_change` when it moves.
- **Insight rules** (`connect/insight_builder.py`): unusual drop (risk) / spike (observation), product declining
  (risk, recommendation by menu class), menu class change (observation). Recommendations travel as
  `params.recommendation_key`. Arabic (MSA) and English texts for every key in `connect/i18n.py` (test: both
  languages, placeholders are the insight's params).
- **Under budget** (`BE_INSIGHTS_BUDGET`, **off**): a final month 5% or more under its net sales budget. Budgets are
  not in the data contract yet (M5): proposed dataset logged as **C-013** in CONTRACTS_CHANGELOG.
- The multi-POS mock's generator takes a length (`load_tables(n_days)`); the served 28 days are unchanged.
- **Code review (high), 10 findings, 8 fixed with a test first** (`tests/test_m3_review.py`): only sales sources
  decide when the data is complete (an ERP's `data_until` no longer makes recent days non-final); a product that
  stopped selling keeps its earlier menu class; repeated purchase and recipe lines warn instead of blocking; an item
  with no price row costs its declared `base_unit_cost`; under budget reports only each branch's latest whole month
  (`is_complete_month`: never a partial first month); the anomaly engine reads only recent forecasts
  (`issued_from`) and never reports an event without a positive expected value. Not changed: COGS between 95% and
  100% cost coverage stays published (D-P1), and the commits go to `ai/main` directly (Mohamed's instruction).

### Phase 1 correctness (docs/plans/PHASE_1.md items 5, 6, 7, 11), before the insights that read the marts
- **Item 5, unknown is never zero (F-04):** item prices are forward-filled only; a product with no cost and no
  recipe, or a recipe with an unpriced ingredient, has an unknown cost (NaN), never 0. `cost_coverage` and
  `price_coverage` (share of net sales) on `branch_daily` and `branch_month`; below 95% known cost (D-P1) COGS and
  every margin are hidden. Metrics drop NaN, so nothing unknown is published; demo tenants are unchanged.
- **Item 6, duplicate keys (F-09):** natural keys checked on the 7 unchecked tables. Labour-hours, purchases,
  stock-counts, item-prices and bom block the run; expenses and waste warn (two real rows can share the key).
  A branch open past midnight no longer flags its late lines. Negative quantities stay a warning (D-P2).
- **Item 7, is_final (F-10):** `is_final` on every day and month, from the source's `data_until`, else the branch's
  last sale. A month with no expense rows has unknown opex, labour cost and operating profit, not 0.
- **Item 11, C-010:** the run outcome `nothing_to_do` (every engine skipped) behind `BE_OUTCOME_NOTHING_TO_DO`,
  off until .NET confirms. The refuse-runs scoping in item 11 changes C-001's promise (no .NET call before a
  refusal), so it waits for that decision.

### Parallel branches inside one forecast job (`BE_FORECAST_WORKERS`, on by default)
- **On by default (Mohamed, 21 Dec 2026):** `BE_FORECAST_WORKERS` defaults to `auto`; `1` turns it back to serial.
  Tested from a thread-pool thread, as the API runs engines. The test suite pins serial (`tests/conftest.py`).
  CI test (3.11) on 28eabdf hit the 300 s per-test timeout in the parallel tests' shared fixture (four engine runs
  with worker processes; 159 s on Linux with 4 CPUs, slower on CI's runners). The threaded check is now the
  parallel run itself (three runs again) and the module allows 900 s. Test-only; no forecast changes.
- `BE_FORECAST_WORKERS`: `auto` (default: cores - 1, capped by memory: 3 GB for the parent, 0.5 GB per worker),
  `1` (serial, as before), or N. Runs under 8 branches stay serial. `engines/forecast/parallel.py`.
- The pooled LightGBM origins are fitted in the workers while the foundation models run once in the parent (loaded
  once per run, never per branch); then the branches run in the workers. Each worker uses one BLAS / OpenMP thread.
- Output equals the serial run: tests compare every branch, point, interval and score (`tests/test_forecast_parallel.py`);
  in the image, 24 branches give the same `output_hash` serial and parallel.
- CI security job (21 Dec 2026): the worker state now reaches the spawned workers as the pool's initializer
  argument (multiprocessing carries it), so the code has no `pickle.loads` (bandit B301); same output (tests).
  `.gitleaks.toml` allows the forecast engine's run keys (`<version>-<8 hex>-<8 hex>`, in the final report),
  which the generic-api-key rule took for secrets.
- One branch failing with an unexpected error is excluded with the reason `forecast failed: ...` and a warning; the
  others finish. Every branch failing fails the engine.
- Timings in the image (`python -m eval.runtime_scale --branches N --days 730 --workers W`, synthetic data): 24
  branches 1460 s serial, 587 s with 9 workers; 192 branches take over 90 minutes, held up by Chronos inference,
  which runs in one process. Accepted for the nightly run (Mohamed, 21 Dec 2026); splitting Chronos across
  processes is a post-launch item (report section 3).

### Production readiness and final review (`docs/review/FORECAST_FINAL_REPORT.md`)
- Failure modes (`tests/test_forecast_failure_modes.py`): a foundation model that cannot load or fails mid-run is a
  failed candidate, never retried, and no branch serves it; `business_date` with a time or offset is rejected; the
  day-one ladder is 0-13 days excluded, 14-55 days a baseline with no interval, 56+ the full pipeline.
- Runtime (`python -m eval.runtime_scale`): about 1 minute per branch with 2 years of history, memory flat at about
  1.9 GB; branches run one after another, so 192 branches take over 3 hours (parallel branches: above).
- Final review: /code-review high (10 findings, each fixed with a test first), /simplify (no behaviour change; the
  Sandwich dev rows at the final commit are identical to `0.14.0-5ee897b8-d300e6ce`), security review (no findings;
  C-006 user-token scoping note). Release gate: tests, coverage gate, ruff, mypy, offline image smoke test pass.
- Verdict: the AI side is built and reproducible; client accuracy, the .NET endpoints (C-002 / C-005 / C-006)
  and the first 14 days of a new branch are the launch blockers (report section 8). Runtime for large tenants was
  one too, until the 192-branch time was accepted for the nightly run (21 Dec 2026, above).

### Accuracy round 2: nothing new passes; every switch stays off
Baseline: engine 0.14.0 (foundation mean point + bias correction, round 1's B). Dev windows only, one benchmark at a
time; the frozen test was not rerun. Bar: beat 0.14.0 on both benchmarks in rel. MASE and WAPE, |bias| no worse by
more than 0.5 points; intervals: 80% coverage 0.78-0.82 on both, points unchanged.
`python -m eval.forecast_benchmark run --dataset <d> --part dev` with the switches shown. Sandwich dev, **public
benchmark, not client accuracy**; second benchmark pass / fail only. Interval availability = share of scored days with
an interval.

| run (switches) | rel. MASE | WAPE | bias | weekly WAPE / vs SN | 80% cov. | availability | rel. MASE 1-7 / 8-14 | second benchmark |
|---|---|---|---|---|---|---|---|---|
| 0.11.0 | 0.8516 | 13.87 | +2.03 | 8.42 / 1.018 | 0.769 | | 0.834 / 0.869 | |
| 0.14.0 (defaults) | **0.8224** | **13.35** | **+1.02** | **7.80 / 0.942** | 0.777 | 69.4% | 0.809 / 0.836 | reference (coverage in the 0.78-0.82 band) |
| A `THIEF` (weekly reconciliation) | 0.8334 | 13.54 | +1.33 | 8.10 / 0.979 | 0.770 | 69.4% | 0.824 / 0.843 | worse |
| B `INTERVALS_SERVED` | same points | | | | 0.774 | 71.5% | | same points, coverage in band, more intervals |
| B2 `INTERVALS_CALIBRATION_LEVEL=0.81` | same points | | | | 0.779 | 62.6% | | not run (fails on Sandwich) |
| B2 + B | same points | | | | 0.776 | 62.2% | | not run |

- **A fails** on both benchmarks: the weekly level from the last 1 or 4 weeks is a worse total than the served daily
  sum, and the fold weights do not keep it out.
- **B fails the coverage bar on Sandwich** (0.774, baseline 0.777), passes on the second; it publishes intervals on
  more days on both. Off; the 0.78-0.82 target is not met on Sandwich by any variant (open item, final report).
- **B2 fails**: coverage barely moves and a quarter fewer intervals pass the rolling check (wider intervals exceed
  its 90% upper bound on past days). The under-coverage on later days is a shift between calibration and forecast
  periods, not a too-low rank.
- **C, cold start** (no new run; `python -m eval.cold_start_proof`, dev): at 7 days of history it beats the weekday
  mean on WAPE on both benchmarks (Sandwich 14.77 vs 15.72) but its bias on the second benchmark is worse by more than
  0.5 points; at 14 days it loses on Sandwich (14.78 vs 14.40). Stays off; branches under 14 days stay excluded.
- **D, big misses** (`python -m eval.big_misses --dataset <d> --key 0.14.0-5ee897b8-d300e6ce`, analysis only):
  Sandwich, days missed by 50% or more (2.3% of days) sit on holidays (lift 11x, 21% of their error), the day after
  a closure (lift 20x) and days within 3 days of a closure (lift 6x, 28% of their error); normal days are 71% of days
  and 44% of that error. The second benchmark's big misses are spread evenly over day types (lift about 1). Nothing
  changed.

### Step 5b and the AI side of C-002, C-005, C-006 (.NET adapts to them; Mohamed, 19 Dec 2026)
- `BE_FORECAST_TARGETS=net_sales,orders,aov` (`engines/forecast/targets.py`, off by default): one `ForecastResult`
  per target per run. Orders run the whole pipeline on the daily order count (unit `count`); AOV is forecast
  net_sales / forecast orders (no interval, not backtested on its own, said in the branch). Data without order
  counts: net_sales only, with the reason. The net_sales branches and points are the same with or without the flag
  (same `output_hash`, test).
- `BE_FORECAST_ACCURACY=1` now publishes its scores as `ForecastAccuracyResult` (`POST /ai/results/forecast-accuracy`,
  C-005) and reads past forecasts with filters (`target`, `issued_from` = snapshot end - 91 days; C-006). The client
  sends the filters; the mock implements them.
- `EngineOutput.extra_results`: the orchestrator publishes a run's other results after the main one; a failed extra
  post is a run warning, never a failed engine.
- Contracts: `target` gets `orders`, `aov`; `unit` gets `count`; new `ForecastAccuracyResult`, `ForecastAccuracyRow`,
  `ForecastDriftAlert` (additive, `forecast.v1` unchanged). What .NET must build: `docs/dotnet/CONTRACTS_CHANGELOG.md`
  (20 Dec 2026). Both flags stay off until .NET serves the endpoints.

### Engine 0.14.0: foundation models (mean point) and the bias correction on by default (Mohamed, 19 Dec 2026)
- Defaults now `BE_FORECAST_FOUNDATION=1`, `BE_FORECAST_FOUNDATION_POINT=mean`, `BE_FORECAST_BIAS=1`: round 1's B,
  the best single change on Sandwich and better on the second benchmark with |bias| within 0.5 points (table below:
  Sandwich dev rel. MASE 0.8516 → 0.8224, WAPE 13.87 → 13.35, bias +2.03 → +1.02, weekly WAPE vs seasonal naive
  1.018 → 0.942, 80% coverage 0.761 → 0.777; **public benchmark, not client accuracy**). Config hash `5ee897b8`, the
  same rules as round 1's B run. `BE_FORECAST_FOUNDATION=0`, `BE_FORECAST_FOUNDATION_POINT=median`,
  `BE_FORECAST_BIAS=0` restore 0.13.0.
- Round 1's B + C + D does not beat B on Sandwich (0.8301 vs 0.8224), so B alone is the new baseline.
- Offline in the image, checked: `docker build` (default `INSTALL_FOUNDATION=true`) loads and forecasts with both
  models under `HF_HUB_OFFLINE=1`, and `docker run --network none ... scripts.container_smoke --in-container` passes,
  with foundation on, available, mean point and bias on. No Docker change.
- Without the `foundation` extra (CI) the engine warns and runs without the two candidates, as before. The test suite
  turns foundation and the bias correction off for the engine tests (`tests/conftest.py`), like the pooled model,
  and tests them in their own files.

### Accuracy round 1: three changes pass the bar, nothing turned on (decision for Mohamed)
Aimed at the two Sandwich test failures (bias −5.7%, week totals worse than seasonal naive). Dev windows only, one
benchmark at a time; the frozen test was not rerun. Bar: beat 0.13.0 on both benchmarks in rel. MASE and WAPE, with
|bias| no worse by more than 0.5 points. `python -m eval.forecast_benchmark run --dataset <d> --part dev` with the
switches shown. Sandwich dev, **public benchmark, not client accuracy**; second benchmark pass / fail only.

| run (switches) | rel. MASE [95%] | WAPE | bias | weekly WAPE / vs seasonal naive | 80% cov. | rel. MASE days 1-7 / 8-14 | second benchmark |
|---|---|---|---|---|---|---|---|
| 0.13.0 (defaults) | 0.8516 [0.835, 0.870] | 13.87 | +2.03 | 8.42 / 1.018 | 0.761 | 0.834 / 0.869 | reference |
| A `POOLED_HGROUPS` | 0.8517 | 13.87 | +2.01 | 8.41 / 1.016 | 0.761 | 0.835 / 0.869 | better |
| B `FOUNDATION` + `POINT=mean` + `BIAS` | **0.8224** [0.809, 0.834] | **13.35** | **+1.02** | **7.80 / 0.942** | 0.777 | 0.809 / 0.836 | better, bias within 0.5 |
| C `BLEND` (+ `POINT=mean`) | 0.8468 [0.833, 0.864] | 13.76 | +1.71 | 8.15 / 0.985 | 0.754 | 0.829 / 0.864 | better, bias within 0.5 |
| D `POOLED_ROLLING` | 0.8512 [0.834, 0.870] | 13.85 | +1.99 | 8.40 / 1.016 | 0.762 | 0.834 / 0.868 | better |
| B + C + D | 0.8301 [0.817, 0.843] | 13.47 | +0.98 | 7.83 / 0.946 | 0.768 | 0.814 / 0.846 | better, bias within 0.5 |
| C + D | 0.8469 [0.830, 0.865] | 13.77 | +1.81 | 8.16 / 0.986 | 0.771 | 0.826 / 0.867 | better (best there), bias within 0.5 |

- **A fails** (Sandwich rel. MASE 0.85169 vs 0.85163): the pooled model is served on under 1% of Sandwich
  store-origins, so its own gain on days 1-7 (pooled-only WAPE 13.88 → 13.64) barely reaches the served forecast.
- **B, C, D pass** on both. D's margin is inside the bootstrap range. B meets the foundation bias bar on both
  benchmarks this time (the second benchmark's |bias| worse by less than 0.5 points). B is the best single change on
  Sandwich; adding C and D to it does not help there.
- Weekly totals: B and C bring Sandwich dev weekly error below seasonal naive's (0.942, 0.985).
- Where the error sits (0.13.0, Sandwich dev): spread evenly across days ahead (each 6-9% of the error), Saturday
  the largest weekday share (18%, highest WAPE), two stores carry 32% of the error. Second benchmark: no weekday or
  day ahead dominates; most of the error sits on the store-days missed by a wide margin.
- Nothing is on by default: turning B, C or D on is Mohamed's decision (B and C need the foundation extra and
  weights, which the image has since 0.11.0).

### Step 12: frozen test window, final suite, report (`docs/review/FORECAST_REPORT.md`)
- Each frozen key in `eval/benchmarks/test_freeze.json` (v0.7.1 before, `0.13.0-c0ceb7a2-500703a6` after) ran once
  per dataset: `python -m eval.forecast_benchmark run --dataset <name> --part test --final`, then
  `python -m eval.final_suite` (results in git-ignored `data/external/results/final/`).
- Sandwich test window, **public benchmark, not client accuracy**: relative MASE vs seasonal naive 0.8478 (v0.7.1) to
  0.8349 (0.13.0), WAPE 14.43 to 14.18, bias -5.85% to -5.69%, 80% coverage 0.724, intervals on every day (57%
  before). Final suite: 9 of 11 checks pass. **Two fail:** |bias| above 5%, a level shift both engines miss, and
  week totals worse than seasonal naive's (branch 1.16, chain 1.29). Day-level chain and branch both beat it. Not
  tuned: the window is spent (rule 7).
- Second benchmark: every check passes (no figures published).
- Leakage: rows inside their windows (L1), and a live re-run with post-origin data x10 leaves forecasts unchanged (L2).

### Step 9 hourly split, proof: beats seasonal naive on every trading hour; **off** (no contract yet)
- `python -m eval.hourly_proof --daily sandwich_dev_net_sales_0.11.0-77daf9bc-9601c5b4` (Sandwich dev windows,
  **public benchmark, not client accuracy**; the daily point is the 0.11.0 default engine's, which 0.13.0
  reproduces): the split beats seasonal naive per hour (same hour, last same weekday on or before the origin) on
  **14 of 14** trading slots (hours with at least 1% of sales, 7:00 to 20:00), ratios 0.75 to 0.84; all hours
  together WAPE 33.99% vs 43.38%. The second benchmark has no sale times.
- Stays **off**: there is nowhere to publish it until `hourly_points` (C-004) is agreed with .NET; with the switch on
  the engine keeps it in-process for later engines.

### Step 8 cold start, proof: helps only the youngest branches, stays **off**
- `python -m eval.cold_start_proof --dataset sandwich` (dev windows, **public benchmark, not client accuracy**): each
  store treated as if it had opened K days before each dev origin, the other stores with their history. Error ratio
  vs the weekday mean of the K days (the plan's simple alternative; below 1 = better; 95% store bootstrap), and vs
  seasonal naive:

| K days | cold start WAPE | weekday mean WAPE | ratio vs weekday mean | ratio vs seasonal naive |
|---|---|---|---|---|
| 7 | 14.77 | 15.72 | 0.940 [0.873, 1.015] | 0.940 |
| 14 | 14.78 | 14.40 | 1.026 [0.950, 1.108] | 0.916 |
| 28 | 14.63 | 13.55 | 1.079 [1.006, 1.154] | 0.906 |
| 42 | 14.63 | 13.41 | 1.090 [1.013, 1.173] | 0.906 |

- Second benchmark (no numbers published): the same pattern, better than the weekday mean at 7 and 14 days (both
  bootstrap ranges below 1), worse from 28 days; better than seasonal naive at every length.
- Verdict against the plan's acceptance ("beats the simple alternative at 14 days and more, or say from which day"):
  it beats it only up to 7 days on Sandwich and 14 on the second benchmark, and loses from 28 days on both. It
  always beats seasonal naive, which is what the engine's tenant gate compares it with, so with the switch on it
  could replace seasonal naive where the weekday mean would have been better. **Off.** Worth doing next, if wanted:
  gate it against the best baseline instead of seasonal naive, and serve branches with 7 to 13 days (today
  excluded: Mohamed's decision).

### Weather (Sandwich Part II, NOAA hourly readings): built, **off**; no gain even as an upper bound
- `engines/forecast/weather.py` (`BE_FORECAST_WEATHER=1`): four daily columns for the pooled LightGBM (max temperature
  6-21h, its gap to the previous 28 days, precipitation, wet hours; NOAA trace = a wet hour with 0 amount; a day
  without readings is unknown, never 0), from `BranchMeta.weather`. Only the benchmark fills it (each store's
  station in `hourly_weather.csv`); .NET sends no weather and there is no contract for it. The forecast days get the
  **observed** weather, so the result is an upper bound on what a weather forecast could add.
- Dev windows, **public benchmark, not client accuracy** (`BE_FORECAST_WEATHER=1 python -m eval.forecast_benchmark run
  --dataset sandwich --part dev`; baseline 0.11.0, whose forecasts the 0.13.0 defaults reproduce exactly):
  Sandwich rel. MASE 0.8516 → 0.8523, WAPE 13.87 → 13.89, bias +2.03 → +2.03, weekly WAPE 8.42 → 8.43; the pooled
  model on its own WAPE 14.19 → 14.40. The second benchmark has no weather: not measurable there.
- Verdict: no gain even with perfect weather, so **off**. A weather provider is not worth adding on this evidence.

### Foundation models re-measured (the parked 0.12.0 stash), plus a mean-of-quantiles point: **off**, decision needed
- The parked stash only switched `BE_FORECAST_FOUNDATION` and `BE_FORECAST_BIAS` on by default; its defaults were not
  applied. The configurations were run through the switches, weights from the local cache, `HF_HUB_OFFLINE=1`, no
  download. New: `BE_FORECAST_FOUNDATION_POINT=mean` (off; default `median`), the mean of the 9 quantiles 0.1..0.9
  as the point. The median path is bit-identical to before (checked on both models).
- Dev windows, **public benchmark, not client accuracy** (`python -m eval.forecast_benchmark run --dataset sandwich
  --part dev` with the switches; daily, branch level; range = store bootstrap 95% of rel. MASE; weekly = WAPE of the
  1-7 / 8-14 day totals):

| Config | Sandwich rel. MASE / WAPE / bias | weekly WAPE | rel. MASE range |
|---|---|---|---|
| 0.11.0 (the default) | 0.8516 / 13.87 / +2.03 | 8.42 | [0.8345, 0.8700] |
| foundation (median) | 0.8236 / 13.37 / +2.15 | 7.81 | [0.8106, 0.8375] |
| foundation + bias correction | 0.8279 / 13.45 / +1.13 | 7.93 | [0.8163, 0.8385] |
| foundation, mean of quantiles | 0.8194 / 13.29 / +2.12 | 7.74 | [0.8040, 0.8354] |

- Second benchmark (internal only, no numbers published): all three beat 0.11.0 on rel. MASE and WAPE; bias is worse
  in all three, least with the mean of quantiles. Mohamed's 17 Dec bar for foundation (bias within 0.5 points on both
  datasets) is still not met there, so nothing is switched on: **decision for Mohamed**.

### Step 6 intervals per day class: **on by default** (Mohamed, 19 Dec 2026)
- Dev windows, **public benchmark, not client accuracy** (`BE_FORECAST_INTERVALS_WEEKDAY=1 python -m
  eval.forecast_benchmark run --dataset <d> --part dev`, against the defaults, which reproduce 0.11.0 exactly): the
  forecast points are identical (rel. MASE unchanged). Sandwich: days with a published interval 47.0% → 66.0%,
  80% coverage 0.769 → 0.761 (inside 70% to 90%), stores inside 70% to 90% 9/10 → 9/10, weakest weekday 62% → 72%.
  Second benchmark (no numbers published): coverage stays inside 70% to 90%, availability roughly doubles, the
  weakest weekday improves. `BE_FORECAST_INTERVALS_WEEKDAY=0` restores `split_conformal_relative.v1`.

### Steps 6, 8, 9, 10, 11: built behind switches (8 to 11 **off**; 6 on, above) (engine 0.13.0)
No .NET contract changes: everything new stays inside the service or fits fields that already exist.
- **Step 6, intervals per day class** (`engines/forecast/intervals.py`, `BE_FORECAST_INTERVALS_WEEKDAY`, method
  `split_conformal_weekday.v2`). Calibration keys (forecast week 1 or 2, weekday) from the same calibration folds (a live
  horizon falls on a fixed weekday, which the per-horizon key mixed up); an event segment (holiday week, Ramadan, Eid)
  gets its own key with at least 20 scores, otherwise `low_history`: its normal key at 95% (wider, never narrower),
  named in the reason and left out of the coverage figure. Validated by a rolling check on every backtest row of the
  served model (none is a calibration row): coverage 70% to 90%, every weekday with 20+ rows at 60% or more. Switched
  off, the config is exactly 0.12.0's. `quantiles` lists the quantile each live horizon gets, so the contract is unchanged.
- **Step 8, cold start** (`engines/forecast/cold_start.py`, `BE_FORECAST_COLD_START=1`). A `short_history` branch
  (14 to 55 usable days) can get its own level x the median weekday profile of the tenant's other branches. Rule 7
  cannot be checked on the young branch, so a tenant gate replays the method on up to 20 other branches cut to the
  same length at the last 4 origins, against seasonal naive; served only where it wins. Status stays
  `short_history`, model `cold_start_profile`, the reason names the branches behind the profile; no intervals.
  Branches with 7 to 13 days stay excluded (serving them needs Mohamed's decision). Proof: `eval/cold_start_proof.py`.
- **Step 9, hourly profile** (`engines/forecast/hourly.py`, `BE_FORECAST_HOURLY=1`). Daily point x the branch's hour
  shares over its last 8 same-weekday days (fallback: all normal days); holidays use their weekday's shares; Ramadan and
  Eid only from the branch's own Ramadan / Eid days, otherwise no split with the reason (D12). In-process only
  (`EngineOutput.data["hourly"]`): `hourly_points` (C-004) waits for .NET. Proof: `eval/hourly_proof.py`.
- **Step 10, live accuracy** (`engines/forecast/accuracy.py`, `BE_FORECAST_ACCURACY=1`). Scores every published
  forecast once its days are usable (missing and closed days never): WAPE, MASE and seasonal naive from the history up
  to that forecast's cutoff, relative MASE, bias, coverage, per branch, horizon bucket (1-7, 8-14) and segment. Drift
  alert: relative MASE over the last 28 days above 1.0 now and a week ago, or coverage outside 70% to 90%; a
  `forecast_drift` signal with an i18n key, kept in the signal store. Past forecasts come from
  `DotNetClient.published_results` (the mock serves it; C-006 pending); the orchestrator hands engines the client as
  a read-only `results_reader`. No `forecast_accuracy` result is posted (C-005 pending).
- **Step 11, explanation per forecast** (`engines/forecast/explain.py`, `BE_FORECAST_EXPLAIN=1`). Per served
  branch, from code only: model, decision and reason; accuracy to date (live, else the backtest holdout, labelled);
  per day the range and the calendar drivers with their past effect on that branch (no past occurrence: unknown,
  never 0), as i18n keys with ar / en templates the code fills. In-process only (C-007 pending).
- `get_forecast` tool description now says what is published (daily net sales, 14 days). Its `horizon_days <= 28`
  argument is in the .NET integration table, so changing it to 14 is logged as pending (F-16), not done.

### CI: pip-audit with the CPU torch build; no ML = nothing published again
- `security` job: pip-audit stopped on `torch==2.16.0+cpu` (the image's CPU build from download.pytorch.org, a local
  version PyPI does not list). The hashed audit now leaves torch out (`--no-emit-package torch`), and a second step
  audits torch by its PyPI version, read from `uv.lock` (`2.16.0` today). Workflow only.
- `image` job: the no-ML image published a forecast for the multi-POS tenant (its branches only reach the baselines,
  so no ML package was ever imported). ADR-0002 says a broken image publishes nothing, so `ForecastEngine.run` now
  imports every declared package up front and fails with `MissingDependencyError`. Test:
  `test_no_ml_publishes_nothing_even_when_only_baselines_would_run`. Forecasts with the ml extra are unchanged.

### Step 5a: net sales as orders × AOV, built, **off** (engine 0.12.0)
- `engines/forecast/decompose.py` (`BE_FORECAST_ORDERS_AOV=1`): one more net_sales candidate, `orders_x_aov`. Per
  branch and origin it multiplies two forecasts. Orders come from the step 7 pooled LightGBM fitted on the tenant's
  orders (same settings, its own fits per origin). AOV is the mean of the last 4 usable same-weekday values of
  net_sales / orders (days with orders > 0 only; a day without orders has no AOV, never 0). Everything is point in
  time, and the candidate goes through the same backtest, selection and holdout gate (rule 7). The choices were
  fixed before the first run, not tuned. With the switch on, the config hash records the orders model's settings
  even when `BE_FORECAST_POOLED_LGBM=0`, and a tenant without orders gets a run warning.
- Results on the dev windows, **public benchmark, not client accuracy** (daily; weekly totals beside them; the range
  is the paired store bootstrap 95% of rel. MASE):

| Config | Sandwich rel. MASE / WAPE / bias | weekly WAPE | rel. MASE range |
|---|---|---|---|
| 0.11.0 (the default) | 0.8516 / 13.87 / +2.03 | 9.06 | [0.8345, 0.8700] |
| 0.12.0 with orders × AOV | 0.8523 / 13.88 / +2.03 | 9.07 | [0.8347, 0.8709] |

- Verdict: no better than 0.11.0 (the gate serves it at 1 of 240 store-origins), so **off**. It runs on Sandwich
  only: the second benchmark has visitors and no money, so it has no AOV (the runner prints that it did not run).
  With the switch off, 0.12.0 forecasts exactly as 0.11.0; the version moves because the config hash gained the
  switch.
- Not in this step (5b, needs Mohamed and .NET, contract C-002): `orders` and `aov` published as their own
  `ForecastResult`s, AOV = forecast net_sales / forecast orders, and the consistency gap.
- Benchmark: `_fit_origin` fits the pool of a named class, and `fit_pool` replaces the inline pooled fitting
  loop; the orders fits are made once per origin, like the pooled ones (Sandwich dev +27 s with the switch on).

## Moved to the public monorepo (branch `ai/main`, 18 Dec 2026)
- The AI service now lives in `ai/` of the shared BranchEye repo, branched from its `develop`, as one fresh commit
  (engine 0.11.0, same code as `ai/forecast-complete` 13f5e22). The old private history is not carried over.
- The repo is public, so it holds **no data**: `datasets/` (coffee_chain included), `data/external/*` and every
  `*.csv/*.parquet/*.xlsx` are git-ignored (`ai/.gitignore`, which also ignores `.env*`, local caches and model
  weights). Only the four Saudi calendar tables in `data/calendars/` are committed: public reference tables the
  engine reads at runtime. README "Datasets" says where to get each dataset. Notebook outputs are stripped.
- Tests that read `datasets/coffee_chain` are reported as skipped when it is absent (`tests/conftest.py`; the reason
  is allowed in `tests/skip_guard.py`). Where the data is present they run as before.
- `scripts/container_smoke.py` uses the multi-POS tenant (generated in code) when coffee_chain is absent.
- CI (`.github/workflows/ai.yml`) runs only for changes under `ai/`; gitleaks reads `ai/.gitleaks.toml` (allows the
  documented mock dev keys only) instead of `.gitleaksignore`, whose fingerprints named the old commits.

## Unreleased: forecast complete (branch `ai/forecast-complete`)

### Step 7c: per-branch bias correction (built, **off**), foundation models in the image (still **off**) (engine 0.11.0)
- Mohamed approved the foundation models for production on one condition: fix the bias first. Bar (his): with the
  correction, bias on both datasets within 0.5 points of 0.9.0 and rel. MASE still better than 0.9.0. **Not met on
  Recruit**, so `BE_FORECAST_FOUNDATION` stays off.
- `engines/forecast/bias.py` (`BE_FORECAST_BIAS=1`, brought forward from the intervals step): after selection the
  served model's points (whatever is served) are multiplied by one factor per branch: sum(actual) / sum(forecast)
  over that model's own backtest rows of the last 8 origins whose windows end by the cutoff (point in time), shrunk
  toward 1.0 by n / (n + 4), capped to ±10%, 1.0 with fewer than 2 origins. Never changes the served model (rule 7:
  the gate judges the uncorrected candidates); closures stay 0; the factor is written into `selection.reason`, so
  no contract change. Parameters fixed before the first run, not tuned.
- Results, dev windows, **public benchmark, not client accuracy** (daily; range = paired store bootstrap 95% of the
  served MASE ratio vs v0.7.1; the "without correction" rows are the 0.10.0 runs, the same code path):

| Config | Sandwich rel. MASE / WAPE / bias | vs v0.7.1 |
|---|---|---|
| 0.9.0 (reference, the default) | 0.8516 / 13.87 / +2.03 | 0.9870 [0.9703, 1.0004] |
| foundation, no correction | 0.8236 / 13.37 / +2.15 | 0.9546 [0.9247, 0.9842] |
| foundation + correction | 0.8279 / 13.45 / +1.13 | 0.9596 [0.9363, 0.9830] |
| correction alone (0.9.0 models) | 0.8565 / 13.96 / +0.90 | 0.9927 [0.9756, 1.0084] |

- Verdict: foundation + correction beats 0.9.0 on rel. MASE on both, and Sandwich bias is better than 0.9.0, but
  on the second (internal-only) benchmark the bias missed the 0.5-point bar: **foundation stays off**. The correction lowers |bias|
  everywhere it ran but costs rel. MASE everywhere (Sandwich +0.004 to +0.005): **off**. The second benchmark with
  the correction alone was not run (Sandwich already shows the accuracy cost, and foundation is off).
- Image: the `foundation` extra (CPU torch 2.16.0+cpu, chronos-forecasting, tirex-2) is installed and the weights
  are baked into `/opt/hf` at build time at the pinned revisions (`scripts/fetch_foundation_weights.py`, its own
  layer, the only build step that calls Hugging Face; TiRex-2's duplicate `model.ckpt` is skipped, it loads from
  safetensors). The build loads each model and forecasts with `HF_HUB_OFFLINE=1`; the container runs with
  `HF_HUB_OFFLINE=1`, `TRANSFORMERS_OFFLINE=1`, `TORCHDYNAMO_DISABLE=1` (TiRex-2 calls `torch.compile`, which needs
  a C++ compiler the slim image lacks; eager gives the same forecasts to 4 decimals). Checked: a demo run with
  `BE_FORECAST_FOUNDATION=1` inside `--network none` as the app user scores both models and serves chronos3 (19.4 s
  vs 15.7 s off). `UV_NO_CACHE=1` drops uv's 1.3 GB download cache from the image. `INSTALL_FOUNDATION=false` builds
  without them. Image (docker disk usage / compressed): **1.92 GB / 423 MB → 3.81 GB / 1.15 GB** (torch 705 MB,
  weights 640 MB). Trivy (fixable HIGH/CRITICAL) clean; pip-audit now covers the foundation extra too, clean. CI
  image job timeout 30 → 45 min.
- Runtime: Sandwich dev 129 s (0.10.0 foundation, cold cache) → 77 s with the correction (warm cache).
  The correction itself costs nothing measurable.

### Step 7b: ensemble and foundation models (Chronos-3, TiRex-2), built, both **off by default** (engine 0.10.0)
- `engines/forecast/foundation.py` (`BE_FORECAST_FOUNDATION=1`): `chronos3` (amazon/chronos-3-small) and `tirex2`
  (NX-AI/TiRex-2-fevbench), zero-shot on CPU, univariate, revisions pinned. Per origin, one batch over all the
  tenant's branches: each branch's usable values up to the origin (last 512 days; a day with no usable value is NaN,
  never 0); the median is the point, published intervals stay conformal. Each is one more candidate through the same
  backtest and holdout gate (rule 7). No calendar covariates; Chronos-3's text steering (a hosted LLM) is never used.
- Licence check before use: Apache-2.0 in the Hugging Face model cards (chronos-3-small, TiRex-2-fevbench) and in the
  GitHub LICENSE files (amazon-science/chronos-forecasting, NX-AI/tirex-2). Weights live in the Hugging Face cache,
  never in the repo.
- Contamination: the default TiRex-2 checkpoint was pretrained on LOTSA, which holds Recruit's `restaurant` data, so
  the fev-bench-decontaminated checkpoint is used. Chronos-3 is decontaminated against fev-bench by its authors
  (TRAINING_DATA.md).
- New `foundation` extra (chronos-forecasting, tirex-2, CPU torch): not in the Docker image or CI. Switched on
  without it, the engine warns ("foundation extra is not installed") and runs without these candidates.
- `engines/forecast/ensemble.py` (`BE_FORECAST_ENSEMBLE=1`): `ensemble`, the equal-weight mean of the best statistical
  model (auto_ets / theta / auto_arima), `pooled_lightgbm` and, when on, the best foundation model. "Best" at an origin
  is the lowest mean scaled error over the branch's last 8 origins, counting only days on or before that origin
  (point in time). Its backtest rows are built from its members' rows (no second fit). One more candidate, same gate.
- Benchmark harness: the foundation forecasts are computed once per origin in the parent process (and cached on disk
  under `data/external/results/.foundation_cache`). Store workers never load a model: a fold whose origin was not
  precomputed is skipped and counted (`foundation_misses`). The first two Recruit runs loaded torch in 16 workers
  and ran out of memory; they were discarded.
- Results, dev windows, **public benchmark, not client accuracy** (daily; the reference is 0.9.0; the range is the
  paired store bootstrap 95% of the served MASE ratio vs v0.7.1):

| Item vs 0.9.0 | Sandwich rel. MASE / WAPE / bias | vs v0.7.1 | Verdict |
|---|---|---|---|
| 0.9.0 (reference) | 0.8516 / 13.87 / +2.03 | 0.9870 [0.9700, 1.0001] | |
| ensemble | 0.8539 / 13.88 / +1.64 | 0.9897 [0.9768, 1.0025] | fails: **off** |
| foundation | 0.8236 / 13.37 / +2.15 | 0.9546 [0.9255, 0.9847] | beats both on rel. MASE and WAPE, bias worse: **off, held** |
| ensemble + foundation | 0.8315 / 13.52 / +1.73 | 0.9637 [0.9343, 0.9914] | worse than foundation alone on both |

  Holiday weeks (rel. MASE): Sandwich 0.8733 → 0.8372 (foundation), 0.8561 (ensemble).
  Served (store-origins): foundation on, Sandwich chronos3 54%, tirex2 17%.
  No failed store-origins. Foundation folds skipped (not precomputed: cutoff before the store's origin):
  Sandwich 0.
- Why foundation stays off although it wins on rel. MASE and WAPE on both: (1) the bias gets worse on both, much
  more on the second benchmark (forecasts lower); (2) turning it on in production needs the `foundation` extra
  (torch) in the image and the weights fetched from Hugging Face, an external service: Mohamed's decision (CLAUDE.md).
  The ensemble fails Sandwich alone and adds nothing on top of the foundation models.
- Runtime: Sandwich dev benchmark 78 s (0.9.0) → 129 s with foundation (82 s with the cache warm), on CPU.
- Not built: calendar covariates for the foundation models, larger Chronos-3 sizes, the default TiRex-2 checkpoint
  (contaminated), text steering (never).

### Step 7: pooled LightGBM, Tweedie **on by default**; Hijri lag and distances built, **off** (engine 0.9.0)
- `engines/forecast/pooled.py`: `pooled_lightgbm`, one LightGBM per origin over all the tenant's branches (usable
  days only, point in time), target scaled by the branch's last 28 usable days at the anchor, direct 1-14 days
  (horizon a feature), same-weekday lags 14-35 days, the 7-day mean 14 days back, weekday, the step 4 calendar
  dummies (as inputs, whatever `BE_FORECAST_CALENDAR` says). No day of month, no branch id; gaps stay NaN. It is one
  more candidate per branch, through the same backtest and holdout gate (rule 7 unchanged). Fits are cached per
  origin and shared by every branch.
- Switches: `BE_FORECAST_POOLED_LGBM` (on), `BE_FORECAST_POOLED_TWEEDIE` (on: variance power 1.1-1.5 chosen per
  origin, tenant-wide, on the 8 weekly folds ending 70+ days before it, so never on a holdout; fewer than 3 folds:
  L2), `BE_FORECAST_POOLED_HIJRI` (off: same Hijri date a Hijri year back, 354/355 days, plus the 7-day mean around
  it), `BE_FORECAST_POOLED_DISTANCE` (off: days to/since Eid in Hijri countries and payday where known, capped at 45).
  All Hijri and calendar inputs are as known at the origin (moon-sighting overrides announced later are not used:
  the step 4 leakage test, reused for the Hijri lag and the Eid distance).
- Benchmark harness: with the pooled model on, every origin is fitted once (in parallel) over the run's stores only,
  data up to the run's last origin; each store-origin run may ask only for origins up to its own (`pool_until`
  guard). Rows carry `pooled_point` (the pooled model alone, for information).
- Fixed during the runs (test first): a store with no data before an origin broke the Tweedie power choice
  (empty series without a date index); the first Tweedie run on the second benchmark had failed store-origins and
  was discarded. All numbers below are from the final code.
- Results, dev windows, **public benchmark, not client accuracy** (daily; 0.8.0 default forecasts = 0.7.9's, so its rows are the reference):

| Item vs 0.8.0 | Sandwich rel. MASE / WAPE / bias | Verdict |
|---|---|---|
| 0.8.0 (reference) | 0.8523 / 13.89 / +2.03 | |
| pooled LightGBM | 0.8516 / 13.87 / +2.03 | beats both: **on** |
| + Tweedie | 0.8516 / 13.87 / +2.03 | beats both: **on** |
| + Hijri lag | 0.8516 / 13.87 / +2.03 (identical) | not measurable: **off** |
| + distances | 0.8516 / 13.87 / +2.03 (identical) | not measurable: **off** |

  Sandwich bias to 4 decimals: 2.0288 → 2.0257. Holiday weeks (rel. MASE): Sandwich 0.8727 → 0.8733 (pooled and
  Tweedie). Bottom-up tenant totals (rel. MAE vs seasonal naive totals): Sandwich
  0.8942 → 0.8923. Served pooled: Sandwich 0% of store-origins.
  Paired store bootstrap, served MASE ratio (95%): vs 0.8.0 Sandwich 0.9992 [0.9975, 1.0000];
  vs v0.7.1 Sandwich 0.9870 [0.9700, 1.0001]. The pooled model alone vs v0.7.1's served forecast (plan step 7
  acceptance): it wins on the second benchmark; Sandwich
  1.0153 [0.9706, 1.0558] (does not win: 10 stores give it little to pool).
- Caveats: on Sandwich the pooled model is never served; its tiny gain there comes from selection side effects
  (one fallback changed), not from pooled forecasts. Why the Hijri and distance items can't be measured: Sandwich
  has 9 months of data (no year-ago day), the second benchmark's dev data covers a single year (no training
  row has a Hijri year-ago value), and neither has Eid or a declared payday (US, JP). They are proven on synthetic
  tests only. Not built: Chronos-2 (D5, needs your approval for the download), the step 2b flags as pooled features.

### Step 4: calendar in the models, built and **off by default** (engine 0.8.0)
- `engines/forecast/calendar_features.py` turns the step 3 calendar into model inputs, point in time (each backtest
  origin sees only overrides announced by then): holiday, day before / after, payday (SA), Ramadan, last 10 nights,
  Eid eve / days 1-3 / days 4-7. Hijri events for SA, AE, EG only; declared public holidays per branch
  (`BranchMeta.country/city/payday_day/holidays`; country and city come from the branch list).
- AutoARIMA: regression on the dummies with SARIMA errors (dummy kept only with 3+ days in the window). ETS and
  Theta: day classes with a factor learned from the branch's own past days of that class (3+ needed, else no
  factor); those days are left out of the fit. LightGBM: dummies as features (experimental). Baselines unchanged.
- Backtest rows carry `segment` (eid, ramadan, holiday_week, normal). Not yet in the published summaries: that is
  contract C-003, held.
- Synthetic Ramadan proof (labelled synthetic): from an origin just before Ramadan, ETS, Theta and ARIMA with the
  calendar halve the Ramadan-day error of seasonal naive and of themselves without it. Leakage test: an override
  announced after an origin does not change that origin's calendar.
- **Failed the accuracy bar** (§11.2), so `BE_FORECAST_CALENDAR` defaults to off and 0.8.0 forecasts equal 0.7.9's.
  Dev windows, public benchmark, not client accuracy (daily; weekly totals in brackets):

| Dataset, segment | 0.7.1 rel. MASE | 0.7.9 rel. MASE / WAPE / bias | calendar on rel. MASE / WAPE / bias |
|---|---|---|---|
| Sandwich, all | 0.8628 | 0.8523 / 13.89 (8.43) / +2.03 | 0.8517 / 13.86 (8.26) / +1.91 |
| Sandwich, holiday weeks | 0.8716 | 0.8727 / 18.67 (13.75) / +11.11 | 0.8633 / 18.52 (13.33) / +9.29 |
| Sandwich, normal | 0.8604 | 0.8467 / 12.94 (7.77) / +0.24 | 0.8485 / 12.94 (7.70) / +0.46 |

  Sandwich improves on holiday weeks (bias +11.1% → +9.3%) and slightly worsens on normal weeks; Recruit worsens
  on holiday weeks in MASE while its bias shrinks. Ramadan and Eid are not in either dataset: only the synthetic
  proof covers them. Not built (plan step 4 items left): the `event_naive` baseline and the `no_event_history`
  flag (contract). The features become inputs of the global model (step 7).

### Step 3: Saudi calendar (`data/calendar.py`, engine unchanged)
- One deterministic calendar per date: Umm al-Qura Hijri date (`hijridate`, MIT, new runtime dependency), Ramadan
  day and last 10 nights, Eid al-Fitr and al-Adha windows, Arafah, Founding and National Day, payday (default the
  27th, moved off a weekend), Hajj and Umrah seasons for Makkah and Madinah, school holidays and Riyadh Season
  (unknown until a cited source is entered). Details in `docs/CALENDAR.md`.
- Point in time: moon-sighting overrides count only from their announcement; `changed_dates` and
  `forecasts_to_rerun` list what an override affects.
- Weekend per country with effective dates (SA Fri-Sat since 29 Jun 2013, AE Sat-Sun since 2022, EG Fri-Sat;
  US and DE for the demo and benchmark data). Marts `is_weekend` is now per branch country, `<NA>` with a warning
  when the country is unknown (was Sat-Sun everywhere; closes F-06).
- Not used by the models yet (step 4), so no forecast changes.

### Code review of the gate fix (engine 0.7.9)
`/code-review high` on 0.7.8 found three important issues; fixed tests first (`tests/test_forecast_gate.py`):
- The fallback baseline was ranked on the holdout, which tunes on it (CLAUDE.md rule 7) and biases the gate. It
  could also serve a baseline marked unstable (e.g. `naive`). Decision (Mohamed): the
  fallback is again the best **stable** baseline on the selection folds; the holdout is pass/fail only.
- The 6/5-fold holdout now needs 8 selection folds left (was 6), so branches of 150-165 days keep the 3-fold
  holdout and are not pushed below 4 shared folds by skipped folds.
- The 3-fold holdout scales with the horizon (`horizon + 2 × step`; 28 days at the default).
- Dev windows (public benchmark, not client accuracy), against 0.7.7 / 0.7.8: Sandwich relative MASE 0.8523
  (0.8628 / 0.8458), WAPE 13.89% (14.07% / 13.75%). Beats 0.7.7 on both datasets; gives back part of 0.7.8's gain, which partly came from the holdout pick.
  Details in `docs/review/FORECAST_REVIEW_1.md` §7.
- Not fixed (pre-existing / nits, recorded in §7): the fallback report shows the chosen model's holdout MASE, not
  the served baseline's (changing it is a contract change); interval calibration has fewer folds on long histories.

### Holdout gate fix (engine 0.7.8)
- When the chosen model fails the holdout gate, the simple baseline with the lowest MASE on the shared holdout rows
  faces the gate (was: the baseline ranked first on the selection folds). The holdout never ranks a fitted model.
- The holdout holds 6 weekly folds (else 5) when at least 6 selection folds remain, else 3 as before.
- Dev windows (public benchmark, not client accuracy): Sandwich relative MASE 0.8628 → 0.8458, WAPE 14.07% →
  13.75%. Kept on. Details in `docs/review/FORECAST_REVIEW_1.md` §6.

### Step 2b: data cleaning, built and **off by default** (engine 0.7.7)
- New day classes from canonical values only, point in time:
  - `outlier`: robust z against the same weekday's previous 8 normal days;
  - `pre_shift`: days before an abrupt, lasting level shift, with at least 56 days after it;
  - `promotion`: unusually high discount share, only when the source carries discounts.
- When on, flagged days are not used for training or the engine's own scoring. New `ForecastDayCounts` fields (C-012).
- **Failed the accuracy bar.** On the development windows every variant improved WAPE but worsened relative MASE on
  both datasets (high spikes removed pull the level down; small stores lose). So `BE_FORECAST_CLEANING` defaults
  to off, and 0.7.7 gives the same forecasts as 0.7.6. The idea moves to the global model (step 7) as features
  rather than dropped days.

| Variant (dev windows, public benchmark, not client accuracy) | Sandwich WAPE / rel. MASE |
|---|---|
| 0.7.6, no cleaning | 14.07 / 0.8628 |
| all flags | 13.53 / 0.8700 |
| outliers only | 13.53 / 0.8700 |
| level shifts only | 14.07 / 0.8628 |
| low outliers only | 13.91 / 0.8727 |

### Full review after step 2 (engine 0.7.6)
- `regular_series`: the v0.7.1 failure rules (a weekday with no own value, more than 20% filled) are checked before
  the "too short" skip, so a series both gappy and short stays a failed fold.
- Selection: a model that skipped some selection folds is left out of the comparison when keeping it would leave
  fewer than 4 shared folds (young branches no longer fall back to seasonal naive because of it).
- Benchmark harness: only days the engine would score are scored (a 0 or negative day is not); a failing baseline
  refit falls back to seasonal naive instead of losing the store-origin.
- Reproducibility: both dev benchmarks of v0.7.1 and 0.7.5 re-run from a clean state reproduce every saved row.
- Plan §11: accuracy push (new order, accuracy bar, effort policy).

### Step 2: missing data (engine 0.7.5)
- `regular_series` no longer back-fills (CLAUDE.md rule 6; found by the Phase 0 code review). Every v0.7.1 rule is
  otherwise kept: a gap takes the last EARLIER same-weekday value (from before the window too); a weekday with no
  usable value of its own in the window is a failed fold; more than 20% filled days is a failed fold.
- A weekday with no value in the whole history (e.g. an undeclared weekly closure) is a failed fold, as in v0.7.1. A weekday first seen inside the window is no longer back-filled: the series starts after it. If that leaves
  fewer days than the model's declared minimum (56; 98 for LightGBM via `LGBM_MIN_DAYS`), the new
  `InsufficientHistory` is a skip, like a usable history under the minimum. At live time the warning and reason say "too little regular history"; the `decision` field stays `live_fit_failed` (a new value would be a .NET contract change).
- 0.7.2 to 0.7.4 were intermediate designs found by four code review passes (fits on 14 days; fill-age limits that
  cut history mid-series or failed new branches); never released, benchmarked only partially and discarded.
- Property test (hypothesis, new dev dependency) over long histories and short windows: no model input value comes
  from a later date. Tests pin that a missing day is never a usable 0 (only a confirmed genuine zero is).

### Step 1: public benchmark, engine unchanged (v0.7.1)
- `eval/benchmarks/`: loaders for Sandwich Analytics Part II (CC BY 4.0) and Recruit Restaurant Visitor Forecasting
  (Kaggle, internal evaluation only) into one canonical daily frame (`tenant, branch_id, date, net_sales, orders,
  aov`) plus hourly where receipts have times; data quality report per dataset. A day without data has no row
  (unknown, never 0); money a source doesn't carry is NaN.
- `eval/forecast_benchmark.py`: prequential runner. The unchanged engine at each weekly origin (one grid shared by
  every store), scored on origin+1 .. origin+14 next to seasonal naive and the best baseline on the same history.
  Sample sizes fixed in code (Sandwich all 10 stores; Recruit two disjoint seeded samples). Results kept per engine
  version + config hash and written atomically; failed store-origins recorded and counted.
- **Test window (rule 7):** only the two engine keys in the committed `eval/benchmarks/test_freeze.json` may run it,
  once each per dataset and at most twice (enforced in code), and none before the step 12 freeze sets `after`:
  `before` = v0.7.1 (`0.7.1-02aaef1f-812906e3`: version, config hash, engine source fingerprint), `after` = the final
  engine (needs the before run first and a development run on every dataset). A started run claims its slot atomically; the claim is released only if the run fails before any result is written. The source fingerprint covers the engine's main modules (engines/forecast, engines/base.py, contracts results/data/common, data/snapshot.py; tracked and untracked-not-ignored files), not the harness. Library versions are recorded per run (pinned by `uv.lock`); a test run refuses other versions than its development run recorded, missing model libraries, uncommitted engine files, and results whose engine source changed mid-run. `BE_EXTERNAL_DIR` lets the step 12 worktree share data and results. Recruit test stores never overlap a
  development run's; Sandwich is a time split.
- `docs/review/PUBLIC_DATA_BACKTEST.md`: the development baseline every later step is compared with. Every number
  labelled "public benchmark, not client accuracy".
- Reviewed with `/code-review high` (five passes) and `/simplify` (no number changed: all rows identical before
  and after). Unknown Sandwich money stays NaN in the daily and hourly frames; Recruit holiday weeks use every
  flagged holiday (the file flags weekend days only when they are real holidays).
- `data/external/` (git-ignored, docker-ignored) with `SOURCES.md` (licences, citations, sha256);
  `datasets/client_demo/` git-ignored and docker-ignored; the container smoke test checks both are absent.

## Phase 0, build and prove (merged as `9e0418a`)

### Deployment
- Dependencies locked with uv (`uv.lock`, ADR-0001); ruff pinned at 0.17.7.
- Docker image installs the `ml` extra from the lock and fails the build on any install error; installs `libgomp1`
  for LightGBM and applies Debian security updates; non-root user (uid 10001); `HEALTHCHECK`; `.dockerignore`
  keeps local environments, caches, notebooks and Kaggle data out (F-01, F-21, N-08).
- A missing or unloadable package raises `MissingDependencyError`, never a silent seasonal-naive fallback;
  `/internal/health` answers 503 naming it; run responses carry `outcome` (C-001, ADR-0002; N-01).

### CI
- `.github/workflows/ai.yml` runs on every PR: ruff (lint and format), hadolint, mypy (strict on `app`,
  `contracts`, `clients`, `agent`), pytest on Python 3.11 and 3.12 with the `ml` extra and a 90% coverage gate,
  contracts drift check, pip-audit, bandit, gitleaks, trivy, and both container smoke tests on the built image
  (F-02, N-02, N-05, N-07).
- `tests/skip_guard.py`: with `BE_STRICT_SKIPS=1` (CI) any skip other than the known "no Kaggle data" ones fails.
- `.pre-commit-config.yaml`: ruff, gitleaks, hadolint.

### Fixes found on the way
- `httpx2` declared in `dev` (F-03).
- Signal id digest marked `usedforsecurity=False` (bandit B324); ids unchanged, pinned by a test.
- 23 mypy errors fixed without behaviour change.

### Docs
- README (uv install, test count), ARCHITECTURE (forecast implemented), LOCAL_MODELS (no eval results exist yet),
  FORECAST_ENGINE (install and deployment), CLAUDE.md (F-18).
- Notebook 03: the saved output that printed LightGBM "accuracy 89.71" is cleared (F-20).
