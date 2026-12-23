# Interval diagnostics (Phase 8, pre-launch hardening)

Status: 22 Dec 2026, branch `fix/pre-launch-hardening`. Diagnostics only: the interval algorithm (`intervals.py`) is
**not** changed. Tool: `engines/forecast/interval_diagnostics.py`, run with
`python -m eval.interval_diagnostics <development results folder>` (it refuses test-window runs).

## What it measures
Per row: inside the 80% interval, above the upper bound, or below the lower bound; rows without an actual, without an
interval, or on a declared closure are counted apart and never enter coverage. Per group (overall, horizon, weekday,
branch, cohort, calendar segment, origin month): coverage with a 95% cluster-bootstrap interval (whole branches
resampled; with fewer than 10 branches, blocks of a branch's rows by 14 target days), the two kinds of miss, width
relative to the point, the point error of the rows **inside** their interval, the signed bias, and sample sizes
(rows, branches, blocks of 14 target days). A verdict per group: `calibrated` (inside the agreed band 70%–90%),
`under_forecast` / `over_forecast` (misses at least twice as often on one side: the point is biased), `too_narrow`
(misses on both sides), `too_wide`, `too_few_rows` (< 20).

## Result: Sandwich, engine 0.14.0 defaults, development window (PUBLIC_BENCHMARK)
Run `sandwich_dev_net_sales_0.14.0-5ee897b8-d300e6ce`: 10 stores, 24 weekly origins from 9 Jul to 17 Dec 2012 (dev
window ends 31 Dec 2012; the test window was not touched). 3,360 forecast rows: 2,314 scored, **1,022 without an
interval** (the acceptance rule rejected that branch's intervals at that origin: coverage is measured only where
intervals were published), 24 without an actual. Cohorts from facts at each origin (size: MASE scale against the
median of the stores at that origin; every store was mature).

| Group | Rows | Coverage (95% CI) | Above upper | Below lower | Bias | Verdict |
|---|---|---|---|---|---|---|
| all | 2,314 | 0.777 (0.743–0.804) | 12.7% | 9.6% | +0.7% | calibrated |
| normal weeks | 1,828 | 0.794 (0.761–0.824) | 13.9% | 6.7% | −0.9% | calibrated |
| holiday weeks | 486 | 0.710 (0.660–0.762) | 8.2% | **20.8%** | **+8.0%** | calibrated, at the edge |
| Jul–Oct origins | 1,372 | 0.84–0.89 per month | 4–10% | 2–10% | −1.5% to +5.8% | calibrated (near too wide) |
| Nov 2012 origins | 532 | 0.664 (0.593–0.733) | **22.9%** | 10.7% | −3.5% | under_forecast |
| Dec 2012 origins | 410 | 0.676 (0.620–0.734) | 20.2% | 12.2% | −1.7% | too_narrow |
| store sandwich-2 | 207 | 0.647 (0.544–0.765) | 21.7% | 13.5% | −0.9% | too_narrow |

Horizons 1–14 and weekdays are all inside the band (lowest: horizon 13 at 0.713, Friday at 0.725).

## Reading
- **The 0.777 average hides two opposite errors.** Calibration learnt before autumn over-covers in July–October and
  under-covers in November–December: demand changes (the holiday season) faster than the calibration folds follow.
  This is changing demand, not a broken calibration method.
- **Holiday weeks are a systematic over-forecast** (+8% bias, misses mostly below the lower bound): the per-branch
  models do not see holidays (`BE_FORECAST_CALENDAR=0`) and the interval's event keys only widen, they do not move
  the point. This is a point-forecast bias, not an interval-width problem.
- **Missing or invalid data is not the cause** here: 24 rows without an actual, none on closures.
- **One store in ten is too narrow** (sandwich-2, wide CI from only 10 blocks of 14 target days).
- **Recomputed on 23 Dec 2026** after the PR #2 review: blocks of origins 14 days apart overlapped by 7 target days
  with weekly origins, so blocks are now cut by target day. Only the single-store interval moved (sandwich-2 was
  0.518–0.771); every interval over the ten stores resamples whole stores and is unchanged.

## What this does not justify
No change to the interval algorithm on this evidence alone: one public dataset, one season, 12 non-overlapping origin
blocks, and the development window has been used many times (results are optimistic). Candidates for a separately
documented experiment, judged on several datasets and on the first client's live accuracy (C-005): recency-weighted
calibration scores (the season shift), and a holiday-week point correction learnt across a tenant's branches (Task 17
groundwork). Recruit diagnostics are run locally only (licence: research use; numbers not committed).
