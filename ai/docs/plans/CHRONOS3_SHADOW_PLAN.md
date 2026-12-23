# Plan: Chronos-3 for all branches, in shadow first

**Status: CRITERIA FROZEN (Mohamed, 23 Dec 2026); shadow runtime built, switched off** on branch
`feat/chronos3-shadow`, separate from `fix/pre-launch-hardening`. Chronos-3 stays off for every customer-facing
forecast; production forecasting and Rule 7 are unchanged. Promotion needs a separate, explicit production approval
from Mohamed after the criteria below pass on the client's own data. Nothing is merged or deployed.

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
| Sandwich development window (10 US stores, Jul–Dec 2012) | relative MASE −6.56% (95% CI −8.01 to −5.23); WAPE −7.0% (−8.5 to −5.4); better on 10/10 stores | PUBLIC_BENCHMARK |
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

## 7. Promotion criteria: FROZEN (Mohamed, 23 Dec 2026), before any final evaluation
Frozen here, before Stage 1 or Stage 2 is run on any client, and never tuned against a final holdout. Each gate
compares B with the incumbent (A: the current production selection strategy) on the same rows (paired).

| ID | Gate (Mohamed's words in bold) | How it is judged |
|---|---|---|
| G1 | **At least 5% relative improvement in macro MASE** over the current production selection strategy | macro MASE = the mean over eligible branches of each branch's MASE (scaled by its seasonal-naive error); PASS if the change is ≤ −5% and its 95% CI lies below 0; FAIL if the whole CI lies above −5%; else INCONCLUSIVE |
| G2 | **Macro and micro WAPE must not regress by more than 1% relative** | each: PASS if the change is ≤ +1%; FAIL if the whole CI lies above +1%; else INCONCLUSIVE |
| G3 | **No adequately sampled branch cohort may regress by more than 5%** (macro MASE) | cohorts: size (scale at or above the origin's median: large, else small) × history (young: short history at the origin, else mature), as in the experiments. **Adequately sampled (fixed now, note b): at least 3 branches and at least 84 distinct scored branch-days** (3 × 4 weeks); smaller cohorts are reported, not gated. Each sampled cohort: PASS if ≤ +5%; FAIL if the whole CI lies above +5%; else INCONCLUSIVE |
| G4 | **Nominal 80% interval coverage between 75% and 85%, no more than 3 points worse than the incumbent** | B's interval as a user would see it (the engine's interval method on B's errors); PASS if B's coverage ∈ [0.75, 0.85] and A's coverage − B's ≤ 0.03; FAIL otherwise |
| G5 | **Absolute bias within 2%** | PASS if \|bias(B)\| ≤ 2%. **Note a:** if the incumbent itself is outside ±2% on the same rows (it was −5.7% on the Sandwich test window in 0.13.0 and v0.7.1, a level shift), the gate becomes **no worse than the incumbent**, \|bias(B)\| ≤ \|bias(A)\|, with ≤ 2% kept as the target; the report says which form applied |
| G6 | **Paired, cluster/block-aware uncertainty** | every interval above: paired (A and B on the same rows), 95%, a cluster bootstrap over branches with at least 10 eligible branches, otherwise a moving-block bootstrap over weekly origin blocks; seeded, 4,000 resamples |
| G7 | **Insufficient evidence is INCONCLUSIVE, and Chronos-3 stays in shadow** | minimum for any verdict other than INCONCLUSIVE: Stage 1 with at least 12 weekly origins on at least 3 eligible branches, and Stage 2 with at least 4 full weeks of scored days on at least 3 eligible branches |

**Verdict:** PROMOTION-ELIGIBLE only when every gate passes in both stages (then Mohamed's separate, explicit
production approval is still needed); FAIL when any gate fails (stays in shadow, the report says why); otherwise
INCONCLUSIVE (stays in shadow, keeps collecting).

**Note c, the default verdict until data accumulates:** on 19 Dec Mohamed said no client sales data exists before
launch. If the 25-month history (§12, decision 4) does not arrive, Stage 1 cannot run, the evaluation rests on the
live shadow after 1 March 2027, and **the verdict is INCONCLUSIVE until G7's minimum is met**, whatever the early
numbers look like.

**Preview on public development data (illustration only, not an evaluation; Sandwich development window, 10
stores, never the holdout; B = raw Chronos-3 points):**

| Gate | B vs A | Would be |
|---|---|---|
| G1 macro MASE | −6.56% (95% CI −8.01 to −5.29) | PASS |
| G2 micro / macro WAPE | −7.03% / −6.61% | PASS |
| G3 cohorts | large/mature (6 branches, 885 branch-days) −4.89%; small/mature (5, 862) −6.22% | PASS |
| G4 coverage | B has no interval in these rows | not measurable |
| G5 bias | A +1.02%, **B +2.15%** | **FAIL** raw (A is inside ±2%, so the absolute form applies) |

**Decided (Mohamed, 23 Dec 2026): B is judged as served**, its point multiplied by the production bias correction
(`engines/forecast/bias.py`: per branch, actual / forecast over its own last 8 fully realised origins, shrunk by
n/(n+4), capped to ±10%, 1.0 with fewer than 2 origins), replayed per origin from B's own errors known at that origin.
Raw, B failed G5 (+2.15%); **as served it passes every gate measurable here**: macro MASE −6.52%, micro WAPE
−6.80%, bias +0.95% (incumbent +1.02%). The shadow keeps Chronos-3's raw points and quantiles; the evaluation applies
the factor, so the gate is judged on what a client would see.

Every number above is from the production-default run `0.15.0-789a9cc6-7b1a86a3` (cross-learning on). The first
version of this preview used the cross-learning-off run by mistake (corrected 23 Dec 2026); the conclusions did not
change.

**Background (from the first draft):** per-branch rules over 4-week windows are noisy. On the same data the rule
"≥ 5% better on ≥ 70% of branches over 4 weeks" passed 1 window in 6 although Chronos-3 was better on every store
over the whole period; the frozen gates are tenant-level with intervals instead.

## 8. Rollback (after promotion; still a proposal, not part of the 23 Dec decisions)
A keeps running in shadow after promotion, so a rollback is a switch, effective at the next nightly run.
| ID | Trigger | Action | Calibration (Sandwich development window) |
|---|---|---|---|
| R1 | any full week where B's tenant WAPE is **≥ 15% worse** than A's | revert the tenant | worst week +7.0%; no week ≥ +10% in 24 |
| R2 | a rolling 4-week window where B is worse with the 95% CI entirely above 0 | revert the tenant | would have fired once in 6 windows (2–29 Oct 2012: +3.8%, CI +0.9 to +8.0), a real dip, not noise |
| R3 | a rolling 4-week window where B is **≥ 20% worse** than A on one branch | that branch returns to A automatically | worst store-window +15.5%; weekly branch triggers would be noise (7.2% of store-weeks are ≥ 15% worse) |
| R4 | rolling 4-week tenant bias beyond **±10%** and more than 3 points worse than A's | revert the tenant | B's window bias ranged −4.7% to +6.6% |
| R5 | rolling 4-week 80% coverage below **0.70** | revert the tenant | — |
| R6 | B fails on more than 1% of branch-runs in a week; two nightly runs in a week over the window; peak memory above 85% of the container limit | revert the tenant | — |
| R7 | any change of the chronos-forecasting version, the weights revision, the batch size or cross-learning | back to shadow until P7 passes again (4 weeks) | — |
Every revert is logged with its trigger and reported; going back to B needs P7 again and Mohamed's approval.

## 9. Where shadow forecasts are kept: .NET owns it (decided 23 Dec 2026), contract C-021 proposed
Mohamed's decision: .NET owns durable shadow storage, in a separate contract and table isolated from customer-facing
production forecasts, holding the model version, run id, tenant and branch ids, snapshot id, issue timestamp,
configuration hash, predictions, quantiles and selection-strategy metadata, linked later to finalized actuals for
the evaluation. Shadow results never replace or appear as production forecasts. Handoff:
`docs/handoff/FORECAST_SHADOW.md` (HANDOFF_PREPARED; nothing built on the .NET side). Until .NET stores them, the
shadow results live in the run only (`EngineOutput.data`), and Stage 2 cannot be as issued (a retrospective replay
would be labelled RETROSPECTIVE_SHADOW).

## 10. Implementation (this branch; every switch off by default)
1. **Shadow runtime (built, `engines/forecast_shadow/`, `BE_FORECAST_CHRONOS3_SHADOW=0`):** a separate engine that
   runs after the forecast engine. The orchestrator publishes each engine's result as soon as it completes, so the
   production forecast is already published before the shadow starts: the shadow never blocks or delays it. B is
   computed in its own spawned process: **budget 10 minutes per tenant** (no new batch starts after it), **hard
   timeout 15 minutes** (the process is stopped). A timeout or failure stops only the candidate: it is recorded per
   branch with its reason, the incumbent's result is untouched, and the engine itself still completes. **Coverage per
   night (note d):** which branches were scored, timed out, failed or were not eligible, and the scored share, in the
   run's warnings, the log and `EngineOutput.data["chronos3_shadow"]`: timeouts that hit only large tenants would
   bias the evaluation, so coverage is reported with every result.
2. **Benchmark, not an SLA (built, `eval/shadow_runtime.py`):** the shadow's wall time and coverage for synthetic
   tenants of different branch counts, results in `docs/review/SHADOW_RUNTIME.md`. The 10/15-minute limits become
   production SLAs only after a benchmark in the production image.
3. Still to build (after the open point in §7 is decided): `BE_FORECAST_CHRONOS3_SERVE=0` (the serving rule with
   the incumbent as the fallback, never switched on by this work), `eval/chronos3_validation.py` (Stage 1 and Stage 2
   with the frozen gates and verdicts), the C-021 publication once .NET agrees.
4. Review: `/code-review` and a security review in this session; Mohamed or a teammate reviews before any merge.

## 11. Readiness states
NOT_READY (today) → SHADOW (Stage 1 passed, collecting Stage 2) → VALIDATED (Stage 2 passed) → SERVING (Mohamed's
written approval, per tenant). No claim of production readiness before VALIDATED on the client's own data.

## 12. Decisions (23 Dec 2026) and what is still open
Decided by Mohamed: (1) the acceptance criteria (§7, frozen with notes a to c); (2) .NET owns shadow storage (§9,
handoff); (3) a provisional shadow budget of 10 minutes per tenant with a 15-minute hard timeout, never delaying the
production forecast, benchmarked before any SLA (§10); (4) a 25-month history request as a preferred evaluation
dataset, not an onboarding requirement; Chronos-3 stays pretrained (`docs/handoff/HISTORY_REQUEST.md`).
Decided after: B is judged as served (§7). Still open: the rollback triggers (§8).

## 13. Out of scope
Serving Chronos-3 to any client; any .NET change; production deployment; any change to Rule 7 for the current model.
