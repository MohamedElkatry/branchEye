# Should `BE_FORECAST_CALENDAR` be on by default? (24 Dec 2026, engine 0.15.1)

**Recommendation: keep it off by default.** It still fails the accuracy bar on the public development data, and no
public dataset has a Ramadan or Eid to judge those days by. Turn it on **per tenant** once that tenant's own backtest,
over a history that holds at least one Ramadan and both Eids, shows it helps. Nothing was flipped: the default stays
`0` until Mohamed decides.

## What the flag changes
With `BE_FORECAST_CALENDAR=1`, the per-branch models take the calendar:
- AutoARIMA as regressors;
- ETS and Theta as day-class factors;
- intervals get a width per Ramadan or Eid segment.

Whatever the flag says:
- the pooled model takes the calendar inputs; *(correction, 26 Dec 2026, engine 0.16.0, `fix/pre-launch-3`: no
  longer. The flag now gates the pooled model too, at the owner's request; the evidence below is from 0.15.1, with
  the pooled model taking them in both columns. Before/after of that change: `PRE_LAUNCH_3_REPORT.md` §B.)*
- the hourly split uses the branch's own Ramadan and Eid hours;
- every point is flagged (C-027).

Policy: `docs/CALENDAR.md`.

## Evidence: dev windows only, public benchmarks, not client accuracy
- **Data:** development windows only (rule 7: never tune on a holdout; no test window or holdout was opened).
- **Setup:** engine 0.15.1 at commit `96f9f7d`, foundation models from the existing cache (nothing downloaded),
  `eval.forecast_benchmark run --part dev`, identical except for the flag.
- **Metric:** relative MASE (forecast error ÷ seasonal naive error; lower is better). Change = on ÷ off − 1, with a
  paired 95% bootstrap (the same stores resampled for both runs, the benchmark's seed).

| Dataset (country) | Days | Off | On | Change | 95% CI |
|---|---|---|---|---|---|
| Sandwich (US), 10 stores, net sales | all (3,336) | 0.8224 | 0.8198 | **−0.31%** | −0.65% to +0.00% |
| | normal | 0.8269 | 0.8227 | −0.52% | −1.37% to +0.00% |
| | holiday weeks | 0.8059 | 0.8094 | **+0.44%** | −1.06% to +2.59% |
| Recruit (JP), 199 stores, orders | all (51,038) | 0.8189 | 0.8218 | **+0.35%** | −0.02% to +0.75% |
| | normal | 0.8080 | 0.8097 | +0.21% | −0.14% to +0.57% |
| | holiday weeks | 0.8414 | 0.8465 | **+0.62%** | −0.17% to +1.42% |

WAPE moves the same way: Sandwich 13.35 → 13.30 overall but 17.09 → 17.30 on holiday weeks; Recruit 36.85 → 36.95.

**Reading:**
- The change is small and has opposite signs on the two datasets.
- On holiday weeks, the days the flag is for, it is worse on both, though neither interval excludes zero.
- That fails §11.2, which requires a change to beat the current setting on both datasets. It is the same verdict
  as engine 0.8.0, where Sandwich improved and Recruit got worse.
- With the calendar off, 0.15.1's Sandwich rows are byte-identical to 0.15.0's (parity).

## What the evidence cannot say
Ramadan and Eid are not in either dataset (US, JP), so these runs measure only public holidays and paydays. How
much the flag helps on Eid or the last ten nights for a Saudi café chain is **unknown**. Two things stand in the
way:
- no real tenant data yet;
- the synthetic demo tenant carries no Hijri effect.

What the forecast does on those days today, with the flag off:
- the pooled model takes the Ramadan, last-ten-nights and Eid inputs, wherever it is served; *(correction, 26 Dec
  2026, engine 0.16.0: no longer, as above)*
- the per-branch models do not;
- every point says which days are Eid or the last ten nights, and whether the date is still expected.

## How to decide on a real tenant (proposal)
1. Once a Saudi tenant has 13 months or more of history, enough for one Ramadan and both Eids, run its rolling
   backtest with the flag off and on. Use `eval.forecast_benchmark` on its exported dev history, or a tenant
   backtest job; this is the same comparison as above.
2. Turn it on for that tenant if relative MASE on `ramadan` and `eid` days improves with a paired 95% interval
   below zero, and the normal days are not worse by more than 1%.
3. A per-tenant switch does not exist yet: the flag is per container. Building one is a small change (a tenant
   setting sent by .NET with the run, next to the branch list), for when step 1 is possible.

## Reproduce
```
BE_FORECAST_CALENDAR=0 python -m eval.forecast_benchmark run --dataset sandwich --part dev   # and =1; recruit too
```
Results are written to `data/external/results/` (git-ignored). Runs used: `sandwich_dev_net_sales_0.15.1-a99a0923-b31a2813`
(off), `-a21691ad-b31a2813` (on), `recruit_dev_orders_0.15.1-a99a0923-b31a2813` (off), `-a21691ad-b31a2813` (on).
