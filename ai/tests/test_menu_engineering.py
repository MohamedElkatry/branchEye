"""Menu engineering (C-044). SYNTHETIC data (multi-POS mock): mechanics only, no real menu."""

from __future__ import annotations

import pandas as pd
import pytest

from connect import i18n
from contracts.results import MenuEngineeringResult
from engines.base import RunContext
from engines.menu_engineering import engine as me
from engines.product_performance.engine import POPULARITY_FACTOR, WINDOW_DAYS
from tests import test_alerts as t


@pytest.fixture(scope="module")
def run():
    snap = t._snap(None)
    ctx = RunContext(run_id="r", snapshot=snap, outputs={})
    return snap, ctx, me.MenuEngineeringEngine().run(ctx)


def _scope(out, branch):
    return next(s for s in out.data["menu"] if s.branch_id == branch)


def test_branch_and_network_scopes_with_the_class_rule(run) -> None:
    snap, ctx, out = run
    res = MenuEngineeringResult.model_validate(out.result)
    assert res.window_days == WINDOW_DAYS and res.popularity_factor == POPULARITY_FACTOR
    assert [s.scope for s in res.scopes] == ["branch", "branch", "branch", "network"]
    for s in res.scopes:
        assert s.active_items == len(s.items) and sum(s.by_class.values()) + s.unclassified == s.active_items
        assert s.underperforming == s.by_class["dog"] and (
            s.scope == "network" or (s.period.end - s.period.start).days < WINDOW_DAYS
        )
        units = sum(i.units for i in s.items)
        assert s.popularity_threshold_pct == pytest.approx(POPULARITY_FACTOR / len(s.items) * 100, abs=0.01)
        for i in s.items:
            popular = i.units / units * 100 >= s.popularity_threshold_pct
            high = i.unit_margin >= s.average_unit_margin
            assert i.menu_class == {(True, True): "star", (True, False): "plowhorse", (False, True): "puzzle",
                                    (False, False): "dog"}[(popular, high)]  # fmt: skip
            assert i.net_price == pytest.approx(i.net_sales / i.units, abs=0.01)
            assert i.unit_margin == pytest.approx(i.net_price - i.unit_cost, abs=0.02)
            assert i18n.render(f"menu_class.{i.menu_class}", {}, "ar") and i18n.render(
                f"menu_class.{i.menu_class}", {}, "en"
            )


def test_figures_match_the_pos_lines_in_the_window(run) -> None:
    snap, ctx, out = run
    s = _scope(out, "fdx:RUH-01")
    p = ctx.marts.product_daily
    p = p[
        (p["branch_id"].astype(str) == "fdx:RUH-01")
        & p["business_date"].between(pd.Timestamp(s.period.start), pd.Timestamp(s.period.end))
    ]
    latte = s.items[[i.product_id for i in s.items].index("fdx:P1")]
    rows = p[p["product_id"].astype(str) == "fdx:P1"]
    assert latte.units == pytest.approx(rows["qty"].sum(), abs=0.1) and latte.net_sales == pytest.approx(
        rows["net_sales"].sum(), abs=0.01
    )
    assert s.plate_cost_pct == pytest.approx(p["cost"].sum() / p["net_sales"].sum() * 100, abs=0.1)
    assert s.highest_margin_item in {i.product_id for i in s.items} and s.cost_coverage_pct == 100.0


def test_an_unknown_cost_is_never_a_class_or_zero(run) -> None:
    snap, ctx, _ = run
    p = ctx.marts.product_daily
    broken = p.assign(
        cost=p["cost"].where(
            ~((p["branch_id"].astype(str) == "fdx:RUH-01") & (p["product_id"].astype(str) == "fdx:P2")), float("nan")
        )
    )
    ctx.marts.__dict__["product_daily"] = broken
    try:
        out = me.MenuEngineeringEngine().run(ctx)
    finally:
        ctx.marts.__dict__["product_daily"] = p
    s = _scope(out, "fdx:RUH-01")
    item = next(i for i in s.items if i.product_id == "fdx:P2")
    assert item.menu_class is None and not item.cost_known and item.unit_cost is None and item.unit_margin is None
    assert item.class_reason == "cost_unknown" and s.cost_coverage_pct < 100.0  # the plate cost leaves it out
    assert s.unclassified >= 1
    net = next(x for x in out.data["menu"] if x.scope == "network")
    assert net.items and all(i.name for i in net.items)  # a master item carries a branch product's name


def test_off_switch_and_nothing_to_classify(monkeypatch, run) -> None:
    snap, ctx, _ = run
    monkeypatch.setattr(me, "ENABLED", False)
    assert me.MenuEngineeringEngine().run(ctx).status == "skipped"


