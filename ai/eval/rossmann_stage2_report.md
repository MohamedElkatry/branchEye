# Rossmann Stage 2: out-of-sample evaluation of the Forecast engine

Frozen config: `eval/rossmann_stage2_config.json` (frozen 2026-12-14T22:41:03+00:00, experiment `rossmann_stage2.v1`). Engine `forecast@0.7.1`, config hash `02aaef1ffd459e00`, 10 registered models. Data: Kaggle Rossmann `train.csv` sha256 `f6e4597c142d7d90`.

**DEMO DATA — NOT PRODUCTION VALIDATED.** Public benchmark accuracy is not production accuracy. This period is now spent: tuning on it and reporting it again as independent is not allowed.

Origins 2015-06-19, 2015-06-26, 2015-07-03, 2015-07-10, 2015-07-17, 2015-07-24; 14-day forecasts; actuals scored through 2015-07-31; 15 stores chosen with data up to 2015-06-19.

## Headline: engine vs best eligible baseline vs seasonal naive (days all three forecast)

| model | n | wape | mase | bias |
|---|---|---|---|---|
| best_baseline | 1023 | 15.129 | 0.657 | -1.385 |
| engine_served | 1023 | 15.788 | 0.682 | -0.018 |
| seasonal_naive | 1023 | 18.839 | 0.809 | -1.902 |

## By horizon

| horizon | mase best_baseline | mase engine_served | mase seasonal_naive | wape best_baseline | wape engine_served | wape seasonal_naive | bias best_baseline | bias engine_served | bias seasonal_naive | n best_baseline | n engine_served | n seasonal_naive |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | 0.255 | 0.306 | 0.309 | 7.177 | 9.061 | 8.368 | 2.208 | 2.955 | -0.288 | 90.000 | 90.000 | 90.000 |
| 2 | 0.604 | 0.498 | 0.634 | 6.793 | 6.084 | 5.592 | 0.026 | -4.439 | -1.895 | 18.000 | 18.000 | 18.000 |
| 3 | 1.076 | 1.081 | 1.766 | 22.947 | 23.547 | 40.069 | 2.568 | 3.131 | 0.702 | 90.000 | 90.000 | 90.000 |
| 4 | 0.888 | 0.933 | 1.516 | 21.517 | 22.912 | 38.578 | 1.026 | 0.419 | -0.131 | 90.000 | 90.000 | 90.000 |
| 5 | 0.620 | 0.700 | 1.064 | 15.602 | 17.632 | 27.814 | -0.239 | -0.864 | -1.236 | 90.000 | 90.000 | 90.000 |
| 6 | 0.580 | 0.651 | 0.975 | 14.757 | 16.650 | 25.569 | -1.752 | 1.758 | -1.627 | 90.000 | 90.000 | 90.000 |
| 7 | 0.568 | 0.635 | 0.840 | 13.810 | 15.450 | 21.099 | -1.556 | 1.098 | -3.785 | 90.000 | 90.000 | 90.000 |
| 8 | 0.326 | 0.402 | 0.345 | 8.249 | 10.695 | 8.558 | 1.966 | 5.819 | -1.221 | 75.000 | 75.000 | 75.000 |
| 9 | 0.652 | 0.729 | 0.715 | 7.099 | 7.189 | 6.931 | -2.998 | -5.575 | -5.675 | 15.000 | 15.000 | 15.000 |
| 10 | 0.972 | 0.884 | 0.544 | 18.965 | 17.391 | 9.023 | -2.546 | -0.720 | -1.429 | 75.000 | 75.000 | 75.000 |
| 11 | 0.872 | 0.839 | 0.607 | 18.910 | 18.346 | 11.450 | -3.628 | -2.844 | -1.549 | 75.000 | 75.000 | 75.000 |
| 12 | 0.623 | 0.619 | 0.502 | 14.528 | 13.901 | 10.940 | -4.243 | -3.539 | -1.938 | 75.000 | 75.000 | 75.000 |
| 13 | 0.526 | 0.530 | 0.484 | 12.453 | 12.297 | 10.082 | -6.573 | -1.923 | -4.427 | 75.000 | 75.000 | 75.000 |
| 14 | 0.584 | 0.591 | 0.495 | 13.296 | 13.297 | 11.004 | -4.664 | -1.233 | -5.286 | 75.000 | 75.000 | 75.000 |

