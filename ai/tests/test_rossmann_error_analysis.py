"""Regression tests for eval/rossmann_error_analysis.py (the Stage 2 diagnosis).

The calculations are checked by hand on small synthetic folds, always. The saved-result tests need the Kaggle files
and the saved Stage 2 run (both git-ignored) and are skipped without them."""

import numpy as np
import pandas as pd
import pytest

from eval import forecast_rossmann as E
from eval import rossmann_error_analysis as A
from mock_dotnet import rossmann as R

needs_data = pytest.mark.skipif(not R.available(), reason="Rossmann files not in datasets/rossmann (Kaggle)")
needs_results = pytest.mark.skipif(
    not (R.available() and A.FOLDS.exists() and (E.OUT / "rows.parquet").exists()),
    reason="saved Stage 2 results not found (run the evaluation and `collect`)",
)


# ---------------------------------------------------------------- the loss
def candidate(method, kind, selection, holdout):
    return {"method": method, "model_kind": kind, "selection_mase": selection, "holdout_mase": holdout}


def test_run_gaps_by_hand():
    day = pd.Timestamp("2015-06-22").date()
    rows = pd.DataFrame(
        [
            {
                "origin": "o",
                "store": 1,
                "model": m,
                "kind": k,
                "date": day,
                "horizon": 3,
                "forecast": f,
                "actual": 100.0,
                "actual_class": "scored",
            }
            for m, k, f in (
                ("auto_arima", "candidate", 130.0),
                (A.BASE, "baseline", 110.0),
                ("engine_served", "served", 130.0),
            )
        ]
    )
    branches = pd.DataFrame(
        [
            {
                "origin": "o",
                "store": 1,
                "served": "auto_arima",
                "chosen": "auto_arima",
                "decision": "selected",
                "best_baseline": A.BASE,
                "scale": 10.0,
                "candidates": [
                    candidate("auto_arima", "candidate", 0.60, 0.9),
                    candidate(A.BASE, "baseline", 0.61, 0.8),
                ],
            }
        ]
    )
    g = A.run_gaps(rows, branches).iloc[0]
    assert g["chosen_is_model"] and g["gap"] == pytest.approx(2.0)  # 3.0 - 1.0: positive = engine worse
    assert g["backtest_margin"] == pytest.approx(0.01)  # positive = the choice looked better
    assert g["holdout_margin"] == pytest.approx(-0.1) and g["test_margin"] == pytest.approx(-2.0)


def test_paired_t_without_lags_is_the_plain_t_value_and_ignores_missing_folds():
    x = pd.Series([1.0, 2.0, np.nan, 3.0, 2.0])
    v = np.array([1.0, 2.0, 3.0, 2.0])
    mean, t = A.paired_t(x, lags=0)
    assert mean == pytest.approx(2.0) and t == pytest.approx(2.0 / np.sqrt(v.var() / 4))


def per_fold(n=64, switch=None):
    """One store: auto_arima is 0.1 better than the baseline until fold `switch`, then 0.1 worse."""
    lead = np.where(np.arange(n) < (n if switch is None else switch), -0.1, 0.1)
    index = pd.MultiIndex.from_product(
        [[1], pd.date_range("2014-01-03", periods=n, freq="7D")], names=["store", "origin"]
    )
    return pd.DataFrame({"auto_arima": 1.0 + lead, A.BASE: 1.0}, index=index)


def test_walk_forward_measures_the_next_folds_only():
    out = A.walk_forward(per_fold())
    assert len(out) == 2 and set(out["chosen"]) == {"auto_arima"}
    assert out["margin"].tolist() == pytest.approx([0.1, 0.1]) and out["gain"].tolist() == pytest.approx([0.1, 0.1])


def test_walk_forward_never_chooses_on_unfinished_or_future_folds():
    """At fold 52 the folds 50 and 51 still have days ahead: making every fold from 50 on terrible for the chosen
    model changes the measured gain, not the choice or its margin."""
    before, after = A.walk_forward(per_fold()).iloc[0], A.walk_forward(per_fold(switch=50)).iloc[0]
    assert after["chosen"] == before["chosen"] and after["margin"] == pytest.approx(before["margin"])
    assert after["gain"] == pytest.approx(-0.1)


# ---------------------------------------------------------------- promotions
def test_promo_bias_and_the_share_of_error_it_carries():
    """Forecast 100 every day, actual 80 without and 125 with a promotion: the whole error is the promo offset."""
    d = pd.DataFrame(
        {"method": "m", "store": 1, "Promo": [0, 0, 1, 1], "forecast": 100.0, "actual": [80.0, 80.0, 125.0, 125.0]}
    )
    d["abs_error"] = (d["forecast"] - d["actual"]).abs()
    bias = A.promo_bias(d, "method").loc["m"]
    assert bias[0] == pytest.approx(25.0) and bias[1] == pytest.approx(-20.0)
    share = A.promo_share(d).loc["m"]
    assert share["wape"] == pytest.approx(100 * 90 / 410)
    assert share["wape_promo_offset_removed"] == pytest.approx(0.0)


