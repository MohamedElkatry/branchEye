# Proposal: a new, separately governed final holdout (decision 3, waiting for Mohamed)

Status: **APPROVED by Mohamed on 22 Dec 2026** ("وافق على الداتا", relayed from his chat), for the primary dataset
below. This protocol and the guard (`eval/holdout.py`, `eval/benchmarks/holdout_freeze.json`) were committed **before
the files were downloaded**; nobody has looked at a row. The secondary dataset is not approved and not downloaded. The public test windows used so far
are spent: Sandwich 2013-01-01..2013-03-24 and Recruit 2017-01-01..2017-04-08 were opened on 19 Dec 2026 (engine
0.13.0); any reuse is labelled `CONTAMINATED_REUSE` and is never a final confirmation.

## Why not a later window of the data we already have
- Sandwich covers one year (Mendeley, CC BY 4.0); its test window runs to its last weeks: no later window exists.
- Recruit's visits end on 2017-04-22: two weeks after its test window, too short for a 14-day horizon, and its
  licence keeps the numbers out of the repo.
- Rossmann: competition-only licence (research only); its unseen stores were proposed by the 22 Dec review only if
  the licence is cleared.

## Proposal
**Primary: the Indonesian food-and-beverage dataset proposed by the 22 Dec review** (`FORECAST_ANY_POS_PLAN.md`,
decision 6: CC BY 4.0, January to September 2025, with Ramadan 1446 (1–29 Mar 2025 by Umm al-Qura; Indonesia's
own announced dates can differ by a day), Eid al-Fitr (30 Mar 2025 by Umm al-Qura) and Eid al-Adha inside).
- Untouched: never downloaded (not in `data/external`, not in `SOURCES.md`); no session has seen a row.
- Relevant: food and beverage, with the two events the launch falls into (Ramadan and Eid, 2027).
- Clean for the foundation models: the review reports Chronos-3's training data ends on 15 Jan 2025; to be checked
  against Chronos-3's published training-data note before opening, and the result labelled accordingly.
- Window (fixed before download): weekly origins from the first date with 56 usable days of history to the last date
  with a full 14-day horizon; every row scored; segments Ramadan, Eid, normal from the Calendar Context Service.

**Secondary: the Paraná supermarket dataset** (same proposal: CC BY 4.0, 2019–2024, 2 stores, with promotions):
the last 26 weeks of 2024 as a holdout for retail and for the promotions experiment. Only two stores: a check, not
a basis for a decision.

## Governance (all before the download)
1. Mohamed approves the dataset, the licence and the window.
2. The engine to evaluate is frozen: one engine key (version, config hash, source hash) committed in a freeze file
   with the procedure (`eval/forecast_benchmark.py`-style run, the experiment protocol's metrics and cluster
   bootstrap); at most one run, enforced in code like the current test-window guard.
3. Mohamed downloads the files (licence terms, browser); sha256 recorded in `data/external/SOURCES.md`.
4. One run; results recorded as PUBLIC_BENCHMARK (out-of-time for Chronos-3 if confirmed); no change to code,
   configuration or thresholds because of them. Any later iteration needs yet another holdout.
5. The real final evidence remains the first client's own sales after launch (OUT_OF_TIME_CUSTOMER_VALIDATION).

## Verified before download (Mendeley public API, 22 Dec 2026; metadata only)
- "Anonymous Transactional Dataset", Mendeley Data `kcgf45y24m` version 2, doi:10.17632/kcgf45y24m.2, published
  21 Jan 2026 (version 1: 9 Dec 2025). Authors: Mychael Maoeretz Engel, Ford Lumban Gaol, Aditya Kurniawan, Widodo
  Budiharto (Bina Nusantara University, Universitas Ciputra Surabaya). **Licence: CC BY 4.0** (attribution in the
  freeze file and `data/external/SOURCES.md`).
- Documented content: POS transactions of one Indonesian food-and-beverage MSME with several outlets, **January to
  September 2025**; 11 transaction columns after cleaning (empty columns dropped, including refunds and discounts;
  Gross Sales equal to Net Sales, Total Collected equal to Total Amount); product metadata with 6 columns.
- Files: `Transactions.csv` 5,412,042 bytes, sha256 `36f24129…23ef90`; `Products.csv` 14,976 bytes, sha256
  `09e3d915…08d047` (full values in the freeze file).

