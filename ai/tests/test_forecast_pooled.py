"""Step 7: the pooled LightGBM (engines/forecast/pooled.py) and its three switches.

Data here is SYNTHETIC: it checks the mechanics (point in time, no leakage, the switches), not accuracy."""

from __future__ import annotations

from datetime import date

import numpy as np
import pandas as pd
import pytest

from data import calendar as cal
from engines.forecast import calendar_features as cf
from engines.forecast import pooled as pl
from engines.forecast.backtest import plan_origins, run_backtest
from engines.forecast.baselines import InsufficientHistory
from engines.forecast.closures import BranchMeta
from engines.forecast.models import CANDIDATES
from engines.forecast.selection import select_model

pytest.importorskip("lightgbm")

SA = BranchMeta(country="SA", city="Riyadh", payday_day=27)
WEEKLY = np.array([1.0, 0.95, 1.0, 1.1, 1.4, 1.3, 0.9])


def _frame(y: pd.Series) -> pd.DataFrame:
    return pd.DataFrame(
        {"value": y, "lines": 10.0, "positive_amount": y, "negative_amount": 0.0, "first_hour": 8.0, "last_hour": 20.0}
    )


def _pool(n: int = 6, end: str = "2024-06-30", options: pl.PooledOptions = pl.PooledOptions(), meta=SA):
    days = pd.date_range("2023-01-01", end, freq="D")
    rng = np.random.default_rng(1)
    frames = {
        f"b{i}": _frame(
            pd.Series(WEEKLY[days.day_of_week] * (400 + 50 * i) * rng.normal(1, 0.04, len(days)), index=days)
        )
        for i in range(n)
    }
    return pl.PooledLightGBM(frames, {b: meta for b in frames}, options), frames


def test_default_switches() -> None:
    """Pooled and Tweedie on (beat 0.8.0 on both dev benchmarks); Hijri lag and distances off (not measurable)."""
    assert pl.enabled({}) is True and pl.enabled({"BE_FORECAST_POOLED_LGBM": "0"}) is False
    assert pl.options_from({}) == pl.PooledOptions(tweedie=True)
    on = {"BE_FORECAST_POOLED_HIJRI": "1", "BE_FORECAST_POOLED_DISTANCE": "1"}
    assert pl.options_from(on) == pl.PooledOptions(True, True, True)
    assert pl.options_from({"BE_FORECAST_POOLED_TWEEDIE": "0"}) == pl.PooledOptions()


def test_one_fit_per_origin_serves_every_branch() -> None:
    pool, frames = _pool()
    origin = pd.Timestamp("2024-05-01")
    a = pool.model_for("b0").forecast(frames["b0"]["value"], [], origin, 14)
    pool.model_for("b3").forecast(frames["b3"]["value"], [], origin, 14)
    assert list(pool.fitted()) == [(origin, pl.L2)]  # one fit, shared
    actual = frames["b0"]["value"].reindex(a.index)
    assert float(((a["point"] - actual).abs() / actual).mean()) < 0.1
    assert (a.index > origin).all() and len(a) == 14


def test_no_leakage_future_data_does_not_change_a_fit() -> None:
    """The fit at an origin is the same whether the pool holds data after it or not (point in time)."""
    origin = pd.Timestamp("2024-03-01")
    long, frames = _pool(end="2024-06-30")
    short = pl.PooledLightGBM({b: f[f.index <= origin] for b, f in frames.items()}, long.metas, long.options)
    for b in ("b0", "b4"):
        np.testing.assert_allclose(long.points(b, origin), short.points(b, origin))


