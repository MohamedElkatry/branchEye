"""Step 7b: the ensemble candidate (ensemble.py) and the foundation-model candidates (foundation.py).

SYNTHETIC data and a stub predictor in place of Chronos-3 / TiRex-2 (the foundation extra is not installed in CI):
these check the mechanics (point in time, caching, the gate path), not accuracy."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from engines.forecast import ensemble as ens
from engines.forecast import foundation as fd
from engines.forecast import pooled as pl
from engines.forecast.backtest import plan_origins, run_backtest
from engines.forecast.baselines import InsufficientHistory
from engines.forecast.closures import BranchMeta
from engines.forecast.models import CANDIDATES
from engines.forecast.selection import select_model

pytest.importorskip("lightgbm")
pytest.importorskip("statsmodels")

WEEKLY = np.array([1.0, 0.95, 1.0, 1.1, 1.4, 1.3, 0.9])
META = BranchMeta(country="US")


def _frame(y: pd.Series) -> pd.DataFrame:
    return pd.DataFrame(
        {"value": y, "lines": 10.0, "positive_amount": y, "negative_amount": 0.0, "first_hour": 8.0, "last_hour": 20.0}
    )


def _frames(n: int = 4, start: str = "2023-06-01", end: str = "2024-06-30") -> dict[str, pd.DataFrame]:
    days = pd.date_range(start, end, freq="D")
    rng = np.random.default_rng(3)
    return {
        f"b{i}": _frame(
            pd.Series(WEEKLY[days.day_of_week] * (300 + 40 * i) * rng.normal(1, 0.04, len(days)), index=days)
        )
        for i in range(n)
    }


class StubPredictor:
    """Seasonal naive on the context (last non-NaN same weekday); records each call's contexts."""

    def __init__(self) -> None:
        self.calls: list[list[np.ndarray]] = []

    def __call__(self, contexts: list[np.ndarray], horizon: int) -> list[np.ndarray]:
        self.calls.append(contexts)
        out = []
        for c in contexts:
            s = pd.Series(c)
            out.append(np.array([s.iloc[len(c) - 7 + (h % 7) :: -7].dropna().iloc[0] for h in range(horizon)]))
        return out


# ---------------------------------------------------------------- foundation
def test_foundation_on_by_default_since_0_14_0_and_pinned(monkeypatch: pytest.MonkeyPatch) -> None:
    assert fd.enabled({}) is True and fd.enabled({"BE_FORECAST_FOUNDATION": "0"}) is False
    monkeypatch.setattr(fd, "ENABLED", False)
    assert fd.config() is False
    assert set(fd.MODELS) == {"chronos3", "tirex2"}
    assert all(len(m["revision"]) == 40 for m in fd.MODELS.values())  # weights pinned to a revision
    assert fd.MODELS["tirex2"]["repo"].endswith("fevbench")  # the checkpoint that never saw Recruit


def test_point_is_the_mean_of_the_quantiles_by_default_or_the_median() -> None:
    """BE_FORECAST_FOUNDATION_POINT: the mean of the 9 quantiles 0.1..0.9 (default since 0.14.0) or the median (q0.5,
    the 0.10.0 behaviour)."""
    assert fd.point_method({}) == "mean"
    assert fd.point_method({"BE_FORECAST_FOUNDATION_POINT": "median"}) == "median"
    with pytest.raises(ValueError, match="BE_FORECAST_FOUNDATION_POINT"):
        fd.point_method({"BE_FORECAST_FOUNDATION_POINT": "p90"})
    assert fd.QUANTILES == (0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9)
    q = np.array([[1.0, 10.0], [2, 20], [3, 30], [4, 40], [5, 50], [6, 60], [7, 70], [8, 80], [30, 900]])  # 9 x h
    np.testing.assert_allclose(fd.point_from_quantiles(q, "median"), [5.0, 50.0])
    np.testing.assert_allclose(fd.point_from_quantiles(q, "mean"), [q[:, 0].mean(), q[:, 1].mean()])


def test_point_method_is_in_the_config_when_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(fd, "ENABLED", True)
    monkeypatch.setattr(fd, "POINT", "mean")
    cfg = fd.config()
    assert isinstance(cfg, dict) and cfg["point"] == "mean"


def test_one_batch_per_origin_shared_by_every_branch() -> None:
    stub = StubPredictor()
    frames = _frames()
    fm = fd.FoundationForecasts("chronos3", frames, {b: META for b in frames}, predictor=stub)
    origin = pd.Timestamp("2024-05-01")
    a = fm.model_for("b0").forecast(frames["b0"]["value"], [], origin, 14)
    fm.model_for("b2").forecast(frames["b2"]["value"], [], origin, 14)
    assert len(stub.calls) == 1 and len(stub.calls[0]) == 4  # one call, every branch in it
    assert len(a) == 14 and (a.index > origin).all()
    assert all(len(c) <= fd.CONTEXT_DAYS for c in stub.calls[0])


def test_foundation_context_is_point_in_time_and_keeps_gaps_unknown() -> None:
    stub = StubPredictor()
    frames = _frames()
    gap = frames["b1"].copy()
    gap.loc["2024-04-10":"2024-04-14", ["value", "lines", "positive_amount"]] = [np.nan, 0.0, 0.0]
    frames["b1"] = gap
    fm = fd.FoundationForecasts("tirex2", frames, {b: META for b in frames}, predictor=stub)
    origin = pd.Timestamp("2024-05-01")
    ctx = fm.context("b1", origin)
    assert ctx is not None and np.isnan(ctx).sum() == 5 and not (ctx == 0).any()  # unknown, never 0
    spiked = {b: f.copy() for b, f in frames.items()}
    spiked["b1"].loc[origin + pd.Timedelta(days=1) :, "value"] *= 10
    again = fd.FoundationForecasts("tirex2", spiked, fm.metas, predictor=StubPredictor())
    np.testing.assert_allclose(again.points("b1", origin), fm.points("b1", origin))  # later data unseen
    with pytest.raises(AssertionError, match="past the allowed origin"):
        fm.model_for("b1", until=origin).forecast(frames["b1"]["value"], [], origin + pd.Timedelta(days=7), 14)