def _with_costs(ctx, branch: str, unknown: set[str] = frozenset(), only_days: dict[str, int] | None = None):
    """Run the engine on the branch's lines with some products' costs removed and some products cut to N days."""
    p = ctx.marts.product_daily
    b, pid = p["branch_id"].astype(str), p["product_id"].astype(str)
    q = p.assign(cost=p["cost"].where(~((b == branch) & pid.isin(unknown)), float("nan")))
    for product, n in (only_days or {}).items():
        mine = (b == branch) & (pid == product)
        keep = sorted(q.loc[mine, "business_date"].unique())[-n:]
        q = q[~mine | q["business_date"].isin(keep)]
    ctx.marts.__dict__["product_daily"] = q
    try:
        return me.MenuEngineeringEngine().run(ctx)
    finally:
        ctx.marts.__dict__["product_daily"] = p


def test_low_cost_coverage_gives_no_class(run) -> None:
    """P1-7 (C-060): under MIN_COST_COVERAGE_PCT of net sales with a known cost, no item gets a class."""
    _, ctx, base = run
    assert not _scope(base, "fdx:RUH-01").classes_withheld and _scope(base, "fdx:RUH-01").by_class  # control
    out = _with_costs(ctx, "fdx:RUH-01", unknown={"fdx:P1", "fdx:P2"})  # P3 alone is the known third of the menu
    s = _scope(out, "fdx:RUH-01")
    assert s.cost_coverage_pct < me.MIN_COST_COVERAGE_PCT and s.classes_withheld
    assert all(i.menu_class is None for i in s.items) and s.unclassified == s.active_items
    assert {i.class_reason for i in s.items} <= {"cost_unknown", "low_cost_coverage"}
    assert any(i.class_reason == "low_cost_coverage" for i in s.items)  # P3's cost is known: the scope is the reason
    assert s.min_cost_coverage_pct == me.MIN_COST_COVERAGE_PCT and s.min_days_sold == me.MIN_DAYS_SOLD


def test_new_item_gets_no_class(run) -> None:
    """P1-7 (C-060): an item that sold on fewer than MIN_DAYS_SOLD days of the window gets no class, never a "dog"."""
    _, ctx, _ = run
    out = _with_costs(ctx, "fdx:RUH-01", only_days={"fdx:P3": 3})
    s = _scope(out, "fdx:RUH-01")
    new = next(i for i in s.items if i.product_id == "fdx:P3")
    assert new.days_sold == 3 and new.menu_class is None and new.class_reason == "new_item"
    assert all(i.menu_class and i.class_reason is None for i in s.items if i is not new)  # the others keep theirs
    assert not s.classes_withheld and s.unclassified == 1
    edge = _scope(_with_costs(ctx, "fdx:RUH-01", only_days={"fdx:P3": me.MIN_DAYS_SOLD}), "fdx:RUH-01")
    assert next(i for i in edge.items if i.product_id == "fdx:P3").menu_class  # exactly the minimum is enough


def test_the_cost_basis_says_recipe_or_todays_master_cost(run) -> None:
    """P2-7 (C-066): a product without a recipe is costed at the product list's current cost, applied to past days:
    the item says so, and the scope says how much of its costed sales that is."""
    from dataclasses import replace

    snap, _, base = run
    s0 = _scope(base, "fdx:RUH-01")
    assert {i.cost_basis for i in s0.items} == {"current_master_cost"} and s0.master_cost_sales_pct == 100.0
    bom = pd.DataFrame([{"product_id": "fdx:P1", "item_id": "milk", "qty_per_unit": 0.2}])
    items = pd.DataFrame([{"item_id": "milk", "base_unit_cost": 3.0}])
    caps = snap.capabilities.model_copy(update={"available": [*snap.capabilities.available, "bom", "inventory"]})
    with_bom = replace(snap, tables={**snap.tables, "bom": bom, "items": items}, capabilities=caps)
    out = me.MenuEngineeringEngine().run(RunContext(run_id="r", snapshot=with_bom, outputs={}))
    s = _scope(out, "fdx:RUH-01")
    basis = {i.product_id: i.cost_basis for i in s.items}
    assert basis["fdx:P1"] == "recipe" and basis["fdx:P2"] == "current_master_cost"
    assert 0 < s.master_cost_sales_pct < 100.0
    latte = next(i for i in s.items if i.product_id == "fdx:P1")
    assert latte.unit_cost == pytest.approx(0.6)  # 0.2 x 3.0: the recipe, not the master cost