def test_future_spike_is_invisible_and_until_guards() -> None:
    pool, frames = _pool()
    origin = pd.Timestamp("2024-04-01")
    before = pool.points("b1", origin).copy()
    spiked = {b: f.copy() for b, f in frames.items()}
    spiked["b1"].loc[origin + pd.Timedelta(days=1) :, "value"] *= 10
    again = pl.PooledLightGBM(spiked, pool.metas, pool.options)
    np.testing.assert_allclose(again.points("b1", origin), before)
    with pytest.raises(AssertionError, match="past the allowed origin"):
        pool.model_for("b1", until=origin).forecast(frames["b1"]["value"], [], origin + pd.Timedelta(days=7), 14)


def test_branch_without_enough_history_is_skipped_not_failed() -> None:
    pool, frames = _pool()
    young = frames["b0"]["value"].copy()
    young[young.index < "2024-04-20"] = np.nan
    pool.frames["young"], pool.metas["young"] = _frame(young.dropna()), SA
    with pytest.raises(InsufficientHistory):
        pool.points("young", pd.Timestamp("2024-05-01"))


def test_missing_days_stay_unknown_never_zero() -> None:
    """A gap is NaN in the lags (rule 6), so the forecast is not dragged towards 0."""
    pool, frames = _pool()
    gap = frames["b2"].copy()
    gap.loc["2024-04-10":"2024-04-20", ["value", "lines", "positive_amount"]] = [np.nan, 0.0, 0.0]
    pool.frames["b2"] = gap
    pts = pool.points("b2", pd.Timestamp("2024-05-01"))
    assert pts.min() > 0.7 * 500 * WEEKLY.min()


def test_pooled_is_a_candidate_through_the_same_backtest_and_gate() -> None:
    pool, frames = _pool(end="2024-06-30")
    frame, meta = frames["b2"], SA
    plan = plan_origins(frame.index.min(), pd.Timestamp("2024-06-30"))
    assert plan is not None
    models = (CANDIDATES["seasonal_naive"], CANDIDATES["weekday_mean_4w"], pool.model_for("b2"))
    errors = run_backtest(frame, meta, models, plan)
    assert set(errors["method"]) >= {pl.NAME, "seasonal_naive"}
    sel = select_model(errors, {m.name: m.kind for m in models})
    assert sel.served in {pl.NAME, "seasonal_naive", "weekday_mean_4w"}
    assert any(c.method == pl.NAME and c.eligible for c in sel.candidates)


def test_tweedie_power_is_chosen_on_folds_before_any_holdout() -> None:
    pool, _ = _pool(options=pl.PooledOptions(tweedie=True))
    origin = pd.Timestamp("2024-06-01")
    choice = pool.objective_at(origin)
    assert choice.startswith("tweedie_")
    used = {o for o, _ in pool.fitted() if o != origin}
    # every fold's 14-day window ends before the largest holdout (49 days) could start
    assert used and all(o + pd.Timedelta(days=14) < origin - pd.Timedelta(days=48) for o in used)
    early, _ = _pool(options=pl.PooledOptions(tweedie=True))
    assert early.objective_at(pd.Timestamp("2023-04-01")) == pl.L2  # too few past folds: L2, as without the switch


def test_hijri_year_ago_offsets() -> None:
    days = pd.date_range("2024-03-01", "2024-05-01")
    back = pd.Series(cf.hijri_year_ago(SA, days, None), index=days)
    assert set(back.unique()) <= {353, 354, 355, 356}
    # 1 Ramadan 1445 (11 Mar 2024) -> 1 Ramadan 1444 (23 Mar 2023), Umm al-Qura
    assert pd.Timestamp("2024-03-11") - pd.Timedelta(days=int(back["2024-03-11"])) == pd.Timestamp("2023-03-23")


