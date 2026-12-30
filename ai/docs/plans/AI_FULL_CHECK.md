# Full user-style check of every AI part (branch `test/ai-full-check`)

Status: in progress, 29 Dec 2026. Local branch only, cut from `feat/engines-five` (b4a23c8). No push, no merge, no PR.
Asked by Mohamed: test everything in the AI as a real user would, compare with a truth worked out separately, fix what
is wrong. Four steps for every change: plan (this file), implement (failing test first), review (code review, security
review, full suite), finalize (before and after).

## Rules of this check
- **Truth is never copied from an engine.** Expected values come from the raw rows with plain arithmetic, or from a
  hand-countable tenant (`tests/mini_tenant.py`) whose every number was chosen.
- Unknown is never zero: missing data must read as unavailable, not as 0 and not as "nothing found".
- A fault is reproduced by a failing test before it is fixed, and the fix is general, never for one scenario.
- Not touched: `feat/assistant-model-bench` (another session), `frontend/`, `backend/`, `eval/golden/v1` and `v2`, the
  spent holdouts, the flags (`BE_FORECAST_CALENDAR`, `BE_EXPECTED_IMPACT`, `BE_ASSISTANT_MULTI_AGENT` stay off).
- Contract shapes and official metric definitions do not change here. Anything that needs that is listed for Mohamed.

## What is tested, and with what
| Part | Truth from | Edge cases |
|---|---|---|
| data gate, marts, metrics | raw rows | every table empty / one row / doubled, every column empty / half empty / zero / negative |
| patterns, peak hours, menu engineering | raw rows, hand-made tenant | new branch, POS gap, refunds, two POS systems, two countries, Ramadan in several years |
| inventory, recipe_bom, labour | hand-made tenant | no count, no lead time, lead time 0, gap after the count, tiny use, late source |
| alerts, anomaly, product performance, root cause, action plans | planted events | short history, Eid and Ramadan, missing days, small branch |
| supplier prices, reconciliation, elasticity | hand-made rows | stale / zero / missing price, unlisted supplier, ERP not posted yet |
| recommendations, weekly summary, strategic assessment, insights | the documents they read | signs of money, more branches than shown, missing source |
| forecast models | seasonal naive by hand, held-back days | young branch, closed days, gap, outlier, two countries, no look-ahead, intervals |
| assistant (Hybrid, Qwen3.5-4B) | the mock .NET's own rows | Saudi, formal Arabic, English, Egyptian; refusals; other tenant and other branch |
| tenant isolation | two tenants with the same branch ids | results, signals, snapshots, assistant |

## Faults reproduced so far (each gets a failing test, then a fix)
Seen by running the engines on the hand-made tenant or on damaged tables; "wrong" is what the engine said.

