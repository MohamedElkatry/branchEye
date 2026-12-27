"""F5 versioning: what is needed to reproduce and trust a forecast result.

    config_hash     sha256 of every rule and threshold the pipeline used (data checks, folds, models with their
                    kinds and history needs, selection rule, interval method): same hash = same rules
    libraries       versions of the numeric libraries the models run on (a model refit on other versions may
                    differ in the last digits)
    output_hash     sha256 of the branches and points (not the run envelope): same snapshot + same config_hash +
                    same libraries must give the same output_hash
    validation      demo / synthetic / unknown data is labelled; nothing is production validated by this engine
No LLM is involved anywhere in the forecast pipeline (tests/test_forecast_publish.py checks the imports).
"""

from __future__ import annotations

import hashlib
import json
import platform
from importlib import metadata
from typing import Any

from engines.forecast import (
    accuracy,
    backtest,
    bias,
    blend,
    calendar_features,
    candidates,
    cold_start,
    data_checks,
    decompose,
    ensemble,
    explain,
    foundation,
    hourly,
    intervals,
    pooled,
    promotions,
    schedules,
    selection,
    targets,
    thief,
)
from data import calendar as cal
from data import calendar_context
from engines.forecast.models import CANDIDATES

LIBRARIES = ("numpy", "pandas", "statsmodels", "scikit-learn", "lightgbm")
DEMO_LABEL = "DEMO DATA — NOT PRODUCTION VALIDATED"
UNKNOWN_LABEL = "DATA ORIGIN UNKNOWN — NOT PRODUCTION VALIDATED"
PRODUCTION_LABEL = "NOT PRODUCTION VALIDATED"


def _sha256(obj: Any) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, default=str, ensure_ascii=False).encode()).hexdigest()


