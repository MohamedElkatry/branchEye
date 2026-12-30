"""Recipe / BOM (C-069). SYNTHETIC tenant and a fixed forecast: item demand = recipe use per unit of net sales over the
window x the forecast's net sales; waste risk for short shelf-life stock."""

from __future__ import annotations

from dataclasses import replace

import pandas as pd
import pytest

from contracts.planned_results import RecipeBomResult
from engines.base import EngineOutput, RunContext
from engines.recipe_bom import engine as rb
from tests.synthetic_tenant import snapshot as full_snapshot


@pytest.fixture(scope="module")
def base():
    return full_snapshot()


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setenv("BE_RECIPE_BOM", "1")


def _forecast(snap, per_day: float = 1000.0) -> EngineOutput:
    last = pd.Timestamp(snap.window[1])
    rows = [{"branch_id": b, "date": last + pd.Timedelta(days=h), "point": per_day, "horizon_days": h,
             "target": "net_sales"}
            for b in ("B1", "B2") for h in range(1, 15)]  # fmt: skip
    return EngineOutput(data={"daily": pd.DataFrame(rows)}, result={"x": 1})


def _run(snap, fc=None):
    ctx = RunContext(run_id="r", snapshot=snap, outputs={} if fc is None else {"forecast": fc})
    return ctx, rb.RecipeBomEngine().run(ctx)


def test_off_by_default_and_skipped_without_a_forecast(base, monkeypatch) -> None:
    monkeypatch.delenv("BE_RECIPE_BOM", raising=False)
    assert _run(base, _forecast(base))[1].status == "skipped"
    monkeypatch.setenv("BE_RECIPE_BOM", "1")
    _, out = _run(base)
    assert out.status == "skipped" and "forecast" in out.warnings[0]


def test_item_demand_is_the_window_intensity_times_the_forecast(base, on) -> None:
    ctx, out = _run(base, _forecast(base, 1000.0))
    res = RecipeBomResult.model_validate(out.result)
    assert res.horizon_days == rb.HORIZON_DAYS
    d = ctx.marts.branch_daily
    window = sorted(d["business_date"].unique())[-rb.WINDOW_DAYS :]
    sales = d[(d["branch_id"].astype(str) == "B1") & d["business_date"].isin(window)]["net_sales"].sum()
    u = ctx.marts.item_usage_daily
    use = u[(u["branch_id"] == "B1") & (u["item_id"] == "milk") & pd.to_datetime(u["business_date"]).isin(window)][
        "usage_qty"
    ].sum()
    milk = next(i for i in res.items if i.branch_id == "B1" and i.item_id == "milk")
    assert milk.expected_qty == pytest.approx(use / sales * 1000.0 * rb.HORIZON_DAYS, rel=1e-3)
    assert milk.per_day == pytest.approx(milk.expected_qty / rb.HORIZON_DAYS, rel=1e-3)
    assert milk.basis == "sales_intensity" and milk.unit_cost is not None
    assert milk.expected_cost == pytest.approx(milk.unit_cost * milk.expected_qty, rel=1e-2)
    assert set(out.data["item_demand"].columns) >= {"branch_id", "item_id", "per_day"}


def test_products_without_a_recipe_are_reported_not_exploded(base, on) -> None:
    ctx, out = _run(base, _forecast(base))
    res = RecipeBomResult.model_validate(out.result)
    s = ctx.marts.sales
    window = sorted(ctx.marts.branch_daily["business_date"].unique())[-rb.WINDOW_DAYS :]
    s = s[s["business_date"].isin(window)]
    uncovered = s[~s["product_id"].astype(str).isin(ctx.marts.recipe_products)]["net_amount"].sum()
    assert res.products_without_recipe_pct == pytest.approx(uncovered / s["net_amount"].sum() * 100, abs=0.1)
    assert res.products_without_recipe_pct > 0  # the synthetic cookie has no recipe


def test_short_shelf_life_stock_above_the_forecast_use_is_a_waste_risk(base, on) -> None:
    last = pd.Timestamp(base.window[1]).date().isoformat()
    t = dict(base.tables)
    t["stock-counts"] = pd.DataFrame([{"count_date": last, "branch_id": "B1", "item_id": "milk", "book_qty": 900.0,
                                       "counted_qty": 900.0, "unit": "L", "variance_qty": 0.0}])  # fmt: skip
    t["items"] = t["items"].assign(shelf_life_days=t["items"]["item_id"].map({"milk": 3}))
    _, out = _run(replace(base, tables=t), _forecast(base))
    items = {(i.branch_id, i.item_id): i for i in RecipeBomResult.model_validate(out.result).items}
    milk = items[("B1", "milk")]
    assert milk.status == "waste_risk" and milk.waste_risk_qty == pytest.approx(900.0 - milk.per_day * 3, abs=0.01)
    assert items[("B1", "beans")].status == "no_shelf_life" and items[("B1", "beans")].waste_risk_qty is None
    assert items[("B2", "milk")].status == "ok"  # no count at B2: no waste is claimed
