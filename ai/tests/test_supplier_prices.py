"""Supplier price comparison (C-048). SYNTHETIC items, suppliers, prices and purchases on the multi-POS mock."""

from __future__ import annotations

from dataclasses import replace
from datetime import date

import pandas as pd
import pytest

from connect import i18n
from contracts.results import SupplierPricesResult
from engines.base import RunContext
from engines.supplier_prices import engine as sp
from tests import test_alerts as t

END = date(2024, 8, 29)  # the mock's last day


def _snap(prices: list[tuple], purchases: list[tuple] | None = None):
    base = t._snap(None)
    items = pd.DataFrame([
        {"item_id": "milk", "name": "Milk", "category": "dairy", "unit": "L", "base_unit_cost": 5.0},
        {"item_id": "beans", "name": "Beans", "category": "coffee", "unit": "kg", "base_unit_cost": 60.0},
        {"item_id": "cups", "name": "Cups", "category": "pack", "unit": "unit", "base_unit_cost": 0.3},
    ])  # fmt: skip
    sup = pd.DataFrame([{"supplier_id": s, "name": s.upper()} for s in ("a", "b", "c")])
    pr = pd.DataFrame(prices, columns=["item_id", "supplier_id", "effective_from", "unit_cost"])
    pr["effective_from"] = pd.to_datetime(pr["effective_from"])
    tables = {**base.tables, "items": items, "suppliers": sup, "item-prices": pr}
    if purchases is not None:
        pu = pd.DataFrame(purchases, columns=["item_id", "supplier_id", "delivery_date", "qty"])
        pu["delivery_date"] = pd.to_datetime(pu["delivery_date"])
        tables["purchases"] = pu
    caps = base.capabilities.model_copy(update={"available": [*base.capabilities.available, "suppliers", "purchases"]})
    return replace(base, tables=tables, capabilities=caps)


PRICES = [
    ("milk", "a", "2024-01-01", 5.0), ("milk", "a", "2024-06-01", 5.4),  # a rose 8%
    ("milk", "b", "2024-07-01", 5.1), ("milk", "c", "2024-09-15", 3.0),  # c's price starts after the last day
    ("beans", "a", "2024-02-01", 60.0),  # one supplier only
    ("cups", "a", "2024-07-15", 0.30), ("cups", "b", "2024-07-15", 0.30),  # same price
]  # fmt: skip
BOUGHT = [("milk", "a", "2024-08-20", 100.0), ("milk", "b", "2024-08-25", 40.0), ("milk", "a", "2024-07-01", 999.0),
          ("milk", "b", "2024-09-02", 500.0)]  # fmt: skip


def _run(snap):
    out = sp.SupplierPricesEngine().run(RunContext(run_id="r", snapshot=snap, outputs={}))
    return out, {i.item_id: i for i in SupplierPricesResult.model_validate(out.result).items} if out.result else {}


def test_gap_to_the_cheapest_the_price_change_and_no_later_price() -> None:
    out, items = _run(_snap(PRICES, BOUGHT))
    milk = items["milk"]
    assert milk.comparable and milk.cheapest_supplier_id == "b"  # c's cheaper price starts after the last day
    by = {o.supplier_id: o for o in milk.options}
    assert set(by) == {"a", "b"} and by["b"].is_cheapest and by["b"].gap == 0.0
    assert by["a"].unit_cost == 5.4 and by["a"].previous_unit_cost == 5.0 and by["a"].change_pct == 8.0
    assert by["a"].gap == pytest.approx(0.3) and by["a"].gap_pct == pytest.approx(5.9, abs=0.05)
    assert milk.spread == pytest.approx(0.3) and [o.supplier_id for o in milk.options][0] == "b"
    assert [p.effective_from for p in milk.history] == sorted(p.effective_from for p in milk.history)
    assert all(p.effective_from <= END for p in milk.history)


def test_saving_uses_only_purchases_delivered_in_the_window() -> None:
    _, items = _run(_snap(PRICES, BOUGHT))
    milk = items["milk"]
    assert milk.estimated_saving == pytest.approx(
        100.0 * 0.3
    )  # 100 L from a in the window; the July and Sept ones are out
    by = {o.supplier_id: o for o in milk.options}
    assert by["a"].qty_bought == 100.0 and by["b"].qty_bought == 40.0
    assert (
        items["beans"].comparable is False and items["beans"].spread is None and items["beans"].estimated_saving is None
    )
    assert (
        items["cups"].comparable and items["cups"].spread == 0.0 and items["cups"].estimated_saving is None
    )  # none bought: unknown


def test_no_purchase_data_means_unknown_not_zero_and_the_summary_says_so() -> None:
    out, items = _run(_snap(PRICES))
    assert items["milk"].estimated_saving is None and all(o.qty_bought is None for o in items["milk"].options)
    s = SupplierPricesResult.model_validate(out.result).summary
    assert s.items == 3 and s.comparable_items == 2 and s.items_with_cheaper_option == 1
    assert s.estimated_saving is None and s.items_without_purchase_data == 2
    out2, _ = _run(_snap(PRICES, BOUGHT))
    s2 = SupplierPricesResult.model_validate(out2.result).summary
    assert s2.estimated_saving == pytest.approx(30.0) and s2.items_without_purchase_data == 1  # the cups


def test_skips_without_prices_and_when_off(monkeypatch) -> None:
    base = t._snap(None)
    assert sp.SupplierPricesEngine().run(RunContext(run_id="r", snapshot=base, outputs={})).status == "skipped"
    monkeypatch.setattr(sp, "ENABLED", False)
    assert _run(_snap(PRICES))[0].status == "skipped"
    assert i18n.MESSAGES  # texts for this engine live in the summary lines of the assessment