def config() -> dict[str, Any]:
    """Every rule and threshold that shapes the output, in one canonical structure."""
    return {
        "data_checks": {
            k: getattr(data_checks, k)
            for k in (
                "MIN_OBSERVED_DAYS",
                "MIN_DAYS_FOR_MODELS",
                "MAX_OPEN_DAYS_WITHOUT_SALES",
                "MAX_DAYS_BEHIND",
                "MISSING_WARN_PCT",
                "OUTLIER_Z",
                "POSSIBLY_CLOSED_SHARE",
                "PARTIAL_SALES_SHARE",
                "PARTIAL_HOURS_SHORT",
            )
        },
        # only when on: off, these settings change nothing, so they must not change the hash
        "cleaning": {
            k: getattr(data_checks, k)
            for k in (
                "CLEANING_PARTS",
                "OUTLIER_TRAIN_Z",
                "OUTLIER_WEEKS",
                "OUTLIER_SPREAD_FLOOR",
                "MIN_PER_WEEKDAY_FOR_OUTLIERS",
                "SHIFT_RATIO",
                "SHIFT_AFTER_DAYS",
                "SHIFT_BEFORE_DAYS",
                "SHIFT_SHARP_DAYS",
                "SHIFT_MIN_FOLLOWING",
                "PROMO_SHARE_FACTOR",
                "PROMO_SHARE_MIN",
            )
        }
        if data_checks.CLEANING
        else False,
        "backtest": {
            k: getattr(backtest, k)
            for k in (
                "HORIZON_DAYS",
                "ORIGIN_STEP_DAYS",
                "MIN_TRAIN_DAYS",
                "HOLDOUT_DAYS",
                "HOLDOUT_FOLDS",
                "MIN_SELECTION_FOR_LONG_HOLDOUT",
            )
        },
        "models": [
            {
                "name": m.name,
                "kind": m.kind,
                "min_history_days": m.min_history_days,
                "forecaster": f"{m.forecaster.__module__}.{m.forecaster.__qualname__}",
            }
            for m in CANDIDATES.values()
        ],
        "candidates": {
            k: getattr(candidates, k)
            for k in (
                "MODEL_WINDOW_DAYS",
                "MAX_FILLED_SHARE",
                "LGBM_MIN_DAYS",
                "ARIMA_ORDERS",
                "LGBM_LAGS",
                "LEVEL_DAYS",
                "LEVEL_LAG",
                "RIDGE_WINDOW_DAYS",
                "FOURIER_TERMS",
            )
        },
        "calendar": calendar_features.config(),  # False when off (BE_FORECAST_CALENDAR=0)
        # F14: always. With the switch off no model takes the calendar any more (pre-launch 3, B), but every point
        # still carries calendar_events / calendar_status (C-027), which a new override row or table changes
        "calendar_tables": cal.calendar_version(),
        # and the policy over them (which countries get Hijri events, whose announcements count): the day flags
        # follow it with the switch off too (independent review, 22 Dec 2026)
        "calendar_policy": {
            "hijri_countries": sorted(calendar_features.HIJRI_COUNTRIES),
            "announcements_for": sorted(calendar_context.OFFICIAL),
        },
        "pooled": pooled.config(),  # False when BE_FORECAST_POOLED_LGBM=0
        "foundation": foundation.config(),  # on by default since 0.14.0; False with BE_FORECAST_FOUNDATION=0
        "ensemble": ensemble.config(),  # False unless BE_FORECAST_ENSEMBLE=1
        **({"blend": blend.config()} if blend.ENABLED and pooled.ENABLED else {}),  # only when it can run
        **({"thief": thief.config()} if thief.ENABLED else {}),  # round 2 (A), likewise
        **({"targets": targets.config()} if len(targets.ENABLED_TARGETS) > 1 else {}),  # step 5b, likewise
        **({"weekly_closures": schedules.config()} if schedules.ENABLED else {}),  # Task 11, off by default
        **({"promotions": promotions.config()} if promotions.ENABLED else {}),  # Task 10, off by default
        "bias": bias.config(),  # on by default since 0.14.0; False with BE_FORECAST_BIAS=0
        "orders_aov": decompose.config(),  # False unless BE_FORECAST_ORDERS_AOV=1
        "cold_start": cold_start.config(),  # False unless BE_FORECAST_COLD_START=1
        "hourly": hourly.config(),  # False unless BE_FORECAST_HOURLY=1
        "accuracy": accuracy.config(),  # False unless BE_FORECAST_ACCURACY=1
        "explain": explain.config(),  # False unless BE_FORECAST_EXPLAIN=1
        "selection": {k: getattr(selection, k) for k in ("RULE", "REFERENCE", "MIN_SHARED_FOLDS", "MIN_WIN_SHARE")},
        "intervals": intervals.config(),  # the 0.12.0 settings exactly unless BE_FORECAST_INTERVALS_WEEKDAY=1
    }


def config_hash() -> str:
    return _sha256(config())


FOUNDATION_LIBRARIES = ("torch", "chronos-forecasting", "tirex-2")  # F13: what the foundation models ran on


def library_versions() -> dict[str, str]:
    out = {"python": platform.python_version()}
    for name in (*LIBRARIES, *(FOUNDATION_LIBRARIES if foundation.ENABLED else ())):
        try:
            out[name] = metadata.version(name)
        except metadata.PackageNotFoundError:
            out[name] = "not installed"
    return out


def output_hash(result: dict[str, Any]) -> str:
    """sha256 of the forecast content (branches and points), from the JSON form that is published."""
    return _sha256({"branches": result["branches"], "points": result["points"]})


def validation_label(data_origin: str | None) -> tuple[str, str]:
    """(data_origin, label). Only "production" data escapes the demo / unknown label, and even then the
    engine does not claim production validation: that needs monitoring of real forecasts against real sales."""
    origin = (data_origin or "unknown").lower()
    if origin == "production":
        return origin, PRODUCTION_LABEL
    if origin in ("demo", "synthetic"):
        return origin, DEMO_LABEL
    return origin, UNKNOWN_LABEL
