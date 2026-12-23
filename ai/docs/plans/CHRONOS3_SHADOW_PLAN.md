# Plan: Chronos-3 for all branches, in shadow first (proposal for approval)

**Status: PROPOSAL, nothing implemented** (23 Dec 2026). Branch `feat/chronos3-shadow`, separate from
`fix/pre-launch-hardening`. Mohamed's condition: the promotion and rollback criteria are defined **before**
implementation, so this plan stops here for his approval. Chronos-3 stays off for every customer-facing forecast until
the criteria below pass on the client's own data and Mohamed approves. Nothing here changes the engine, the published
contract or any switch.

## 1. The decision this implements
Mohamed approved serving Chronos-3 for all branches (23 Dec 2026) **with these conditions**: a separate, isolated PR;
Chronos-3 disabled by default; the current production model not replaced globally and kept as the fallback; Chronos-3
evaluated independently for every eligible branch; a shadow mode that compares Chronos-3 with actual sales without
showing its predictions to users; frozen rolling-origin evaluation with branch-level metrics (WAPE, MASE, bias,
interval coverage, latency, resource use); explicit promotion and rollback criteria before implementation; no claim of
production readiness until real-data validation passes; shadow mode collects actual Ramadan data where available.
Sent with it, at his request: shadow needs real sales (none before launch) and somewhere to store its forecasts (a
.NET contract, proposed, not built); this session's own reviews are not independent (he or a teammate reviews before
merge); the criteria in numbers.

## 2. Launch timing (corrected assumption)
Launch (1–2 Mar 2027) falls **inside Ramadan 1448**: 8 Feb–8 Mar 2027 by Umm al-Qura, the published Saudi calendar
(the Supreme Court confirms the start and the end by sighting); Eid al-Fitr about 9 Mar 2027. The first live days are
the last 8 days of Ramadan, inside the last ten nights, then Eid al-Fitr. So:
- live shadow can collect **at most about 8 Ramadan days and Eid al-Fitr** from launch;
- **full-Ramadan evidence must come from the client's own history**: Ramadan 1446 (1–29 Mar 2025) and 1447 (18 Feb–
  19 Mar 2026, observed), both inside the 25 months of history requested from February 2025
  (`docs/dotnet/DOTNET_INTEGRATION.md`, data request). Stage 1 below scores them before anything is shown to users.

## 3. Evidence so far (none on client data)
| Evidence | Chronos-3 for all vs the engine as served | Label |
|---|---|---|
| Sandwich development window (10 US stores, Jul–Dec 2012) | relative MASE −6.56% (95% CI −8.01 to −5.23); WAPE −8.6% (−11.3 to −5.6); better on 10/10 stores | PUBLIC_BENCHMARK |
| New holdout, run once (3 Indonesian outlets, Apr–Sep 2025, out of time) | relative MASE −9.9% (−14.9 to −5.0) | PUBLIC_BENCHMARK |

Limits: 13 stores in total; **no Ramadan or Eid al-Fitr scored** (holdout deviation); cross-learning on (off costs
2.4%). Readiness today: **NOT_READY** for customer-facing use (§11).

## 4. What is compared
- **A, the current model:** engine 0.15.0 as served (Rule 7), unchanged.
- **B, Chronos-3:** Chronos-3's forecast for every **eligible** branch: at least 56 usable days at the origin and not
  excluded by the quality gate. Point: the engine's foundation point method. Intervals: the engine's own interval
  method applied to Chronos-3's errors (what a user would see), not Chronos-3's raw quantiles. Cross-learning on, and
  a batch only ever holds one tenant's series (no information crosses tenants). Where B is not eligible, failed, or is
  guarded out (P3), the branch gets A: **the current model is the fallback**, as in the experiments (strategy B).

## 5. Validation on real data, two stages
**Stage 1: frozen rolling-origin evaluation on the client's own history** (before launch for the first client, once
per tenant after its history import). A protocol file (engine key, origins, horizon, metrics, segments, criteria,
bootstrap) is committed before the run and nothing is tuned on the result. Weekly origins on the nightly run's weekday,
from the first date a branch has 56 usable days to the last full 14-day window; horizons 1–14; only data known at each
origin (`data_until`). It covers Ramadan 1446 and 1447 and both Eids wherever the history does.
Label: OBSERVED_CUSTOMER_DATA (retrospective).

**Stage 2: live shadow, as issued, from launch.** Every nightly run computes and stores B beside the served A; B is
never shown or published to users; it is scored when actuals arrive, with the same scoring as live accuracy (C-005).
At least **4 full weeks** of scored days per branch, including the Ramadan 1448 days from launch (1–8 Mar) and Eid
al-Fitr: the first review is possible around 29 Mar 2027. Label: OUT_OF_TIME_CUSTOMER_VALIDATION.