def test_foundation_skips_a_branch_with_too_little_history() -> None:
    frames = _frames()
    frames["new"] = frames["b0"][frames["b0"].index >= "2024-04-20"]
    fm = fd.FoundationForecasts("chronos3", frames, {b: META for b in frames}, predictor=StubPredictor())
    with pytest.raises(InsufficientHistory):
        fm.points("new", pd.Timestamp("2024-05-01"))


def test_engine_warns_when_the_extra_is_missing(snapshot, monkeypatch: pytest.MonkeyPatch) -> None:
    from engines.base import RunContext
    from engines.forecast.engine import ForecastEngine

    monkeypatch.setattr(ForecastEngine, "use_foundation", True)
    monkeypatch.setattr(fd, "available", lambda: False)
    out = ForecastEngine().run(RunContext(run_id="r", snapshot=snapshot, outputs={}))
    assert any("foundation extra is not installed" in w for w in out.warnings)


# ---------------------------------------------------------------- ensemble
def _errors() -> pd.DataFrame:
    """Backtest rows of three statistical models, the pooled model and a foundation model on one branch."""
    rows = []
    origins = pd.date_range("2024-01-07", periods=10, freq="7D")
    bias = {"auto_ets": 5.0, "theta": 1.0, "auto_arima": 9.0, pl.NAME: -2.0, "tirex2": 3.0, "chronos3": 7.0}
    for o in origins:
        for h in range(1, 15):
            d = o + pd.Timedelta(days=h)
            for m, b in bias.items():
                fc = 100.0 + b
                rows.append((m, "selection", o, d, h, 100.0, fc, abs(100.0 - fc), 10.0, "normal"))
    out = pd.DataFrame(
        rows,
        columns=["method", "split", "origin", "date", "horizon", "actual", "forecast", "abs_error", "scale", "segment"],
    )
    out.attrs = {"failed": [], "kinds": dict.fromkeys(bias, "candidate")}
    return out


def test_ensemble_off_by_default_and_needs_two_groups() -> None:
    assert ens.enabled({}) is False and ens.config() is False
    assert ens.groups({"auto_ets", "theta"}) == []  # statistical only: no ensemble
    assert ens.groups({"auto_ets", pl.NAME}) == [("auto_ets",), (pl.NAME,)]
    assert ens.groups({pl.NAME, "tirex2"}) == []  # needs a statistical member


def test_ensemble_rows_are_the_mean_of_the_best_member_per_group() -> None:
    errors = _errors()
    out = ens.add_rows(errors)
    e = out[out["method"] == ens.NAME]
    assert out.attrs["kinds"][ens.NAME] == "candidate"
    # the first origin has no earlier day to choose from: skipped
    assert e["origin"].min() == errors["origin"].unique()[1]
    # theta (+1), pooled (-2), tirex2 (+3) are the best of their groups: mean +2/3
    assert np.allclose(e["forecast"], 100.0 + (1.0 - 2.0 + 3.0) / 3)


def test_ensemble_choice_is_point_in_time() -> None:
    """Changing errors dated after an origin never changes the member chosen at that origin."""
    errors = _errors()
    origin = errors["origin"].unique()[4]
    before = ens.best(errors, ens.STATISTICAL, origin)
    later = errors["date"] > origin
    changed = errors.copy()
    changed.loc[later & (changed["method"] == "theta"), "abs_error"] = 99.0
    assert ens.best(changed, ens.STATISTICAL, origin) == before == "theta"
    assert ens.best(changed, ens.STATISTICAL, errors["date"].max()) != "theta"


def test_ensemble_goes_through_the_backtest_gate_and_forecasts_live() -> None:
    frames = _frames(start="2023-01-01")
    pool = pl.PooledLightGBM(frames, {b: META for b in frames})
    frame = frames["b2"]
    cutoff = frame.index.max()
    plan = plan_origins(frame.index.min(), cutoff)
    assert plan is not None
    models = (CANDIDATES["seasonal_naive"], CANDIDATES["theta"], pool.model_for("b2"))
    errors = ens.add_rows(run_backtest(frame, META, models, plan))
    assert ens.NAME in set(errors["method"])
    sel = select_model(errors, errors.attrs["kinds"])
    assert any(c.method == ens.NAME and c.eligible for c in sel.candidates)
    live = ens.model(errors, {m.name: m for m in models}).forecast(frame["value"], [], cutoff, 14)
    theta = CANDIDATES["theta"].forecast(frame["value"], [], cutoff, 14)["point"]
    pooled = pool.model_for("b2").forecast(frame["value"], [], cutoff, 14)["point"]
    np.testing.assert_allclose(live["point"], (theta + pooled) / 2)


def test_benchmark_workers_never_load_a_model_and_count_misses() -> None:
    frames = _frames()
    fm = fd.FoundationForecasts("chronos3", frames, {b: META for b in frames}, load=False)
    with pytest.raises(InsufficientHistory, match="not preloaded"):
        fm.points("b0", pd.Timestamp("2024-05-01"))
    assert fm.misses == 1 and fm._predictor is None
