# Pre-launch hardening and forecast accuracy: final report (Final Approval Gate)

22–23 Dec 2026. Workflow: "Production Hardening & Forecast Accuracy Improvement" v3.2 (Mohamed). **Nothing is
merged, released, deployed or switched on.** On 23 Dec Mohamed approved opening this branch as a pull request into
`ai/main` for review; merging still needs his (or a teammate's) review and approval.

## Chronos-3 for all branches: approved with conditions (23 Dec 2026), not part of this PR
Mohamed approved it as a **separate, isolated PR**: Chronos-3 off by default, the current model kept as the fallback
and not replaced globally, every eligible branch evaluated on its own, a **shadow mode** that scores Chronos-3 against
actual sales without showing it to users, frozen rolling-origin evaluation, and **promotion and rollback criteria
defined before implementation**; no claim of production readiness before real-data validation. The plan with numeric
criteria is on branch `feat/chronos3-shadow` (`docs/plans/CHRONOS3_SHADOW_PLAN.md`) and waits for his approval;
nothing of it is in this PR. The evidence behind the decision:

| Evidence (public data, not client accuracy) | Chronos-3 for all vs Rule 7 as served: relative MASE (95% CI) | WAPE | Weekly WAPE |
|---|---|---|---|
| Sandwich development window (10 US stores, 2012) | **−6.56%** (−8.01, −5.23); every store better | 13.35 → 12.41 | 8.01 → 7.36 |
| New holdout, run once (3 Indonesian outlets, Apr–Sep 2025, out of time) | **−9.9%** (−14.9, −5.0) | 16.39 → 14.74 | 12.33 → 10.70 |

- **For:** two independent datasets (different country, business type and year) agree in direction and size. The
  largest gain is for young branches (−25% in the first months on Sandwich), which is every new client at launch.
  Weekly totals improve too. Cross-learning stays on: turning it off costs 2.4%.
- **Limits:** only 13 stores in total; **no Ramadan or Eid al-Fitr was evaluated** (holdout deviation, §4), while
  launch (1–2 Mar 2027) falls inside Ramadan 1448 (§8); Chronos-3 under-forecast slightly more on the holdout (bias
  −1.8% vs −0.9%); it is one vendor's model. Engine 0.15.0 in this PR stays on Rule 7 as it is.

## 1. Repository, baseline, branches
- Repository: `MohamedElkatry/branchEye` (remote `brancheye`), main checkout on `ai/main`; the 22 Dec review's
  materials sit in a local folder outside the repository.
- `BASE_SHA` = `b14d8d3` (`ai/main`, engine 0.14.0). The remote `ai/main` is still at `b14d8d3`.
- `fix/pre-launch-hardening` (worktree `../brancheye-ai-hardening`): pushed for review as a pull request into `ai/main` (23 Dec), engine **0.15.0**,
  final SHA: the commit holding this report (HEAD of the branch; see `git log`).
- `feat/forecast-accuracy-experiments` (worktree `../brancheye-ai-experiments`): cut from `HARDENED_BASE_SHA` =
  `6a11cc9`; 4 local commits; final SHA `6a74484`.
- Untouched: the assistant's worktree and branch (`feat/assistant-agents`), the `.NET` code, `ai/main`, the main
  checkout's files (only the git-ignored holdout folder was added there, by Mohamed).

## 2. Tasks: status
| Task | Status | Evidence |
|---|---|---|
| 0 identity, baseline, holdout isolation | done | baseline at b14d8d3: 648 passed, 124 skipped (data absent), 0 failed, 92.18% |
| 1 parallel failure isolation (F1, F2) | done | `ea5b267`; 10 fault-injection tests (8 fail on b14d8d3) |
| 2 closure-day states, `day_status` (C-015), F7, F10, F12 | done (F7, F10 corrected after the review) | `6589f21`, `54c1c61` |
| 2b review findings; Chronos-3 batch isolation | done: 14 of 15 findings fixed, F11 deferred | `63094da`, `6a11cc9` (F8), `64f21ed` (F13) |
| 3 POS output parity | done as contract fixtures, **not end-to-end** (normalisers are .NET's) | `4b62e16`, 9 tests |
| 9 provenance | done on the AI side (C-020); persistence is a handoff | `64f21ed` |
| Phase 8 interval diagnostics | done (measure only) | `13c9bb2`, `docs/review/INTERVAL_DIAGNOSTICS.md` |
| 16 Calendar Context Service + tool | done; forecast inputs moved onto it (decision 2) | `468d8fd`, `db21ed8`, `6a11cc9` |
| 10/11 promotions, weekly closures (switches OFF) | done on the AI side; backend is a handoff | `4677660` |
| .NET handoffs (sync, Foodics, raw records, L1–L8, CSV, persistence, promotions, closures, calendar fields) | **HANDOFF_PREPARED · BACKEND_NOT_IMPLEMENTED** | `docs/handoff/` |
| Experiments 1–3 | done on Sandwich development window | `feat/...` `6a74484`, `docs/review/EXPERIMENTS_REPORT.md` |
| 17 grouped Ramadan effects | code + SYNTHETIC tests only | `32fa68e` |
| Independent review of the hardening branch | done: 7 findings, all fixed with failing tests first | `54c1c61` |
| In-session `/code-review high` and security review (23 Dec) | code review: 10 findings, all confirmed and fixed with a failing test first; security review: no high or medium vulnerability, one hygiene note fixed | `b303152` |
| PR #2 review (Graphify) and service hardening (23 Dec) | 12 review findings, all real, fixed with failing tests (none changes a production number; the holdout's amounts were checked: all plain decimals, the result stands); plus the CI fix, the dev key refused outside dev, publication retries, .NET client errors; Graphify's second review (duplicate results on a retry, 429/408, smoke tests in production mode) fixed too | the PR head |
| New final holdout (decision 3) | **run once** (23 Dec 2026), with a protocol deviation (§4) | `1668224`, `a2547d5`, `9f1e51f`, `6e7d58b`, `c461769` |

The 15 review findings (`FORECAST_ANY_POS_PLAN.md` §7, 22 Dec 2026): F1–F7, F9, F10, F12–F15 fixed; F8 fixed with
decision 2; **F11 not fixed: hourly forecasting is unsupported in 0.15.0** (stated in `docs/FORECAST_ENGINE.md`): with
the production calendar setting the hourly split has no Ramadan or Eid day classes and would use normal-day hour
shares on those days. It is off (`BE_FORECAST_HOURLY=0`), nothing consumes it, and the contract has no hourly field
(C-004 pending). Full table: `docs/plans/PRE_LAUNCH_HARDENING.md`.

## 3. Tests and CI evidence
| State | Result |
|---|---|
| b14d8d3 (baseline, no data) | 648 passed, 124 skipped, 0 failed, coverage 92.18% |
| 6a11cc9 (with the demo data linked) | 857 passed, 22 skipped, 0 failed, coverage 95.53% |
| 54c1c61 (final engine code, demo data) | **867 passed, 22 skipped, 0 failed, coverage 95.65%** |
| 7d5f780 (final; engine unchanged since 54c1c61) | **872 passed, 22 skipped, 0 failed, coverage 95.65%**; ruff, format, mypy, contract docs and bandit clean |
| code-review fixes (23 Dec) | **884 passed, 22 skipped, 0 failed, coverage 95.63%**; ruff, format and mypy clean; parity with 0.14.0 unchanged |
| PR #2 review fixes and service hardening (23 Dec; the PR head) | **903 passed, 22 skipped, 0 failed, coverage 95.72%**; ruff, format, mypy clean; the Sandwich development benchmark rerun on this code: all 3,360 rows identical to 0.14.0 at production defaults (points, bounds, served models); synthetic 126/126 and demo 42/42 identical |
Ruff, ruff format and mypy clean at every commit; contract docs regenerated (`make contracts`) with C-015 and C-020.
The 22 skips are the Rossmann and public-benchmark files deliberately kept out of test runs (Rossmann licence; the
spent test windows). Every fix has a test that fails on the commit before it (red runs recorded in the CHANGELOG).

## 4. Holdout isolation
- The old public test windows (Sandwich 2013-01-01..03-24, Recruit 2017-01-01..04-08) were opened on 19 Dec 2026
  and are spent; **they were not run again** in this workflow (the harness's freeze file refuses them; the
  experiments drop every row after the development end on load and check it).
- New final holdout (decision 3, approved): Indonesian food-and-beverage POS data, Mendeley `kcgf45y24m` v2,
  CC BY 4.0, January–September 2025. Protocol, guard and published checksums committed at 23:26 (`1668224`) before
  Mohamed downloaded the files (23:36–23:37, browser: Cloudflare blocks scripts); the final-run code committed at
  23:50 (`a2547d5`), after the files arrived, without any process reading them; both files verified against the
  published sha256 without reading a row (`9f1e51f`). Git-ignored. Key frozen at the gate: `0.15.0-aad028fd-89e1c05e`
  (`6e7d58b`). A first attempt stopped at the header, as designed, before any value was read (`NetSales` was not in
  the name list: `c461769`). **The single run (23 Dec, 12:45):** 3 outlets, 23 weekly origins, forecast days
  10 Apr–24 Sep 2025, 966 rows (PUBLIC_BENCHMARK, out of time):

  | | Rel. MASE | WAPE micro / macro | Bias | Weekly WAPE |
  |---|---|---|---|---|
  | Engine as served (Rule 7) | 0.907 (−9.3% vs seasonal naive, CI −14.6 to −4.7) | 16.39% / 17.49% | −0.91% | 12.33% |
  | Seasonal naive | 1.000 | 18.13% / 19.33% | −0.71% | 10.76% |
  | Chronos-3 alone | **0.817 (−9.9% vs the engine, CI −14.9 to −5.0)** | 14.74% / 15.81% | −1.81% | 10.70% |

  Intervals calibrated (coverage 0.819, CI 0.755–0.874). **Deviation:** the reused harness started origins at 98 days
  of history (its `MIN_HISTORY_DAYS`), not the protocol's 56, so **Ramadan and Eid al-Fitr were not forecast or
  scored**; only Eid al-Adha (18 rows, every method under-forecast by 16–20%). Not rerun (one run only); the dataset
  is now opened, so any later use is `CONTAMINATED_REUSE`. Chronos-3's training cutoff (15 Jan 2025, per the review)
  was not re-checked before the run. Full log: `docs/plans/NEW_HOLDOUT_PROPOSAL.md`.

## 5. What changes for production (engine 0.15.0 against 0.14.0; defaults unchanged)
- Schema (additive): `ForecastPoint.day_status` (C-015), `ForecastProvenance.calendar_version` (C-020).
- Numbers change only where intended: a branch whose source confirms 14+ days without a learnable day is excluded
  (F7); several sales sources: completeness from the live ones (F10); a sale before the declared opening no longer
  hides a late start (F12); a declared closure date says `declared_closure`; failures stay in the failing branch or
  target (F1–F6); **Kuwait, Qatar, Bahrain, Oman and Jordan get Ramadan and Eid inputs** (decision 2, F8).
- **Parity where none of that applies:** Sandwich development run, 0.15.0 against 0.14.0: all 3,360 rows identical
  (points, bounds, served models). Two more fixed snapshots, 0.14.0 (`b14d8d3`) against the final engine at production
  defaults with the foundation models off (see §11 for why): the 9-branch synthetic tenant **126 of 126 points
  identical** and the demo tenant (confirmed `data_until`) **42 of 42**, same served models and statuses; rerun after the
  23 Dec code-review fixes: still identical.
- Per-country before/after of decision 2 (8 one-country synthetic tenants, 3 stores, horizon over 1 Ramadan 1448,
  production defaults, foundation off since it takes no calendar input): **no published number changed in any
  country** (42 of 42 points identical in each). Every store was served by a per-branch model (`weekday_mean_4w`,
  `auto_arima`, `theta`), which takes no calendar input with `BE_FORECAST_CALENDAR=0`; the pooled model, which gains
  Ramadan and Eid inputs for KW, QA, BH, OM and JO, was not served on these series. The change reaches published
  numbers only where the pooled model is served (or the calendar switch is turned on); the inputs change itself is
  proven by the 8-country parity test.

## 6. Accuracy evidence (PUBLIC_BENCHMARK, Sandwich development window; not client accuracy)
| Strategy | Rel. MASE change vs Rule 7 (95% cluster CI) | WAPE | Verdict |
|---|---|---|---|
| Chronos-3 for every store | −6.56% (−8.01, −5.23) | 13.35 → 12.41 | eligible for a decision; gain sits in the early short-history origins (−25%) |
| Portfolio gates (realised evidence) | −0.40% (−1.33, +0.42) | 13.25 | not eligible (they wait ~6 weeks, missing the young phase) |
| Cross-learning off (engine as served) | **+2.38% worse** (+0.30, +4.49) | 13.71 | keep on (decision 1: measured, nothing switched) |
| Best bias alternative (shrinkage) | −0.37% (−0.99, +0.27) | 13.25 | none eligible; current correction kept |
| Weekly reconciliation (naive target) | +1.57% worse (+0.49, +2.68) | 13.55 | rejected; keep daily aggregation |
Every store improved under Chronos-3 for all (worst −3.9%); runtime per store-origin 6–7 s, no failures in 720
store-origins. **Out-of-time check on the new holdout (§4): Chronos-3 alone beat the engine as served by 9.9%
(CI −14.9 to −5.0) on 3 Indonesian outlets**, the same direction as Experiment 1, on data no decision had seen. Recruit not run (numbers stay out of the repo); Rossmann not used (licence).

## 7. Interval diagnostics (Sandwich 0.14.0 development, PUBLIC_BENCHMARK)
Calibrated overall (coverage 0.777, CI 0.743–0.804) but over-covering Jul–Oct (0.84–0.89) and under-covering
Nov–Dec (0.66–0.68); holiday weeks over-forecast by 8% (misses mostly below the lower bound); 30% of rows had no
interval (rejected by the acceptance rule). No interval change proposed on this alone.

## 8. Calendar coverage
| Country | Hijri dates and events | Weekend | Status |
|---|---|---|---|
| SA | official: Umm al-Qura + announcements (1447 entered: observed, cited) | Fri–Sat since 29 Jun 2013 | full; no maintenance warning |
| EG, AE, KW, QA, BH, OM, JO | unverified Umm al-Qura fallback, always `expected` | EG, AE (one federal rule) only; Sharjah unknown | partial |
| others | none | where in the repo | partial / none |
Next expected movable event for launch: **Ramadan 1448 begins 8 Feb 2027** (expected, Umm al-Qura; Eid al-Fitr
9 Mar 2027); its confirmation is normal to arrive later. No expected date is missing in the next 18 months. The
observed 1447 starts are entered with their SPA sources (23 Dec 2026, at Mohamed's request): 1 Ramadan 18 Feb,
1 Shawwal 20 Mar (crescent not sighted, 30-day Ramadan), 1 Dhu al-Hijjah 18 May 2026. All equal Umm al-Qura, so no
forecast input moved; the maintenance check now reports nothing for Saudi Arabia.

**Launch timing:** launch (1–2 Mar 2027) falls **inside Ramadan 1448**, in its last 8 days (8 Feb–8 Mar 2027 by Umm
al-Qura; Eid al-Fitr about 9 Mar, to be confirmed by the Supreme Court). The first live forecasts are therefore late
Ramadan and Eid al-Fitr days, which no holdout has scored (§4).

## 9. POS readiness L1–L8
No provider is certified at any level. AI-side evidence only for L7 (quality gate, day classes, two-source
completeness, POS parity on contract fixtures); L1–L6 and L8 need .NET evidence
(`docs/handoff/POS_READINESS_L1_L8.md`). Backend items are HANDOFF_PREPARED, none BACKEND_VERIFIED.

## 10. Feature switches (all as before unless listed)
Unchanged defaults: foundation ON, bias ON, weekday intervals ON, workers auto, calendar OFF, cleaning OFF.
New, OFF: `BE_FORECAST_WEEKLY_CLOSURES=0`, `BE_FORECAST_PROMOTIONS=0`. New, explicit, default unchanged:
`BE_FORECAST_FOUNDATION_CROSS_LEARNING=1`. Rule 7 unchanged.

## 11. Risks and open items
- The development benchmarks have been used many times: gains are optimistic; the first client's live accuracy
  (C-005/C-006) is the real test.
- Chronos-3 tenant-wide is eligible on one public dataset only; any switch needs Mohamed's decision and a second
  frozen test.
- Calendar fallback countries use an unverified estimate until their authorities' records are entered.
- The pip-audit exception for CVE-2026-92786 (LightGBM 4.7.0) stays until LightGBM ships a fix: remove it then.
- .NET contracts C-015 to C-020 are pending .NET confirmation; the assistant branch's `get_forecast` must pass
  `day_status` through (C-015 notes).
- **Dev machine only (investigated 23 Dec 2026; not fixed in code):** on macOS a process that uses both torch
  (foundation models) and LightGBM (pooled model) hangs or segfaults, in 0.14.0 and 0.15.0 alike: three copies of
  the LLVM OpenMP runtime load together (torch's, scikit-learn's, and Homebrew's through LightGBM's rpath).
  `OMP_NUM_THREADS=1` and `KMP_DUPLICATE_LIB_OK=TRUE` do not help; starting Python with `DYLD_LIBRARY_PATH` set to
  torch's `lib` folder loads one runtime, and every reproduction passes, the serial engine run included. Linux is not
  affected (GNU OpenMP; the serial 24-branch run in the image, with the pooled and foundation models, completed).
  Details and the command: `docs/FORECAST_ENGINE.md`, install and deployment.
- Security and tenant isolation: no secrets or data committed; the calendar service and tool reject a second tenant
  and unknown branches; caches are per tenant; the holdout is git-ignored and guarded.

## 12. Proposed merge set (for Mohamed's approval; nothing done)
1. `fix/pre-launch-hardening` as a whole into `ai/main` through a PR with CI green (engine 0.15.0): correctness
   fixes, contracts C-015 and C-020 (additive), the Calendar Context Service, diagnostics, handoffs, switches OFF.
   The assistant branch rebases on it afterwards.
2. `feat/forecast-accuracy-experiments`: keep as research; merge only its report and protocol if wanted. No
   strategy is switched on; a tenant-wide or young-branch Chronos-3 rule is a separate decision.