## 6. Metrics
Per branch (every eligible branch gets its own row), per tenant and per segment (normal days, Ramadan, last ten
nights, Eid al-Fitr and Eid al-Adha windows, public holidays), per horizon bucket (1–7, 8–14):
- accuracy: WAPE (micro and macro), relative MASE (against seasonal naive), bias %, weekly WAPE;
- intervals: 80% coverage and mean relative width;
- operations: Chronos-3 step wall time per run (model load and inference, p50 and p95) and its share of the run, peak
  resident memory of the forecast process, CPU seconds, failures (branch-runs where B could not be produced);
- uncertainty: 95% cluster bootstrap over branches when at least 10 are eligible, otherwise over 4-week origin blocks.

## 7. Promotion criteria (proposed numbers; all must hold)
| ID | Stage | Criterion |
|---|---|---|
| P1 | 1 | **Magnitude:** tenant WAPE change of B against A ≤ **−5%**, with the 95% CI entirely below 0 |
| P2 | 1 | **Breadth:** B has the lower WAPE on **≥ 70%** of eligible branches |
| P3 | 1 + 2 | **Branch guard:** a branch where B's WAPE is **> 10% worse** than A's over both stages keeps A (listed by name); more than 30% of branches guarded out means no promotion |
| P4 | 1 (+2) | **Ramadan and Eid:** on Ramadan and Eid days, B's WAPE change ≤ 0 with the CI upper bound below +10%. If the history holds no Ramadan with 56 usable days before it, no promotion before Stage 2 has scored every Ramadan 1448 day from launch and Eid al-Fitr, and the report says how little that is |
| P5 | 1 and 2 | **Bias:** B's tenant bias within **±5%**, and no more than 2 points worse than A's |
| P6 | 1 and 2 | **Intervals:** B's 80% coverage between **0.75 and 0.85** tenant-wide, and at least 0.70 on Ramadan and Eid days |
| P7 | 2 | **Live confirmation (≥ 4 full weeks):** tenant WAPE change below 0 with the CI upper bound below **+2%**, and B better on **≥ 70%** of eligible branches |
| P8 | 2 | **Reliability:** B produced for **≥ 99%** of eligible branch-runs |
| P9 | 2 | **Runtime:** shadow adds **≤ 10%** to the nightly run's p95 wall time and **≤ 1 GB** to its peak memory; the run ends inside the nightly window agreed with .NET |
| P10 | after 2 | **Approval:** Mohamed approves in writing after reading the validation report; the serving switch is then turned on **for that tenant only** |

**Why two stages, calibrated on development data** (Sandwich development window only, never the holdout;
PUBLIC_BENCHMARK; replaying strategy B against A over consecutive 4-week windows of target dates):

| 4-week window (2012) | Tenant WAPE change (95% CI) | Stores better | Stores ≥5% better | Strict rule | P1 + P2 shape |
|---|---|---|---|---|---|
| 10 Jul–6 Aug (young branches) | −29.5% (−34.4..−23.7) | 10/10 | 10/10 | pass | pass |
| 7 Aug–3 Sep | −5.4% (−14.6..+3.1) | 6/10 | 3/10 | fail | fail |
| 4 Sep–1 Oct | −7.5% (−15.0..−1.4) | 8/10 | 5/10 | fail | pass |
| 2 Oct–29 Oct | +0.7% (−5.8..+7.4) | 2/10 | 1/10 | fail | fail |
| 30 Oct–26 Nov | +0.3% (−2.3..+2.8) | 7/10 | 1/10 | fail | fail |
| 27 Nov–24 Dec | −8.8% (−16.3..−3.0) | 9/10 | 4/10 | fail | pass |
| whole period (24 weeks) | −8.6% (−11.3..−5.6) | 10/10 | 8/10 | pass | pass |

Over the whole period Chronos-3 is better on every store, yet within 4 weeks the result moves a lot: two windows show
no gain at all. The strict rule ("≥ 5% better on ≥ 70% of branches over 4 weeks") passes 1 window in 6, and that is the
young-branch window; for mature branches it would never promote a model that is better on every store overall. So the
long Stage 1 carries the magnitude test (P1, P2), and the 4 live weeks are a confirmation that B is not worse and is
better on most branches (P7), not a fresh 5% proof. P7's shape passes 3 of the 6 windows and fails both windows
without a gain. **Alternative, if Mohamed prefers it:** the strict rule for Stage 2, knowing it may hold Chronos-3 back
for months even when it is better.

