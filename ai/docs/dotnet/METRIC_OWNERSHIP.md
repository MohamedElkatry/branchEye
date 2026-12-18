# Branch Eye — who owns which number

**For:** the .NET backend team and the AI team
**Status:** decided (12 Dec 2026). The endpoint in §4 is a **proposal** until the backend team signs it off.
**Related:** `DOTNET_INTEGRATION.md` (§3.5, §4, §5), `DATA_CONTRACTS.md`

---

## 1. The rule in one line

**.NET is the only source of every approved financial metric. The AI reads those numbers and never recalculates them.**

The AI service exists to **explain, forecast and recommend**. It does not do the accounting.

| .NET backend owns | AI service owns |
|---|---|
| Transactions and operational data (POS, ERP, stock, purchases) | Analytics and intelligence |
| **Every approved financial metric** (§2): its formula, its value, its version | Internal working numbers for the engines (§3) |
| What dashboards and reports show as an official figure | Forecasts, anomalies, root causes, patterns, recommendations |
| | The assistant, which quotes .NET's numbers and explains them |

Why: if two systems compute "net sales" or "food cost %", sooner or later they disagree, and the client stops
trusting both. One owner means the dashboard, the finance report and the assistant always show the same figure.

---

## 2. Approved financial metrics (owned by .NET)

These are shown to clients as official figures. Only .NET computes them.

| Metric | Unit | Grain | Reference definition (for .NET to confirm or replace) |
|---|---|---|---|
| `net_sales` (revenue) | money | day, month | sum of line `net_amount` (`qty × unit_price − discount`), returns included as negatives |
| `orders` | count | day, month | distinct orders |
| `aov` | money | day, month | `net_sales / orders` |
| `cogs` | money | day, month | recipe cost (BOM × item price on that day), else `qty × product.unit_cost` |
| `waste_cost` | money | day, month | sum of waste cost |
| `food_cost_pct` (cost of sales %) | pct | day, month | `(cogs + waste_cost) / net_sales × 100` |
| `labour_cost` | money | month | expenses on the labour accounts |
| `labour_pct` | pct | month | `labour_cost / net_sales × 100` |
| `opex` | money | month | sum of expenses |
| `operating_profit` | money | month | `net_sales − cogs − waste_cost − opex` |
| `operating_margin_pct` | pct | month | `operating_profit / net_sales × 100` |

The reference definitions come from the AI prototype (`engines/metrics/formulas.py`), which we used to check the
demo data (it matches all 18 branch-months). **.NET decides the final formulas.** Whatever .NET decides becomes the
definition, and .NET bumps `metric_version` whenever one changes.

---

## 3. What the AI may still calculate

The Python metrics engine keeps running, but **only to feed the other engines**. Its outputs are working numbers:

- rolling averages and baselines (e.g. 28-day average sales per weekday)
- deltas against a baseline or a previous period
- mixes and shares (hourly mix, product mix, channel mix)
- features for models (lags, seasonality, price changes)

Rules for these numbers:

1. They are **never shown as an official figure** on a dashboard, in a report, or by the assistant.
2. When an engine needs an official figure (e.g. last month's food cost %), it reads it from .NET (§4).
3. If a working number and the official .NET number disagree by more than rounding, that is a **data quality warning**,
   not something the AI silently corrects.

## 4. Proposed endpoint: `GET /ai/data/metrics`

**Status: proposed.** Not in `DATA_CONTRACTS.md` yet (that file is generated from code and gets this endpoint once
it is signed off).

`GET /ai/data/metrics?grain=month&date_from=2026-11-01&date_to=2026-11-30&branch_id=&metrics=net_sales,food_cost_pct`

- Service token (batch runs) **or** user JWT (assistant tools). Same `X-Tenant-Id` rule as every other call.
- With a user JWT, only branches in the user's scope are returned.
- `grain`: `day` or `month`. `branch_id` optional. `metrics` optional (default: all).
- Same paged envelope as the other `/ai/data/*` endpoints.

```json
{
  "items": [
    {
      "branch_id": "8",
      "grain": "month",
      "period_start": "2026-11-01",
      "metric": "food_cost_pct",
      "value": 31.4,
      "unit": "pct",
      "currency": null,
      "metric_version": "1.0.0",
      "is_final": true,
      "computed_at": "2026-12-01T02:10:00Z"
    }
  ],
  "page": 1, "page_size": 10000, "total": 1, "next_page": null
}
```

| Field | Rule |
|---|---|
| `value` | Already rounded the way the dashboard shows it. `null` when it cannot be computed (e.g. no sales), never `0`. |
| `currency` | The tenant's `reporting_currency` for money metrics, `null` otherwise. |
| `metric_version` | Changes whenever a definition changes, so old and new figures are not compared by mistake. |
| `is_final` | `false` while the period is still open or a sync is late. The assistant says "so far" for these. |

## 5. What this means for the assistant

- Every number the assistant says comes from a tool result. KPI tools (`get_kpis`, `compare_periods`,
  `get_branch_ranking`) return .NET's official metrics.
- The LLM never adds, divides or rounds money. Comparisons it needs (e.g. "up 12% on last month") come back from
  the tool already computed.
- Forecasts and model outputs are labelled as forecasts, never mixed with official figures.

## 6. Models

Models (forecasting, learning, pattern detection) are used **only after a backtest shows they beat a simple
baseline** (e.g. same weekday last 4 weeks). A model that has not passed its backtest does not ship.

## 7. Open question

**What happens to `POST /ai/results/metrics`?** Today the AI metrics engine publishes there. Two options:

1. **Remove it.** Dashboards read only .NET's own metrics.
2. **Keep it for engine features only.** Rename it (e.g. `/ai/results/engine-features`) so nobody mistakes the
   numbers for official KPIs, and never show it on a dashboard.

AI team recommendation: option 2, because the "why" panels and alerts need to show the baselines they compared
against. Waiting for a decision.
