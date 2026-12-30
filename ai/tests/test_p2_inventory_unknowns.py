"""P2-6 (30 Dec 2026 review): what the inventory engine does not know it says, never a silent zero.
- Safety stock needs the spread of past daily use. Demand from the recipe_bom forecast alone (no usage history) has
  none: safety stock is unknown, flagged, and the reorder point is the lead-time demand only (a lower bound).
- On order needs the purchases table. Without it, on order is unknown and flagged, not 0."""

from __future__ import annotations

from dataclasses import replace

import pandas as pd

from engines.base import EngineOutput
from tests.test_inventory_engine import _item, _run, _snap, base, on  # noqa: F401  (fixtures)


def _forecast_only(snap):
    """milk has no usage history; its demand comes from the forecast."""
    t = dict(snap.tables)
    for name in ("bom", "sales-lines"):
        if name in t and "item_id" in t[name].columns:
            t[name] = t[name][t[name]["item_id"] != "milk"]
    rb = EngineOutput(data={"item_demand": pd.DataFrame([{"branch_id": "B1", "item_id": "milk", "per_day": 25.0}])})
    return replace(snap, tables=t), {"recipe_bom": rb}


def test_forecast_demand_without_usage_history_has_unknown_safety_stock(base, on) -> None:  # noqa: F811
    snap, up = _forecast_only(_snap(base, [("B1", "milk", 50.0, 0)], lead=3))
    milk = _item(_run(snap, up)[1], "B1", "milk")
    assert milk.demand_basis == "forecast"
    assert milk.safety_stock is None and milk.params.get("safety_stock_unknown") is True
    assert milk.reorder_point == 25.0 * 3  # lead-time demand only, said by the flag


def test_usage_history_keeps_a_computed_safety_stock(base, on) -> None:  # noqa: F811
    milk = _item(_run(_snap(base, [("B1", "milk", 100.0, 5)]))[1], "B1", "milk")
    assert milk.safety_stock is not None and "safety_stock_unknown" not in milk.params


def test_without_a_purchases_table_on_order_is_unknown_not_zero(base, on) -> None:  # noqa: F811
    snap = _snap(base, [("B1", "milk", 1.0, 0)])
    snap = replace(snap, tables={k: v for k, v in snap.tables.items() if k != "purchases"})
    milk = _item(_run(snap)[1], "B1", "milk")
    assert milk.on_order is None and milk.params.get("on_order_unknown") is True


def test_with_a_purchases_table_and_no_open_order_on_order_is_zero(base, on) -> None:  # noqa: F811
    milk = _item(_run(_snap(base, [("B1", "milk", 1.0, 0)]))[1], "B1", "milk")
    assert milk.on_order == 0.0 and "on_order_unknown" not in milk.params


# code-review of this change (30 Dec): the unknowns change what is suggested and said, not only a flag
def _no_purchases(snap):
    return replace(snap, tables={k: v for k, v in snap.tables.items() if k != "purchases"})


def test_unknown_on_order_suggests_no_quantity_and_says_check_open_orders(base, on) -> None:  # noqa: F811
    _, out = _run(_no_purchases(_snap(base, [("B1", "milk", 1.0, 0)], lead=3)))
    milk = _item(out, "B1", "milk")
    assert milk.status in ("stockout_risk", "reorder_now")
    assert milk.suggested_qty is None and milk.text_key == "inventory.on_order_unknown"
    (sig,) = [s for s in out.signals if s.scope.item_id == "milk" and s.scope.branch_id == "B1"]
    assert sig.details.get("on_order_unknown") is True and sig.confidence < 0.8


def test_every_return_carries_the_on_order_flag(base, on) -> None:  # noqa: F811
    from contracts.planned_results import InventoryResult

    _, out = _run(_no_purchases(_snap(base, [("B1", "milk", 1.0, 0)])))
    for it in InventoryResult.model_validate(out.result).items:
        assert it.on_order is None and it.params.get("on_order_unknown") is True, it


def test_ok_without_safety_stock_says_no_margin_is_included(base, on) -> None:  # noqa: F811
    snap, up = _forecast_only(_snap(base, [("B1", "milk", 500.0, 0)], lead=3))
    milk = _item(_run(snap, up)[1], "B1", "milk")
    assert milk.status == "ok" and milk.text_key == "inventory.ok_no_safety_stock"


def test_recommendation_cards_carry_the_unknowns_as_caveats() -> None:
    from engines.recommendations.engine import RecommendationsEngine

    doc = {"items": [
        {"branch_id": "B1", "item_id": "milk", "status": "reorder_now", "suggested_qty": 40.0, "days_of_cover": 2.0,
         "params": {"safety_stock_unknown": True}},
        {"branch_id": "B1", "item_id": "beans", "status": "stockout_risk", "suggested_qty": None, "days_of_cover": 1.0,
         "params": {"on_order_unknown": True}},
    ]}  # fmt: skip
    (card,) = RecommendationsEngine._stock(doc)
    assert card.source_ref == "milk"  # beans: no quantity can be suggested while on order is unknown
    assert any("safety stock" in a for a in card.assumptions)


def test_the_new_texts_exist_in_both_languages() -> None:
    from connect.i18n import MESSAGES as TEXTS

    for key in ("inventory.on_order_unknown", "inventory.ok_no_safety_stock"):
        assert set(TEXTS[key]) == {"en", "ar"} and all(TEXTS[key].values())