def test_hijri_lag_uses_months_as_known_at_the_origin(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Leakage (the step 4 rule): a month start announced after the origin does not move the year-ago date."""
    path = tmp_path / "overrides.csv"
    path.write_text(
        "event,hijri_year,month_start,announced_at,source\nramadan,1445,2024-03-12,2024-03-10T18:00:00,test\n"
    )
    monkeypatch.setattr(cal, "OVERRIDES", path)
    days = pd.date_range("2024-03-11", "2024-03-20")
    before = cf.hijri_year_ago(SA, days, date(2024, 3, 1))
    after = cf.hijri_year_ago(SA, days, date(2024, 3, 10))
    assert before[1] != after[1]  # 12 Mar is 2 Ramadan before the announcement, 1 Ramadan after
    assert (cf.hijri_year_ago(BranchMeta(country="US"), days, date(2024, 3, 10)) == before).all()  # no SA override


def test_distance_features_point_in_time(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "overrides.csv"
    path.write_text(
        "event,hijri_year,month_start,announced_at,source\nshawwal,1445,2024-04-11,2024-04-08T18:00:00,test\n"
    )
    monkeypatch.setattr(cal, "OVERRIDES", path)
    monkeypatch.setattr(cf, "CALENDAR", True)  # pre-launch 3 (B): calendar inputs only behind the one gate
    pool, _ = _pool(options=pl.PooledOptions(distance=True))
    days = pd.date_range("2024-03-20", "2024-04-14")
    to_eid_before, *_ = pool._distance_columns(SA, days, date(2024, 4, 1))
    to_eid_after, *_ = pool._distance_columns(SA, days, date(2024, 4, 9))
    i = days.get_loc(pd.Timestamp("2024-04-01"))
    assert to_eid_before[i] == 9 and to_eid_after[i] == 10  # Eid al-Fitr 10 Apr (Umm al-Qura) moved to 11 Apr
    cols = pool._distance_columns(BranchMeta(country="US"), days, date(2024, 4, 1))
    assert all(np.isnan(c).all() for c in cols)  # no Eid, no payday known for this branch: unknown, not far away
    _, _, to_pay, since_pay = pool._distance_columns(SA, days, None)
    assert to_pay.min() == 0 and since_pay.max() <= pl.DISTANCE_CAP


@pytest.mark.parametrize(
    "options", [pl.PooledOptions(hijri_lag=True), pl.PooledOptions(distance=True)], ids=["hijri", "distance"]
)
def test_switches_add_features_and_still_forecast(options: pl.PooledOptions) -> None:
    pool, frames = _pool(options=options)
    base, _ = _pool()
    origin = pd.Timestamp("2024-05-01")
    X, _, _ = pool._matrix(origin)
    X0, _, _ = base._matrix(origin)
    assert X.shape[1] == X0.shape[1] + (2 if options.hijri_lag else 4)
    assert np.isfinite(pool.points("b0", origin)).all()


def test_tweedie_choice_with_a_branch_that_has_no_data_yet() -> None:
    """Regression (Recruit dev run): a branch opening after an origin has no usable data there; the power choice
    must skip it, not fail on an index without dates."""
    pool, frames = _pool(options=pl.PooledOptions(tweedie=True))
    late = frames["b0"][frames["b0"].index >= "2024-06-15"]
    pool.frames["late"], pool.metas["late"] = late, SA
    assert pl.usable_at(late, SA, pd.Timestamp("2024-06-01")).index.dtype.kind == "M"
    assert pool.objective_at(pd.Timestamp("2024-06-01")).startswith("tweedie_")


def test_engine_runs_the_pooled_candidate_on_the_demo_chain(snapshot, monkeypatch: pytest.MonkeyPatch) -> None:
    from contracts.results import ForecastResult
    from engines.base import RunContext
    from engines.forecast.engine import ForecastEngine

    monkeypatch.setattr(ForecastEngine, "use_pool", True)
    out = ForecastEngine().run(RunContext(run_id="r", snapshot=snapshot, outputs={}))
    res = ForecastResult.model_validate(out.result)
    for b in res.branches:
        if b.status == "excluded":
            continue
        assert pl.NAME in {bt.method for bt in b.backtests}
        assert b.selection is not None and any(c.method == pl.NAME for c in b.selection.candidates)
        assert b.model is not None  # served after the same gate, whichever model wins
