"""Every text the five newly built engines can emit renders in English and Arabic from the params they publish."""

from __future__ import annotations

import pytest

from connect.i18n import MESSAGES, render
from tests import test_inventory_engine as ti
from tests import test_labour_engine as tl
from tests import test_recipe_bom_engine as tr
from tests import test_recommendations_engine as tc
from tests.synthetic_tenant import snapshot as full_snapshot


@pytest.fixture
def all_on(monkeypatch):
    for flag in ("BE_INVENTORY", "BE_RECIPE_BOM", "BE_LABOUR", "BE_RECOMMENDATIONS"):
        monkeypatch.setenv(flag, "1")


def _keys_and_params(items: list[dict], title: bool = False) -> list[tuple[str, dict]]:
    out = [(i["text_key"], i.get("params") or {}) for i in items]
    return out + ([(i["title_key"], {}) for i in items] if title else [])


def test_every_emitted_text_renders_in_both_languages(all_on) -> None:
    base = full_snapshot()
    snap = ti._snap(base, [("B1", "milk", 1.0, 0), ("B1", "beans", 3.0, 0), ("B1", "leaves", 500.0, 0)],
                    lead=3, shelf={"leaves": 10})  # fmt: skip
    _, inv = ti._run(snap)
    _, rb = tr._run(snap, tr._forecast(snap))
    _, lab = tl._run(base, tl._fc(base, orders=400.0))
    alerts = {"items": [{**tc._alert("a1", "high", 500.0), "title_key": "alert.title.sales_drop"}]}
    menu = {
        "scopes": [
            {
                "scope": "branch",
                "branch_id": "B1",
                "items": [{"product_id": "P1", "menu_class": "dog"}, {"product_id": "P2", "menu_class": "puzzle"}],
            }
        ]
    }
    recs = tc._run(snap, alerts=alerts, menu_engineering=menu, inventory=inv.result, labour=lab.result)
    pairs = (_keys_and_params(inv.result["items"]) + _keys_and_params(rb.result["items"])
             + _keys_and_params(recs.result["items"], title=True))  # fmt: skip
    statuses = {i["status"] for i in inv.result["items"]} | {i["status"] for i in rb.result["items"]}
    assert {"stockout_risk", "over_stock", "waste_risk"} & statuses  # the test reaches the warning texts
    assert {c["kind"] for c in recs.result["items"]} >= {"alert", "menu", "stock"}
    for key, params in pairs:
        assert key in MESSAGES, key
        for lang in ("en", "ar"):
            assert render(key, params, lang).strip()


def test_no_new_text_is_missing_a_language() -> None:
    new = [k for k in MESSAGES if k.split(".")[0] in ("inventory", "recipe_bom", "rec")]
    assert len(new) >= 20 and all(set(MESSAGES[k]) == {"en", "ar"} for k in new)


def test_a_no_count_item_renders_without_numbers() -> None:
    assert render("inventory.no_count", {"item": "milk"}, "ar").startswith("milk")
