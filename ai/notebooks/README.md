# Engine notebooks

Research versions of the AI engines, built on the production data path
(mock .NET → snapshot → quality gate → marts) and the production connecting layer (Signal Store, insight builder,
agent loop, tool gateway). Each notebook writes its findings to `outputs/` (git-ignored), so run them **in order**.
When an engine is proven here, its logic moves into `engines/<name>/engine.py` with tests.

```bash
make notebooks          # runs 02 → 07 in order (about 2 minutes)
```

Setup: `uv pip install -e ".[ml,notebooks,dev]"`. On macOS LightGBM also needs `brew install libomp`.

| # | Notebook | Engine(s) | What it proves |
|---|---|---|---|
| 01 | `01_data_engineering` | data cleaning (exploration only) | Dataset profile; its parquet output is not used by the engines |
| 02 | `02_patterns` | Patterns | Busiest hours match a raw-CSV pivot; STL trend; Astoria delivery-share story |
| 03 | `03_forecast` | Forecast: baselines, ETS, **LightGBM** | Rolling-origin backtest, loss curves, WAPE, conformal intervals, feature importance, ablation |
| 04 | `04_anomaly` | Anomaly | Injected-anomaly benchmark (confusion matrix, PR curves), noise floor, Hell's Kitchen bakery waste story |
| 05 | `05_supplier_prices_root_cause` | Supplier prices, Root cause | 5/5 price stories, exact cost and sales bridges, March cost rise → milk |
| 06 | `06_inventory_recommendations` | Inventory, Insights, Recommendations | Stockout risk vs real urgent orders (confusion matrix), newsvendor order cut, ranked action cards |
| 07 | `07_assistant_agent` | Master agent + specialists | Router confusion matrix, grounding check on every answer, scope-leak and argument-injection tests |

## Results of the run on 2026-12-11 (synthetic data: only the sales lines are real)

| Area | Result |
|---|---|
| Forecast, branch × day | WAPE: seasonal naive 17.9% · weekday mean 14.5% · ETS 12.6% · LightGBM 10.3% ⚠️ **not an independent out-of-sample result**: the champion was chosen on the same 4 cutoffs these scores come from (selection bias), on 3 branches × 28 days of demo data. Independent test: Rossmann Stage 2 (`eval/rossmann_stage2_report.md`) |
| Forecast, product × day | WAPE: seasonal naive 52.8% · ETS 40.4% · LightGBM 34.1% ⚠️ same caveat: champion chosen on the scored cutoffs |
| Forecast intervals (80%) | Coverage: branch 92.9%, product 83.2% ⚠️ the "held-out" cutoffs were also used to pick the champion, and the published width is re-estimated on all 4 cutoffs, so this is not a clean coverage test |
| Forecast ablation | Without day-of-month, LightGBM loses its edge (branch 13.0%, worse than ETS) |
| Anomaly, injected | Robust residual F1 0.40 (precision 0.42, recall 0.39) > Isolation Forest 0.39 > week-over-week rule 0.27 |
| Anomaly, noise floor | Daily noise ±20%: changes ≥ 45% are caught about 60% of the time; smaller ones hide in normal days |
| Anomaly, real data | 0.7 sales alerts per branch per month; bakery waste spike found, 0 other waste flags |
| Supplier prices | 5/5 planted changes with exact date and %; milk +8% cost $863 (Mar–Jun) |
| Root cause | Every bridge sums exactly to its change (asserted); March cost rise → milk in all 3 branches |
| Stockout risk | F1 0.25 on Apr–Jun (precision 0.29, recall 0.22): only weakly predictable on this data |
| Bakery story | One insight: cut the daily fresh-bakery order by 11 units (66 → 56), about $433/month |
| Assistant router | Test accuracy 84% but CV 40%: too few training questions. Answers only when confident (38% of test, 100% right tool) |
| Assistant safety | 100% of answers grounded in tool numbers; 0 branch leaks; injected tenant/branch/SQL arguments dropped |

## Known limits
- Six months of one synthetic chain: no yearly seasonality, Ramadan or payday evidence; re-validate on real tenants.
- The router is a fast path only; the long tail of questions needs an LLM provider (open decision) or many real questions.
- Stockout prediction needs open purchase orders ("on order") to be useful.
