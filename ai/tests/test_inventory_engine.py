"""Inventory (C-068). SYNTHETIC tenant (tests/synthetic_tenant.py, every table) with controlled counts, orders, lead
times and shelf lives: the mechanics, built against the contract before .NET sends these tables."""

from __future__ import annotations

from dataclasses import replace

import pandas as pd
import pytest

from contracts.planned_results import InventoryResult
from engines.base import EngineOutput, RunContext
from engines.inventory import engine as inv
from engines.inventory.stock import positions
from tests.synthetic_tenant import snapshot as full_snapshot


@pytest.fixture(scope="module")
def base():
    return full_snapshot()


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setenv("BE_INVENTORY", "1")


def _snap(base, counts, purchases=None, lead=None, shelf=None):
    t = dict(base.tables)
    last = pd.Timestamp(base.window[1])
    t["stock-counts"] = pd.DataFrame([
        {"count_date": (last - pd.Timedelta(days=ago)).date().isoformat(), "branch_id": b, "item_id": i,
         "book_qty": q, "counted_qty": q, "unit": "u", "variance_qty": 0.0} for b, i, q, ago in counts
    ])  # fmt: skip
    if purchases is not None:
        t["purchases"] = pd.DataFrame(purchases)
    items = t["items"].copy()
    items["shelf_life_days"] = items["item_id"].map(shelf or {})
    t["items"] = items
    if lead is not None:
        t["suppliers"] = t["suppliers"].assign(lead_time_days=lead)
    return replace(base, tables=t)


def _run(snap, outputs=None):
    ctx = RunContext(run_id="r", snapshot=snap, outputs=outputs or {})
    return ctx, inv.InventoryEngine().run(ctx)


def _item(out, b, i):
    return next(x for x in InventoryResult.model_validate(out.result).items if x.branch_id == b and x.item_id == i)


def test_off_by_default(base, monkeypatch) -> None:
    monkeypatch.delenv("BE_INVENTORY", raising=False)
    assert _run(base)[1].status == "skipped"


def test_on_hand_is_the_count_plus_deliveries_less_usage_since_it(base, on) -> None:
    snap = _snap(base, [("B1", "milk", 100.0, 5)])
    ctx, _ = _run(snap)
    last = pd.Timestamp(snap.window[1])
    u = ctx.marts.item_usage_daily
    used = u[
        (u["branch_id"] == "B1")
        & (u["item_id"] == "milk")
        & (pd.to_datetime(u["business_date"]) > last - pd.Timedelta(days=5))
    ]
    p = snap.tables["purchases"]
    since = last - pd.Timedelta(days=5)
    got = p[(p["branch_id"] == "B1") & (p["item_id"] == "milk") & (pd.to_datetime(p["delivery_date"]) > since)
            & (pd.to_datetime(p["delivery_date"]) <= last)]  # fmt: skip
    w = snap.tables["waste"]
    lost = w[
        (w["branch_id"] == "B1")
        & (w["item_id"] == "milk")
        & (pd.to_datetime(w["waste_date"]) > last - pd.Timedelta(days=5))
    ]
    want = max(0.0, 100.0 + got["qty"].sum() - used["usage_qty"].sum() - lost["qty"].sum())
    row = positions(ctx).set_index(["branch_id", "item_id"]).loc[("B1", "milk")]
    assert row["on_hand"] == pytest.approx(want)


def test_statuses_and_the_suggested_quantity(base, on) -> None:
    snap = _snap(base, [("B1", "milk", 1.0, 0), ("B1", "beans", 3.0, 0), ("B1", "leaves", 500.0, 0)],
                 lead=3, shelf={"leaves": 10})  # fmt: skip
    _, out = _run(snap)
    milk, beans, leaves = (_item(out, "B1", i) for i in ("milk", "beans", "leaves"))
    assert milk.status == "stockout_risk" and milk.days_of_cover < 3 and milk.suggested_qty > 0
    target = milk.daily_demand * (3 + inv.REVIEW_DAYS) + milk.safety_stock
    assert milk.suggested_qty == pytest.approx(target - milk.on_hand, abs=0.1)
    assert beans.status in ("reorder_now", "ok") and beans.reorder_point == pytest.approx(
        beans.daily_demand * 3 + beans.safety_stock, abs=0.01)  # fmt: skip
    assert leaves.status == "over_stock" and leaves.suggested_qty == 0.0
    assert {s.type for s in out.signals} >= {"stockout_risk", "over_ordering"}
    assert "lead_time_assumed" not in milk.params


def test_an_open_order_counts_and_a_never_counted_item_is_unknown(base, on) -> None:
    last = pd.Timestamp(base.window[1])
    due = (last + pd.Timedelta(days=2)).date().isoformat()
    po = [{"po_number": "PO-X", "order_date": last.date().isoformat(), "delivery_date": due,
           "branch_id": "B2", "supplier_id": "S1", "item_id": "milk", "qty": 40.0, "unit": "L", "unit_cost": 4.0,
           "line_total": 160.0, "order_type": None}]  # fmt: skip
    snap = _snap(base, [("B1", "milk", 1.0, 0)], purchases=po)
    _, out = _run(snap)
    b2 = _item(out, "B2", "milk")
    assert b2.status == "no_count" and b2.on_hand is None and b2.on_order == 40.0 and b2.suggested_qty is None


def test_a_missing_lead_time_is_assumed_and_said(base, on) -> None:
    snap = _snap(base, [("B1", "milk", 1.0, 0)])
    t = dict(snap.tables)
    t.pop("suppliers")
    _, out = _run(replace(snap, tables=t))
    milk = _item(out, "B1", "milk")
    assert milk.lead_time_days == inv.DEFAULT_LEAD_DAYS and milk.params["lead_time_assumed"] is True


def test_the_recipe_bom_forecast_demand_is_used_when_it_ran(base, on) -> None:
    snap = _snap(base, [("B1", "milk", 50.0, 0)])
    rb = EngineOutput(data={"item_demand": pd.DataFrame([{"branch_id": "B1", "item_id": "milk", "per_day": 25.0}])})
    _, out = _run(snap, {"recipe_bom": rb})
    milk = _item(out, "B1", "milk")
    assert milk.demand_basis == "forecast" and milk.daily_demand == 25.0 and milk.days_of_cover == 2.0