## Every model vs the best eligible baseline (shared days)

`relative_mase` < 1 means better than the baseline the engine's own validation ranked best. `beats_baseline_share` = share of origin × store runs where the model's MASE is lower.

| index | model | kind | n | mase | best_baseline_mase | relative_mase | wape | bias | beats_baseline_share | origin_stores |
|---|---|---|---|---|---|---|---|---|---|---|
| 5 | ridge_fourier | experimental | 1023 | 0.673 | 0.657 | 1.023 | 15.692 | -2.163 | 0.333 | 90 |
| 9 | weekday_mean_4w | baseline | 1023 | 0.683 | 0.657 | 1.039 | 15.453 | -1.844 | 0.011 | 90 |
| 3 | lightgbm_detrended | experimental | 891 | 0.736 | 0.667 | 1.104 | 15.479 | 0.301 | 0.487 | 78 |
| 0 | auto_arima | candidate | 891 | 0.748 | 0.667 | 1.121 | 16.628 | 0.881 | 0.154 | 78 |
| 8 | theta | candidate | 891 | 0.764 | 0.667 | 1.146 | 17.615 | -3.387 | 0.244 | 78 |
| 1 | auto_ets | candidate | 891 | 0.778 | 0.667 | 1.166 | 18.041 | -2.401 | 0.192 | 78 |
| 7 | seasonal_naive | baseline | 1023 | 0.809 | 0.657 | 1.231 | 18.839 | -1.902 | 0.133 | 90 |
| 6 | rolling_average_7d | baseline | 1023 | 0.903 | 0.657 | 1.375 | 21.394 | -2.358 | 0.044 | 90 |
| 4 | naive | baseline | 1023 | 0.908 | 0.657 | 1.382 | 21.546 | -4.202 | 0.100 | 90 |
| 2 | drift | baseline | 1023 | 0.909 | 0.657 | 1.384 | 21.574 | -4.120 | 0.100 | 90 |

## Per branch

| store | served_models | fallbacks | n | served_wape | served_mase | served_bias | best_baseline_mase | eligible_folds_mean | intervals_accepted | coverage | runtime_s_mean |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 28 | weekday_mean_4w×6 | 0 | 66 | 22.144 | 0.533 | -1.095 | 0.533 | 116.500 | 0 |  | 76.040 |
| 41 | weekday_mean_4w×6 | 0 | 66 | 13.662 | 0.563 | 3.792 | 0.563 | 93.500 | 0 |  | 48.235 |
| 262 | auto_arima×6 | 0 | 77 | 8.814 | 0.571 | -0.713 | 0.588 | 117.500 | 5 | 0.914 | 162.252 |
| 274 | weekday_mean_4w×5, seasonal_naive×1 | 1 | 77 | 11.029 | 1.047 | -7.263 | 1.024 | 116.500 | 1 | 0.857 | 79.067 |
| 530 | theta×5, auto_ets×1 | 0 | 77 | 17.082 | 1.284 | -13.391 | 1.346 | 117.500 | 1 | 1.000 | 71.382 |
| 568 | auto_arima×6 | 0 | 66 | 14.685 | 0.697 | 2.120 | 0.619 | 116.500 | 0 |  | 147.548 |
| 574 | auto_arima×6 | 0 | 66 | 19.823 | 0.708 | -1.210 | 0.630 | 116.500 | 0 |  | 163.527 |
| 634 | auto_arima×4, weekday_mean_4w×2 | 0 | 66 | 19.509 | 0.543 | 1.717 | 0.512 | 116.500 | 0 |  | 145.985 |
| 684 | weekday_mean_4w×6 | 0 | 66 | 18.027 | 0.622 | -1.682 | 0.622 | 93.500 | 0 |  | 57.738 |
| 722 | auto_arima×3, seasonal_naive×2, weekday_mean_4w×1 | 3 | 66 | 18.877 | 0.637 | 11.258 | 0.511 | 116.500 | 0 |  | 116.557 |
| 770 | weekday_mean_4w×4, auto_arima×2 | 2 | 66 | 21.723 | 0.503 | 2.786 | 0.481 | 116.500 | 0 |  | 116.210 |
| 852 | auto_arima×6 | 0 | 66 | 21.225 | 0.665 | 4.671 | 0.597 | 116.500 | 0 |  | 157.183 |
| 914 | auto_arima×4, weekday_mean_4w×2 | 2 | 66 | 16.023 | 0.618 | -1.126 | 0.579 | 116.500 | 0 |  | 130.287 |
| 958 | weekday_mean_4w×6 | 0 | 66 | 11.072 | 0.545 | 3.090 | 0.545 | 116.500 | 0 |  | 70.877 |
| 962 | weekday_mean_4w×6 | 0 | 66 | 21.954 | 0.544 | 6.771 | 0.544 | 115.500 | 0 |  | 84.275 |