| Id | Part | Truth | Wrong |
|---|---|---|---|
| G1 | data gate | an empty `waste`, `purchases` or `suppliers` table (or no such module at all), only urgent purchases, or recipes of products not sold are normal | the check itself crashes and the whole run is refused |
| G2 | data gate | a number sent as text is a broken value | `sales-lines` crashes the gate; `expenses.amount` passes it and is joined, not added |
| G3 | data gate, marts | a column the contract marks optional may be left out | the gate or 9 to 12 engines crash (`discount`, `order_type`, `channel`, `unit_cost`) |
| G4 | data gate | one sale dated next month is a wrong device clock | every window moves there: no sales, stock-cost or product alert can be judged in any branch, and a false product decline appears |
| G5 | data gate | `2024-03-01T00:00:00Z` is 1 March | passes the gate, then every engine crashes |
| G6 | data gate | a missing or misnamed required date column is named | the run ends in a bare `KeyError` |
| G7 | data gate | a column the contract does not know is noticed ("so a .NET change is noticed early") | dropped in silence: a misnamed `lead_time_days` just reads as unknown |
| M1 | metrics | labour % and margin of a month with zero net sales are unknown | infinity is published; the document is not valid JSON |
| M2 | metrics | with no labour account declared, which expenses are labour is unknown | labour cost 0 and 0% are published |
| P1 | patterns, network | a product sold under two POS ids is one product (menu engineering already joins them) | the best seller is split and ranks third |
| P2 | patterns, peak hours, network | a day one branch's POS did not send is unknown for it | counted as zero: Monday reads 22% below average |
| P3 | patterns, network | an occasion compares each branch with its own normal days and its own country's calendar | a branch that opened before Eid reads as +55% "Eid effect" |
| P5 | patterns, network | a weekday most branches close on is a weak day | it is missing from the week |
| P6 | peak hours, network | "against the four weeks before" needs the same branches in both | a branch that was cut off reads as growth |
| P4 | patterns | channel shares are between 0 and 100 | a refund of an unknown order gives 103.7% and -3.7% |
| H1 | peak hours | one stray order at 3 am does not change the average hour | average orders per hour falls by a third |
| H2 | peak hours, labour | 3 people's worth of orders needs 3 people | float noise asks for 4 |
| L1 | labour | days not complete yet are not read | a late branch's half days bend its hourly shape |
| I1 | inventory | a new branch, or one with missing days, uses what it uses per day it traded | demand a quarter of the truth, cover four times too long |
| I2 | inventory, recipe_bom | after a POS gap the stock is not known exactly | shown as a sure number, too high |
| I5 | inventory | a branch with no day of its own in the window has an unknown use | `no_demand`: "no use in four weeks" |
| I6 | inventory | an item no recipe uses has an unknown use | `no_demand`: "no use in four weeks" |
| I3 | inventory | 0.0004 kg a day is a demand | rounded to zero: `no_demand` while running out |
| I4 | inventory | nothing on the shelf is a stockout, whatever the lead time | `reorder_now` with a same-day supplier |
| B1 | recipe_bom | use and sales come from the same days | a late branch's use per sale is a third too high |
| S1 | supplier prices | a saving is 0 only when every purchase could be compared | 0 when everything was bought at a stale or unknown price |
| S2 | supplier prices | a price of 0 is a missing price | the "cheapest" supplier, with a made-up saving |
| R2 | recommendations | the biggest loss is the first money card | a loss is negative, so it ranks last and can be dropped by the limit of 50 |
| R1 | recommendations | stock and staffing cards are not lost behind menu cards | which cards the limit of 50 drops is random |
| W1 | weekly summary, strategic assessment | the biggest loss is the top alert | a loss is negative, so it ranks last |
| W2 | weekly summary | 8 branches with a critical alert read as 8 | read as 5 |
| A1 | alerts | a branch too young to be scored says so | "checked, nothing found" from day 28; nothing can be scored before about day 57 |
| A2 | alerts | a product decline needs two full windows | the same false "nothing found", and an open alert could be closed by it |
| N1 | product performance | 24 units against 34 a month can be chance | 0.17 to 0.30 false declines per branch where nothing changed |
| A3 | alerts | drift needs enough scored days of the branch | the same (only with live accuracy on) |
| A4 | anomaly | a branch's sales are watched after Eid too | no usual level for two months: Ramadan and Eid fill the eight weeks it looks back |
| F1 | forecast | a weekday a branch never opens is a suspected closure (C-015) | `expected_open` whenever the source confirms its days, so never flagged for a client that sends everything |
| C1 | root cause | waste per day compares days that traded | two missing days hide a 50% rise ("no change") |
| T1 | every engine that reads published results | another client's documents are refused | the alerts engine refuses them; the anomaly and forecast accuracy readers use them: with the same branch id, that client's forecast becomes "expected sales" here and raises a false unusual day |

Dropped after testing: an ERP row with no amount (the gate already refuses it, by name).

## Decided designs (the choices that were not obvious)
- **I2, a POS gap after the count.** The stock is between "nothing was used on those days" and "the usual use". When both
  ends give the same advice it is published with the number of missing days; when they differ the answer is a new count,
  not a guess.
- **A1 to A3, "checked, nothing found".** The engine that scores says which branches (and days) it could score; alerts
  reads that. A found alert is never held back. Without that information (an older result) the present rule stays.
- **P2, network numbers.** Each branch counts by its own days, weighted to the whole window; a branch with too few days is
  left out of the network and named in the run's warnings.
- **N1.** A decline must also be three times what chance does to that many units (Poisson), on top of the limits. Two
  times left 0.1 false declines per branch with 8 products and would leave about 1 with 40; three leaves 0.01.
- **A4.** The usual level is the latest 8 comparable weekdays, at most 16 weeks back; the first two weeks of Ramadan stay
  "not checked" (last year's Ramadan is not a level, sales move in a year).

## Not changed, waiting for Mohamed
- **Confirmed zeros in the forecast.** A day with no sales on or before `data_until`, with declared opening hours, counts
  as real zero sales (documented, tested). If .NET moves `data_until` past a day that never arrived, the forecast pays:
  on six synthetic branches 3 such days in 18 weeks move it 4.1% too low (error 14.5% against 9.1%), 12 days 8.2% too low
  (25.1% against 9.9%). Every other engine reads the same day as missing.
- **Unknown columns** are now named in a warning. The .NET guide says they are rejected; refusing the run is a contract
  decision.

## Order of work
1. Baseline of the whole suite on this branch before any change.
2. Fixes in small commits, one part at a time, each with its regression test; then the parts not reproduced yet.
3. Forecast models, then the assistant, then tenant isolation.
4. Code review, security review, whole suite, ruff, mypy; changelog; the report for Mohamed in Egyptian Arabic.
