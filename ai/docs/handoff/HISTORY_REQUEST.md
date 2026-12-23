# Data request: 25 months of history per branch (preferred, not required)

**Status: DRAFT for the client/.NET request** (23 Dec 2026, Mohamed's decision 4). Ask each client, at onboarding,
for **25 consecutive months of historical POS data per branch**, preferably both the original transaction records
and the daily canonical sales and order totals.

## Why
The frozen Chronos-3 evaluation (`docs/plans/CHRONOS3_SHADOW_PLAN.md`, Stage 1) is a rolling-origin backtest on the
client's own history. Twenty-five months from February 2025 hold **Ramadan 1446 (1–29 Mar 2025) and 1447 (18 Feb–
19 Mar 2026)** and both Eids, so Chronos-3 and the current models can be compared on real Ramadan days before launch
(1–2 Mar 2027, inside Ramadan 1448). The live shadow from launch adds only the last days of Ramadan 1448.

**Chronos-3 stays pretrained.** The history is not for training a foundation model: it is the evaluation data, and
the context the current models already learn from.

## What, and in which form
1. Per branch, 25 consecutive months, through the most recent complete business day.
2. Preferably the original transaction records (the raw records handoff), and in any case the daily canonical sales
   and order totals, through the same contracts as live data: `sales-lines` and the catalogue, the source listed in
   `Capabilities.sources` with its `data_until` (a file import is `kind: "file"`, `docs/handoff/CSV_EXCEL_FALLBACK.md`).
3. Gaps and closures declared where known (weekly schedule, dated closures), never filled in.

## Not a requirement
A tenant with less history is still supported. Its forecasts carry the history-quality limits the engine already
reports (short history, cold start, no Ramadan of its own: `quality_status`, warnings, `day_status`), and its
Chronos-3 evaluation stays INCONCLUSIVE until the live shadow reaches the frozen minimum (plan §7, G7).

## Privacy and isolation
Tenant data stays in the tenant's scope as every snapshot does; nothing from it is committed to the repository or
used for another tenant.
