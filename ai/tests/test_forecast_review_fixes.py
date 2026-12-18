"""Full-branch review after step 2 (17 Dec 2026): fixes, each with a test that failed first."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from engines.forecast.baselines import InsufficientHistory, ModelError
from engines.forecast.candidates import regular_series
from engines.forecast.selection import select_model

CUT = pd.Timestamp("2023-06-30")


def _history(days: int) -> pd.Series:
    idx = pd.date_range(end=CUT, periods=days, freq="D")
    return pd.Series(1000.0 + 10 * idx.day_of_week + np.arange(days), index=idx)


def test_a_too_gappy_series_is_a_failed_fold_even_when_it_is_also_short():
    """The >20% filled rule is checked before the 'too short' skip: a gappy series stays a failed fold (v0.7.1)."""
    h = _history(80)
    mondays = list(h.index[h.index.day_of_week == 0][:4])
    late = [d for d in h.index[40:] if d.day_of_week != 0][::3][:12]
    with pytest.raises(ModelError) as e:
        regular_series(h.drop(mondays + late), [], CUT)
    assert not isinstance(e.value, InsufficientHistory)


def _errors(rows: list[tuple[str, int]]) -> pd.DataFrame:
    """(method, origin index) -> one scored day per origin with fixed scaled errors."""
    out = []
    for method, k in rows:
        origin = pd.Timestamp("2023-03-01") + pd.Timedelta(days=7 * k)
        err = {"seasonal_naive": 10.0, "weekday_mean_4w": 6.0, "auto_ets": 5.0}[method]
        out.append((method, "selection", origin, origin + pd.Timedelta(days=1), 1, 100.0, 100.0 + err, err, 10.0))
    for method in ("seasonal_naive", "weekday_mean_4w", "auto_ets"):
        origin = pd.Timestamp("2023-06-01")
        err = {"seasonal_naive": 10.0, "weekday_mean_4w": 6.0, "auto_ets": 5.0}[method]
        out.append((method, "holdout", origin, origin + pd.Timedelta(days=1), 1, 100.0, 100.0 + err, err, 10.0))
    cols = ["method", "split", "origin", "date", "horizon", "actual", "forecast", "abs_error", "scale"]
    e = pd.DataFrame(out, columns=cols)
    e.attrs["failed"] = []
    return e


def test_early_skips_of_one_model_do_not_shrink_the_folds_the_others_share():
    """auto_ets skipped the 2 earliest of 5 selection origins (too little regular history there). The baselines
    still compare on all 5 folds, instead of 'only 3 shared folds' forcing seasonal naive."""
    rows = [(m, k) for m in ("seasonal_naive", "weekday_mean_4w") for k in range(5)] + [
        ("auto_ets", k) for k in (2, 3, 4)
    ]
    kinds = {"seasonal_naive": "baseline", "weekday_mean_4w": "baseline", "auto_ets": "candidate"}
    sel = select_model(_errors(rows), kinds)
    assert sel.shared_selection_folds == 5
    assert sel.served == "weekday_mean_4w"  # auto_ets is not compared on folds it skipped
    ets = next(c for c in sel.candidates if c.method == "auto_ets")
    assert not ets.eligible and "skipped" in ets.reason