# ---------------------------------------------------------------- intervals
def weekday_folds(monday_error=0.5, other=0.1):
    """Weekly Friday origins and calibration origins 3 days earlier (Tuesdays), closed on Sundays. Every error is
    `other`, except on Mondays: the pattern that horizon-only quantiles attach to the wrong weekday."""
    fridays = pd.date_range("2013-03-01", periods=70, freq="7D")
    rows = []
    for split, origins in (("selection", fridays), ("calibration", fridays - pd.Timedelta(days=3))):
        for o in origins:
            for h in range(1, 15):
                d = o + pd.Timedelta(days=h)
                if d.dayofweek != 6:
                    e = monday_error if d.dayofweek == 0 else other
                    rows.append((A.BASE, split, o, d, h, 100 * (1 + e), 100.0, 100 * e, 10.0, 1))
    return pd.DataFrame(
        rows,
        columns=["method", "split", "origin", "date", "horizon", "actual", "forecast", "abs_error", "scale", "store"],
    )


def test_rolling_coverage_exposes_the_weekday_mismatch_and_skips_closed_days():
    checks, points = A.rolling_coverage(weekday_folds())
    by_day = points.groupby("weekday")[["horizon", "weekday_matched"]].mean()
    assert by_day.loc["Monday", "horizon"] == 0.0  # Friday's small errors applied to Monday
    assert (by_day["weekday_matched"] == 1.0).all()
    assert "Sunday" not in by_day.index and len(checks) > 0  # closed: no actual, never counted as a miss
    assert "Wednesday" not in by_day.index  # horizons 5 and 12 have no quantile: left out


def test_rolling_coverage_calibrates_on_finished_past_folds_only():
    """The first check starts at the 54th origin. Everything calibrated later (over 20% of the scores, enough to
    move an 80% quantile) is made absurd: that check must not change."""
    folds = weekday_folds()
    start = sorted(folds.loc[folds["split"] == "selection", "origin"].unique())[53]
    changed = folds.copy()
    changed.loc[(folds["split"] == "calibration") & (folds["date"] > start), "actual"] = 10_000.0
    before, after = A.rolling_coverage(folds)[0], A.rolling_coverage(changed)[0]
    pd.testing.assert_series_equal(before.iloc[0], after.iloc[0])
    assert before.iloc[0]["horizon"] < 1.0  # a leak would raise it to full coverage


# ---------------------------------------------------------------- development folds
@needs_data
def test_development_folds_hold_every_split_and_no_test_day(monkeypatch):
    from engines.forecast import models

    monkeypatch.setenv(R.AS_OF_ENV, "")
    monkeypatch.setenv(R.SAMPLE_ENV, "")
    monkeypatch.setattr(models, "CANDIDATES", {m.name: m for m in (models.SEASONAL_NAIVE, models.WEEKDAY_MEAN_4W)})
    E._snapshot.cache_clear()
    out = A._collect_one((574, (574, 28)))
    assert set(out["split"]) == {"selection", "holdout", "calibration"} and set(out["store"]) == {574}
    assert out["date"].max() <= pd.Timestamp(A.DEV_END)

    from engines.forecast import backtest

    real = backtest.score_origins
    monkeypatch.setattr(backtest, "score_origins", lambda *a: real(*a).assign(date=pd.Timestamp("2015-06-20")))
    with pytest.raises(AssertionError, match="test-period day"):
        A._collect_one((574, (574, 28)))
    E._snapshot.cache_clear()


# ---------------------------------------------------------------- the saved results
@needs_results
def test_development_folds_reproduce_the_engines_own_selection_scores():
    """Same folds, same eligibility, same shared days as the frozen run at 2015-06-19: equal to its 3 decimals."""
    _, _, branches = E.load_results()
    folds = pd.read_parquet(A.FOLDS)
    assert folds["date"].max() <= pd.Timestamp(A.DEV_END)
    folds = folds[(folds["split"] == "selection") & folds["scale"].notna()]
    for r in branches[branches["origin"] == A.DEV_END].itertuples():
        saved = {c["method"]: c["selection_mase"] for c in r.candidates if c["eligible"]}
        g = folds[(folds["store"] == r.store) & folds["method"].isin(list(saved))]
        shared = g.groupby(["origin", "date"])["method"].transform("nunique") == len(saved)
        mase = (g["abs_error"] / g["scale"])[shared].groupby(g["method"]).mean()
        assert mase.to_dict() == pytest.approx(saved, abs=6e-4), r.store


@needs_results
def test_the_committed_report_is_what_the_saved_results_produce():
    assert A.build_report() == A.REPORT.read_text()
