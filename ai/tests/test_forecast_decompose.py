"""Step 5a: the net_sales candidate orders x AOV (engines/forecast/decompose.py).

Data here is SYNTHETIC: it checks the mechanics (point in time, unknown AOV, the switch), not accuracy."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from engines.forecast import decompose as dc
from engines.forecast import pooled as pl
from engines.forecast.backtest import plan_origins, run_backtest
from engines.forecast.baselines import InsufficientHistory
from engines.forecast.closures import BranchMeta
from engines.forecast.models import CANDIDATES
from engines.forecast.selection import select_model
from tests.test_forecast_pooled import WEEKLY, _frame

pytest.importorskip("lightgbm")

META = BranchMeta()
AOV = np.array([20.0, 20.0, 20.0, 21.0, 25.0, 24.0, 19.0])  # by weekday


def _pool(n: int = 5, end: str = "2024-06-30") -> tuple[dc.OrdersTimesAOV, dict, dict]:
    days = pd.date_range("2023-01-01", end, freq="D")
    rng = np.random.default_rng(2)
    orders, sales = {}, {}
    for i in range(n):
        o = pd.Series(np.round(WEEKLY[days.day_of_week] * (60 + 8 * i) * rng.normal(1, 0.03, len(days))), index=days)
        orders[f"b{i}"] = _frame(o)
        sales[f"b{i}"] = _frame(o * AOV[days.day_of_week])
    return dc.OrdersTimesAOV(orders, sales, {b: META for b in orders}), orders, sales


def test_off_by_default_and_in_the_config_hash() -> None:
    assert dc.enabled({}) is False and dc.enabled({"BE_FORECAST_ORDERS_AOV": "1"}) is True
    assert dc.config() is False  # off: nothing of it changes the engine's config hash
    from engines.forecast.versioning import config

    assert config()["orders_aov"] is False


def test_config_records_the_orders_model_even_with_the_pooled_model_off(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(dc, "ENABLED", True)
    monkeypatch.setattr(pl, "ENABLED", False)
    cfg = dc.config()
    assert isinstance(cfg, dict) and cfg["orders_model"] == pl.settings()


def test_forecast_is_orders_times_weekday_aov() -> None:
    pool, orders, sales = _pool()
    origin = pd.Timestamp("2024-05-01")
    model = pool.model_for("b1")
    assert model.name == dc.NAME and model.kind == "candidate"
    out = model.forecast(sales["b1"]["value"], [], origin, 14)
    expected = pool.points("b1", origin) * AOV[out.index.day_of_week]
    np.testing.assert_allclose(out["point"].to_numpy(), expected, rtol=1e-9)
    actual = sales["b1"]["value"].reindex(out.index)
    assert float(((out["point"] - actual).abs() / actual).mean()) < 0.1


def test_aov_after_the_origin_is_invisible_and_until_guards() -> None:
    pool, orders, sales = _pool()
    origin = pd.Timestamp("2024-04-01")
    before = pool.model_for("b2").forecast(sales["b2"]["value"], [], origin, 14)
    later = {b: f.copy() for b, f in sales.items()}
    later["b2"].loc[origin + pd.Timedelta(days=1) :, "value"] *= 3  # AOV triples after the origin
    again = dc.OrdersTimesAOV(orders, later, pool.metas).model_for("b2").forecast(later["b2"]["value"], [], origin, 14)
    pd.testing.assert_frame_equal(before, again)
    with pytest.raises(AssertionError, match="past the allowed origin"):
        pool.model_for("b2", until=origin).forecast(sales["b2"]["value"], [], origin + pd.Timedelta(days=7), 14)


def test_zero_order_days_leave_aov_unknown_never_infinite() -> None:
    """A day with 0 orders has no AOV (rule 6: unknown, not 0 and not inf); the other weeks carry the weekday."""
    pool, orders, sales = _pool()
    o, s = orders["b0"].copy(), sales["b0"].copy()
    zero = pd.Timestamp("2024-04-26")  # a Friday, one of the last 4 before the origin
    o.loc[zero, "value"], s.loc[zero, "value"] = 0.0, 50.0  # money without an order: AOV undefined
    pool.frames["b0"], pool.sales["b0"] = o, s
    origin = pd.Timestamp("2024-05-01")
    out = pool.model_for("b0").forecast(s["value"], [], origin, 14)
    assert np.isfinite(out["point"]).all()
    assert dc.aov_history(pool.frames["b0"], s, META, origin).get(zero) is None


def test_branch_without_orders_is_skipped_not_failed() -> None:
    pool, _, sales = _pool()
    pool.sales["new"] = sales["b0"]  # sales but no orders for this branch
    with pytest.raises(InsufficientHistory, match=dc.NAME):
        pool.model_for("new").forecast(sales["b0"]["value"], [], pd.Timestamp("2024-05-01"), 14)


def test_candidate_goes_through_the_same_backtest_and_gate() -> None:
    pool, _, sales = _pool()
    frame = sales["b3"]
    plan = plan_origins(frame.index.min(), pd.Timestamp("2024-06-30"))
    assert plan is not None
    models = (CANDIDATES["seasonal_naive"], CANDIDATES["weekday_mean_4w"], pool.model_for("b3"))
    errors = run_backtest(frame, META, models, plan)
    sel = select_model(errors, {m.name: m.kind for m in models})
    assert any(c.method == dc.NAME and c.eligible for c in sel.candidates)


def test_engine_runs_the_candidate_on_the_demo_chain(snapshot, monkeypatch: pytest.MonkeyPatch) -> None:
    from contracts.results import ForecastResult
    from engines.base import RunContext
    from engines.forecast.engine import ForecastEngine

    monkeypatch.setattr(ForecastEngine, "use_orders_aov", True)
    monkeypatch.setattr(dc, "ENABLED", True)  # the config hash reads the same switch
    out = ForecastEngine().run(RunContext(run_id="r", snapshot=snapshot, outputs={}))
    res = ForecastResult.model_validate(out.result)
    scored = [b for b in res.branches if b.status == "forecast"]
    assert scored and all(dc.NAME in {bt.method for bt in b.backtests} for b in scored)
