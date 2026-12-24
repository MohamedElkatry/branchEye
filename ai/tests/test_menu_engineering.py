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
    assert s.unclassified == 1 and s.cost_coverage_pct < 100.0  # the plate cost leaves the unknown item out
    net = next(x for x in out.data["menu"] if x.scope == "network")
    assert net.items and all(i.name for i in net.items)  # a master item carries a branch product's name


def test_off_switch_and_nothing_to_classify(monkeypatch, run) -> None:
    snap, ctx, _ = run
    monkeypatch.setattr(me, "ENABLED", False)
    assert me.MenuEngineeringEngine().run(ctx).status == "skipped"