## Frozen evaluation procedure (fixed now; run once at the final gate)
1. **Target:** per outlet and calendar date (the timestamps' local date: the data documents no business-day cutoff),
   the sum of Net Sales (IDR). One tenant, every outlet a branch. If the documented columns have other names, the
   mapping is fixed from the CSV header line only (column names reveal no outcome), before any value is read.
2. **Engine:** the final engine of `fix/pre-launch-hardening` at its production defaults (foundation and bias on,
   weekday intervals on, `BE_FORECAST_WORKERS=auto`, calendar and cleaning off), country `ID`. The Calendar Context
   Service has no Indonesian authority, so the engine gets no Hijri inputs: exactly what an Indonesian tenant gets
   today. Its key goes into `holdout_freeze.json` at the final gate, before the run; the guard refuses any other key.
3. **Reference:** seasonal naive on the same rows; the engine's served model and Chronos-3 alone are reported too.
4. **Origins:** every 7 days, from each outlet's first date with 56 usable days of history to the last date whose
   14-day window ends by the data's last date; horizons 1–14; every row with an actual is scored.
5. **Metrics:** those of the experiment protocol (relative MASE, WAPE micro and macro, bias, weekly WAPE, 80% interval
   coverage and width with the Phase 8 diagnostics), overall and per segment: Ramadan 1446 (1–29 Mar 2025 by Umm
   al-Qura), Eid al-Fitr (30 Mar–2 Apr 2025, covering Indonesia's 31 Mar), Eid al-Adha (6–8 Jun 2025), normal days.
   Segment dates are Umm al-Qura estimates, labelled as such.
6. **Uncertainty:** cluster bootstrap over outlets (10 or more) or over time blocks (fewer).
7. **Evidence category:** PUBLIC_BENCHMARK, out of time for the engine (built without this data); for Chronos-3,
   whose training list ends on 15 Jan 2025 per the review, the first two weeks of January overlap that date: checked
   against the model's training-data note before the run and stated in the report.
8. **After the run:** the result is recorded and nothing changes because of it.

## Final-run code (written without the files; committed at 23:50, after they arrived)
Timeline, 22 Dec 2026: protocol, guard and published checksums committed at 23:26:52 (1668224); Mohamed saved the
files at 23:36:43 and 23:37:51; this code was finished at 23:49:59 and committed at 23:50:16. No process read the
files in between: the loader was written from the dataset's documentation and refuses any format doubt.
`eval/holdout_run.py` (`python -m eval.holdout_run`): the guard first; column names from the header line only; one
date convention inside the documented period or it stops; daily net sales per outlet; the stock harness at the
production defaults (country ID); Chronos-3's own forecasts beside; the metrics and segments above; results written
once to the guard's results folder. Tested on synthetic files only (`tests/test_holdout_run.py`).

## Run log
- 23 Dec 2026, first attempt (key `0.15.0-aad028fd-89e1c05e`): the guard passed (key, never run, checksums); the
  loader stopped at the column mapping, as designed, before reading any value. Header line (names only):
  `Outlet, Date, Time, NetSales, Tax, TotalAmount, ReceiptNumber, Items, TotalItem, PaymentMethod, UseLoyaltyCard`
  (the 11 documented columns). The name list lacked `NetSales` (no space); it is added (protocol step 1 allows the
  mapping from the header). No result was written, so the single run is still unused. Target as frozen: NetSales
  (net of Tax; TotalAmount = NetSales + Tax is not used).
- **23 Dec 2026 12:45, the single run** (key `0.15.0-aad028fd-89e1c05e`, production defaults, country ID): 3 outlets
  (SHOP001–003, data 2 Jan–30 Sep 2025), 23 weekly origins 9 Apr–10 Sep 2025 (forecast days 10 Apr–24 Sep),
  966 scored rows. Results folder `indonesia_fnb_holdout_0.15.0-aad028fd-89e1c05e` (git-ignored). PUBLIC_BENCHMARK,
  out of time for the engine.

  | | Rel. MASE | WAPE micro / macro | Bias | Weekly WAPE |
  |---|---|---|---|---|
  | Engine as served (Rule 7) | 0.907 | 16.39% / 17.49% | −0.91% | 12.33% |
  | Seasonal naive | 1.000 | 18.13% / 19.33% | −0.71% | 10.76% |
  | Chronos-3 alone | 0.817 | 14.74% / 15.81% | −1.81% | 10.70% |

  Engine vs seasonal naive −9.3% relative MASE (95% CI −14.6 to −4.7); Chronos-3 vs the engine **−9.9%** (95% CI
  −14.9 to −5.0); cluster bootstrap over the 12 non-overlapping origin blocks (fewer than 10 outlets), 2,000
  resamples, computed from the saved rows after the run (the run code reported only the interval coverage CI).
  80% intervals: coverage 0.819 (CI 0.755–0.874), calibrated. Eid al-Adha (18 rows): every method under-forecast
  (bias −16% to −20%).
- **Deviations, stated as they are:** (1) **origins started at 98 days of history** (the harness's
  `MIN_HISTORY_DAYS`, the engine's backtest minimum), not the 56 this protocol states: the reused harness filters
  earlier origins and I did not check it. So **Ramadan 1446 and Eid al-Fitr were never forecast or scored**; only
  Eid al-Adha was. (2) Chronos-3's training-data note was not re-checked before the run; the review reports it ends
  on 15 Jan 2025, before every forecast day here. (3) The comparison intervals were computed after the run, from
  the saved rows, by the protocol's method. Nothing was rerun or changed because of the result.
- **Consequence:** the files have now been read, and March was used as history for the April origins. Any later use
  of this dataset, its Ramadan included, is `CONTAMINATED_REUSE`. Ramadan evidence still needs another separately
  governed holdout or the first client's own data.
- **Intervals recomputed (23 Dec 2026, PR #2 review; the same saved rows, no new run):** the time blocks were cut by
  origin 14 days apart, which with weekly origins overlap by 7 target days. Cut by target day (12 windows pooled over
  the outlets, 2,000 resamples): engine vs seasonal naive −9.3% (95% CI −14.6 to −4.1), Chronos-3 vs the engine
  −9.9% (−14.0 to −6.0), interval coverage 0.819 (0.756 to 0.874). The point estimates and every conclusion are
  unchanged.
- **After the run (23 Dec 2026, at Mohamed's request, not because of the result):** the observed Saudi 1447 month
  starts were entered in the calendar table. They equal Umm al-Qura, so no forecast input changed, but the calendar
  version is part of the config hash: the final engine's key is `0.15.0-a99a0923-89e1c05e` (frozen and run:
  `0.15.0-aad028fd-89e1c05e`). The holdout's numbers describe the final engine's forecasts exactly; the guard still
  refuses any further run (one run used).