## Selection frequency and decisions

| index | served | chosen |
|---|---|---|
| auto_arima | 37 | 44 |
| auto_ets | 1 | 1 |
| seasonal_naive | 3 | 0 |
| theta | 5 | 5 |
| weekday_mean_4w | 44 | 40 |

| decision | count |
|---|---|
| selected | 82 |
| fallback_baseline | 5 |
| seasonal_naive | 3 |

## Intervals (80%, published only when the engine's holdout coverage check accepts them)

| accepted_runs | runs | scored_points_with_interval | coverage |
|---|---|---|---|
| 7 | 90 | 91 | 0.923 |

| horizon | coverage | n |
|---|---|---|
| 1 | 0.857 | 7 |
| 2 | 1.000 | 7 |
| 3 | 1.000 | 7 |
| 4 | 0.714 | 7 |
| 5 | 0.857 | 7 |
| 6 | 0.857 | 7 |
| 7 | 0.714 | 7 |
| 8 | 1.000 | 6 |
| 9 | 1.000 | 6 |
| 10 | 1.000 | 6 |
| 11 | 1.000 | 6 |
| 12 | 1.000 | 6 |
| 13 | 1.000 | 6 |
| 14 | 1.000 | 6 |

## Eligible folds (served model, selection split, per horizon)

| index | min | mean | max |
|---|---|---|---|
| 1 | 89.0 | 113.2 | 120.0 |
| 3 | 83.0 | 108.6 | 120.0 |
| 4 | 87.0 | 113.0 | 120.0 |
| 5 | 85.0 | 110.6 | 120.0 |
| 6 | 79.0 | 105.6 | 120.0 |
| 7 | 84.0 | 108.2 | 120.0 |
| 8 | 89.0 | 113.2 | 120.0 |
| 10 | 83.0 | 108.5 | 120.0 |
| 11 | 87.0 | 113.0 | 120.0 |
| 12 | 85.0 | 110.6 | 120.0 |
| 13 | 79.0 | 105.5 | 120.0 |
| 14 | 84.0 | 108.2 | 120.0 |
| 2 | 87.0 | 108.2 | 120.0 |
| 9 | 87.0 | 108.2 | 120.0 |

## Runtime (seconds per store × origin engine run)

| index | mean | 50% | max | wall_s | runs |
|---|---|---|---|---|---|
| seconds | 108.5 | 101.0 | 231.6 | 688.1 | 90 |

## Actual classes of the forecast days

| actual_class | forecast days |
|---|---|
| scored | 1023 |
| closed | 132 |
| after_end | 105 |

## Retrospective only: promotion and holiday breakdown

Not used for any decision; the engine has no promotion or holiday inputs.

| flag | value | model | n | wape | mase | bias |
|---|---|---|---|---|---|---|
| Promo | 0.000 | engine_served | 573 | 17.283 | 0.645 | 12.824 |
| Promo | 1.000 | engine_served | 450 | 14.312 | 0.729 | -12.698 |
| Promo | 0.000 | best_baseline | 573 | 15.355 | 0.585 | 11.072 |
| Promo | 1.000 | best_baseline | 450 | 14.905 | 0.749 | -13.684 |
| SchoolHoliday | 0.000 | engine_served | 725 | 15.658 | 0.703 | 0.810 |
| SchoolHoliday | 1.000 | engine_served | 298 | 16.098 | 0.629 | -1.985 |
| SchoolHoliday | 0.000 | best_baseline | 725 | 14.754 | 0.667 | -0.286 |
| SchoolHoliday | 1.000 | best_baseline | 298 | 16.018 | 0.634 | -3.995 |
| StateHoliday | 0 | engine_served | 1023 | 15.788 | 0.682 | -0.018 |
| StateHoliday | 0 | best_baseline | 1023 | 15.129 | 0.657 | -1.385 |