## 8. Rollback (after promotion)
A keeps running in shadow after promotion, so a rollback is a switch, effective at the next nightly run.
| ID | Trigger | Action | Calibration (Sandwich development window) |
|---|---|---|---|
| R1 | any full week where B's tenant WAPE is **≥ 15% worse** than A's | revert the tenant | worst week +5.9%; no week ≥ +10% in 24 |
| R2 | a rolling 4-week window where B is worse with the 95% CI entirely above 0 | revert the tenant | never in any window |
| R3 | a rolling 4-week window where B is **≥ 20% worse** than A on one branch | that branch returns to A automatically | worst store-window +17%; weekly branch triggers would be noise (8.4% of store-weeks are ≥ 15% worse) |
| R4 | rolling 4-week tenant bias beyond **±10%** and more than 3 points worse than A's | revert the tenant | B's window bias ranged −4.9% to +7.0% |
| R5 | rolling 4-week 80% coverage below **0.70** | revert the tenant | — |
| R6 | B fails on more than 1% of branch-runs in a week; two nightly runs in a week over the window; peak memory above 85% of the container limit | revert the tenant | — |
| R7 | any change of the chronos-forecasting version, the weights revision, the batch size or cross-learning | back to shadow until P7 passes again (4 weeks) | — |
Every revert is logged with its trigger and reported; going back to B needs P7 again and Mohamed's approval.

## 9. Where shadow forecasts are kept: proposed contract C-021 (needs .NET agreement; nothing built on the .NET side)
- A new **internal** result kind `forecast_shadow` (`POST /ai/results/forecast-shadow`): the `ForecastResult` shape plus
  `role: "shadow"`, the model, the engine key and the step's timings; stored per tenant; **never** returned by a
  user-facing endpoint, the dashboard, an export or the assistant's tools; read back only by the AI for scoring
  (`GET /ai/results/forecast-shadow?branch_id=&issued_from=&issued_to=`). A separate result kind rather than a field
  in `ForecastResult`, so no user-facing path can show it by accident.
- **Until .NET stores it, Stage 2 cannot be as issued.** Fallback: a retrospective replay (Chronos-3 rerun on the data
  as known at each nightly origin) labelled RETROSPECTIVE_SHADOW, weaker because late corrections leak in.
  Recommendation: agree C-021 with .NET **before 1 Mar 2027**, so the Ramadan days at launch are kept as issued.
- The implementation PR adds `docs/handoff/FORECAST_SHADOW.md` (HANDOFF_PREPARED) and logs C-021 as proposed.

## 10. Implementation, once the criteria are approved (this branch; every switch off by default)
1. `BE_FORECAST_CHRONOS3_SHADOW=0`: when on, the engine keeps B for every eligible branch at the forward origin, with
   its wall time, peak memory and failures, in `EngineOutput.data["chronos3_shadow"]`; it is published as
   `forecast_shadow` only once C-021 exists. Cost: Chronos-3 already runs for every branch at every origin as a Rule 7
   candidate (in the parallel path the forward origin is prefitted too), so shadow adds at most one batched Chronos-3
   call per run.
2. `BE_FORECAST_CHRONOS3_SERVE=0`: the serving rule B, with A as the fallback per branch (not eligible, guarded out, or
   failed). Never switched on by this work.
3. `eval/chronos3_validation.py`: Stage 1 (frozen rolling origin on a tenant's history: per-branch rows, bootstrap,
   P1–P6) and Stage 2 (scores stored shadow forecasts: P3, P5–P9); a report with every criterion PASS or FAIL, the
   numbers behind it and the evidence label.
4. Tests: the published `ForecastResult` is byte-identical with shadow on and off; both switches default off; a batch
   never mixes tenants; the per-branch fallback; the criteria and rollback evaluators on synthetic data with known
   answers; the runtime and memory fields are present.
5. Docs in the same PR: `FORECAST_ENGINE.md`, `CHANGELOG.md`, `CONTRACTS_CHANGELOG.md` (C-021 proposed), the handoff.
6. Review: `/code-review` and a security review in this session; Mohamed or a teammate reviews before any merge.

## 11. Readiness states
NOT_READY (today) → SHADOW (Stage 1 passed, collecting Stage 2) → VALIDATED (Stage 2 passed) → SERVING (Mohamed's
written approval, per tenant). No claim of production readiness before VALIDATED on the client's own data.

## 12. Decisions for Mohamed
1. **Criteria:** approve the two-stage criteria above (recommended), or the strict rule for Stage 2.
2. **C-021:** approve proposing shadow storage to .NET, needed before 1 Mar 2027 to keep the launch Ramadan days.
3. **Nightly window:** the time limit P9 and R6 refer to (with .NET).
4. **History:** confirm the 25-month history request, so Stage 1 includes Ramadan 1446 and 1447.

## 13. Out of scope
Serving Chronos-3 to any client; any .NET change; production deployment; any change to Rule 7 for the current model.
