"""The one interface every forecast model implements, and the registry of candidates (F2 adds entries here).

A model is a deterministic function of what is known at the cutoff (see baselines.py for the contract):
    forecaster(usable, declared_closed_weekdays, cutoff, horizon) -> DataFrame indexed by the forecast dates
    with a `point` column (traceable models also return method / source_date / source_value).
The backtest, F3 model selection and the engine only talk to `ForecastModel`, so adding a candidate never
changes them. A model that cannot forecast at an origin raises baselines.ModelError; the backtest counts it as
a failed fold for that model only. InsufficientHistory (too little regular history, e.g. a weekday not yet seen at
the start of the series) is a skip, like a usable history under min_history_days: not a failed fold. Declared
closure dates are applied by the caller (closures.apply_declared_closures), point in time.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

import pandas as pd

from engines.forecast import candidates as c
from engines.forecast.baselines import drift, naive, rolling_average, seasonal_naive, weekday_mean
from engines.forecast.data_checks import MIN_DAYS_FOR_MODELS, MIN_OBSERVED_DAYS

Forecaster = Callable[[pd.Series, list[int], pd.Timestamp, int], pd.DataFrame]
ModelKind = Literal["baseline", "candidate", "experimental"]


@dataclass(frozen=True)
class ForecastModel:
    """name: unique, shown in backtests. kind: baseline (mandatory reference), candidate (may be served after
    F3), experimental (scored for comparison, never served in v1). min_history_days: usable days needed at an
    origin; with fewer, that model is skipped at that origin (other models are not affected)."""

    name: str
    forecaster: Forecaster
    kind: ModelKind = "baseline"
    min_history_days: int = MIN_OBSERVED_DAYS
    uses_calendar: bool = False  # step 4: the forecaster takes `calendar=` (calendar_features); baselines don't

    def forecast(
        self,
        usable: pd.Series,
        closed_weekdays: list[int],
        cutoff: pd.Timestamp,
        horizon: int,
        calendar: pd.DataFrame | None = None,
    ) -> pd.DataFrame:
        """calendar: EVENT_COLUMNS from the training window through the horizon, as known at the cutoff."""
        if self.uses_calendar and calendar is not None:
            return self.forecaster(usable, closed_weekdays, cutoff, horizon, calendar=calendar)  # type: ignore[call-arg]
        return self.forecaster(usable, closed_weekdays, cutoff, horizon)


SEASONAL_NAIVE = ForecastModel("seasonal_naive", seasonal_naive)
WEEKDAY_MEAN_4W = ForecastModel("weekday_mean_4w", weekday_mean)
BASELINES: tuple[ForecastModel, ...] = (
    ForecastModel("naive", naive),
    SEASONAL_NAIVE,
    ForecastModel("rolling_average_7d", rolling_average),
    ForecastModel("drift", drift),
    WEEKDAY_MEAN_4W,
)
STATISTICAL: tuple[ForecastModel, ...] = (
    ForecastModel("auto_ets", c.auto_ets, "candidate", MIN_DAYS_FOR_MODELS, uses_calendar=True),
    ForecastModel("theta", c.theta, "candidate", MIN_DAYS_FOR_MODELS, uses_calendar=True),
    ForecastModel("auto_arima", c.auto_arima, "candidate", MIN_DAYS_FOR_MODELS, uses_calendar=True),
)
EXPERIMENTAL: tuple[ForecastModel, ...] = (
    ForecastModel("lightgbm_detrended", c.lightgbm_detrended, "experimental", c.LGBM_MIN_DAYS, uses_calendar=True),
    ForecastModel("ridge_fourier", c.ridge_fourier, "experimental", MIN_DAYS_FOR_MODELS),
)
CANDIDATES: dict[str, ForecastModel] = {m.name: m for m in (*BASELINES, *STATISTICAL, *EXPERIMENTAL)}
SERVED_MODEL = SEASONAL_NAIVE  # the reference and the default; F3 (selection.py) may serve another per branch
