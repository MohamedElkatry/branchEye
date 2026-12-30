"""Labour (C-070). SYNTHETIC tenant (2 staff every trading hour) and a fixed forecast: staff needed per hour from the
branch's own productivity and hourly shape, against its usual staffing."""

from __future__ import annotations

import math
from dataclasses import replace

import pandas as pd
import pytest

from contracts.planned_results import LabourResult
from engines.base import EngineOutput, RunContext
from engines.labour import engine as lab
from tests.synthetic_tenant import snapshot as full_snapshot


@pytest.fixture(scope="module")
def base():
    return full_snapshot()


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setenv("BE_LABOUR", "1")


def _fc(snap, sales: float = 3000.0, orders: float | None = None) -> EngineOutput:
    last = pd.Timestamp(snap.window[1])
    days = [(last + pd.Timedelta(days=k), k) for k in range(1, 15)]
    daily = pd.DataFrame([{"branch_id": b, "date": d, "point": sales, "horizon_days": k} for b in ("B1", "B2")
                          for d, k in days])  # fmt: skip
    extra = []
    if orders is not None:
        pts = [{"branch_id": "B1", "date": d.date().isoformat(), "point": orders, "horizon_days": k} for d, k in days]
        extra = [("forecasts", {"target": "orders", "points": pts})]
    return EngineOutput(data={"daily": daily}, result={"x": 1}, extra_results=extra)


def _run(snap, fc):
    ctx = RunContext(run_id="r", snapshot=snap, outputs={"forecast": fc})
    return ctx, lab.LabourEngine().run(ctx)


def test_off_by_default(base, monkeypatch) -> None:
    monkeypatch.delenv("BE_LABOUR", raising=False)
    assert _run(base, _fc(base))[1].status == "skipped"


def test_staff_needed_follows_the_orders_forecast_and_the_hourly_shape(base, on) -> None:
    ctx, out = _run(base, _fc(base, orders=200.0))
    res = LabourResult.model_validate(out.result)
    b1 = next(b for b in res.branches if b.branch_id == "B1")
    assert b1.status == "available" and b1.orders_basis == "orders_forecast" and len(b1.days) == lab.HORIZON_DAYS
    h = ctx.marts.branch_hourly
    h = h[h["branch_id"].astype(str) == "B1"]
    rate = (h["orders"] / h["labour_hours"]).replace([float("inf")], float("nan")).dropna()
    assert b1.orders_per_staff_hour == pytest.approx(rate[rate > 0].quantile(0.75), abs=0.01)
    day = b1.days[0]
    assert day.expected_orders == 200.0
    assert sum(x.expected_orders for x in day.hours) == pytest.approx(200.0, abs=0.5)  # the shape sums to the day
    for x in day.hours:
        assert (
            x.staff_needed == math.ceil(x.expected_orders / b1.orders_per_staff_hour - 1e-9) or x.expected_orders == 0
        )
        assert x.staff_typical == 2.0 and x.gap == pytest.approx(2.0 - x.staff_needed)
    assert day.understaffed_hours == sum(1 for x in day.hours if x.gap <= -lab.UNDER_GAP)


def test_without_the_orders_target_sales_over_order_value_is_used_and_said(base, on) -> None:
    _, out = _run(base, _fc(base))
    b2 = next(b for b in LabourResult.model_validate(out.result).branches if b.branch_id == "B2")
    assert b2.status == "available" and b2.orders_basis == "sales_over_aov" and b2.days[0].expected_orders > 0


def test_too_few_labour_days_say_no_labour_data(base, on) -> None:
    t = dict(base.tables)
    lh = t["labour-hours"]
    t["labour-hours"] = lh[pd.to_datetime(lh["business_date"]) > pd.Timestamp(base.window[1]) - pd.Timedelta(days=5)]
    _, out = _run(replace(base, tables=t), _fc(base))
    res = LabourResult.model_validate(out.result)
    assert {b.status for b in res.branches} == {"no_labour_data"} and all(b.days == [] for b in res.branches)


def test_no_forecast_says_so(base, on) -> None:
    _, out = _run(base, EngineOutput(data={}, result={"x": 1}))
    assert {b.status for b in LabourResult.model_validate(out.result).branches} == {"no_forecast"}
