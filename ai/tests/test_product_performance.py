"""Product performance (M3 insights): products declining (last 4 weeks vs the 4 before) and the menu class
(Kasavana-Smith). SYNTHETIC data (the multi-POS mock over 26 weeks, one planted decline): mechanics only."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from contracts.data import Capabilities
from data.quality import run_quality
from data.snapshot import Snapshot
from engines.anomaly import engine as anomaly_engine
from engines.base import RunContext
from engines.product_performance import engine as pp
from mock_dotnet import multi_pos

DAYS = 26 * 7


def _snapshot(
    decline: tuple[str, str, float] | None = None,
    launch: str | None = None,
    branch_drop: tuple[str, float] | None = None,
) -> Snapshot:
    tables = {k: (v.copy() if v is not None else v) for k, v in multi_pos.load_tables(DAYS).items()}
    s = tables["sales-lines"]
    end = pd.to_datetime(s["business_date"]).max()
    if decline:  # keep only `share` of one product's lines at one branch in the last 4 weeks
        branch, product, share = decline
        recent = (s["branch_id"] == branch) & (s["product_id"] == product)
        recent &= pd.to_datetime(s["business_date"]) > end - pd.Timedelta(days=28)
        rng = np.random.default_rng(3)
        s = s[~(recent & (rng.random(len(s)) > share))]
    if branch_drop:  # keep only `share` of EVERY line at one branch in the last 4 weeks (Ramadan, summer)
        branch, share = branch_drop
        recent = (s["branch_id"] == branch) & (pd.to_datetime(s["business_date"]) > end - pd.Timedelta(days=28))
        rng = np.random.default_rng(5)
        s = s[~(recent & (rng.random(len(s)) > share))]
    if launch:  # a product that only started selling 3 weeks ago: too new to compare
        s = s[~((s["product_id"] == launch) & (pd.to_datetime(s["business_date"]) < end - pd.Timedelta(days=20)))]
    tables["sales-lines"] = s
    caps = Capabilities(**multi_pos.capabilities(DAYS))
    return Snapshot(snapshot_id="t", capabilities=caps, tables=tables, quality=run_quality(tables, caps))


def _run(snap: Snapshot):
    return pp.ProductPerformanceEngine().run(RunContext(run_id="r", snapshot=snap, outputs={}))


def test_menu_classes_follow_kasavana_smith() -> None:
    # 5 products: mix share threshold 0.7 x 1/5 = 14%; margin threshold = the qty-weighted average unit margin
    # of the products with a known cost (4.3 here); a product with an unknown cost has no class
    frame = pd.DataFrame(
        {
            "product_id": ["star", "plow", "puzzle", "dog", "unknown"],
            "qty": [400.0, 400.0, 100.0, 100.0, 50.0],
            "net_sales": [4000.0, 2400.0, 1200.0, 500.0, 500.0],
            "cost": [1600.0, 1600.0, 300.0, 300.0, np.nan],
        }
    )
    classes = pp.menu_classes(frame)
    assert classes.to_dict() == {"star": "star", "plow": "plowhorse", "puzzle": "puzzle", "dog": "dog", "unknown": None}


def test_a_planted_decline_is_the_only_one_found() -> None:
    out = _run(_snapshot(decline=("fdx:RUH-01", "fdx:P2", 0.4)))
    assert out.status == "completed" and out.result is None  # signals only: no new .NET result shape
    declines = [s for s in out.signals if s.type == "product_decline"]
    assert [(s.scope.branch_id, s.scope.product_id) for s in declines] == [("fdx:RUH-01", "fdx:P2")]
    d = declines[0]
    assert d.metric == "qty" and d.observed < d.expected and d.details["pct_change"] <= -pp.DECLINE_PCT
    assert (d.period.end - d.period.start).days == pp.WINDOW_DAYS - 1
    assert "menu_class" in d.details
    assert d.details["ramadan_shift"] is None  # late summer: no Ramadan in either window
    assert d.details["net_sales_now"] > 0 and d.details["qty_before"] >= pp.MIN_PRIOR_QTY


def test_a_decline_out_of_ramadan_is_flagged_with_its_direction(monkeypatch) -> None:
    # 60 days from 1 Mar 2024 (Saudi Ramadan 1445: 11 Mar - 9 Apr): earlier window 5 Mar - 1 Apr holds 22 Ramadan
    # days, the last one (2 - 29 Apr) 8
    monkeypatch.setitem(globals(), "DAYS", 60)
    out = _run(_snapshot(decline=("fdx:RUH-01", "fdx:P2", 0.4)))
    (d,) = [s for s in out.signals if s.type == "product_decline" and s.scope.product_id == "fdx:P2"]
    assert d.details["ramadan_shift"] == "out_of"


def test_a_decline_into_ramadan_is_flagged_with_its_direction(monkeypatch) -> None:
    snap = _snapshot(decline=("fdx:RUH-01", "fdx:P2", 0.4))
    end = pd.to_datetime(snap.tables["sales-lines"]["business_date"]).max()
    fasting = set(pd.date_range(end - pd.Timedelta(days=20), end))  # a calendar whose Ramadan is the last 3 weeks
    monkeypatch.setattr(anomaly_engine, "calendar_info", lambda *_a, **_k: (set(), fasting))
    (d,) = [s for s in _run(snap).signals if s.type == "product_decline" and s.scope.product_id == "fdx:P2"]
    assert d.details["ramadan_shift"] == "into"


def test_a_broken_calendar_is_a_warning_not_a_failure(monkeypatch) -> None:
    def boom(*_a, **_k):
        raise ValueError("bad table")

    monkeypatch.setattr(anomaly_engine, "calendar_info", boom)
    out = _run(_snapshot(decline=("fdx:RUH-01", "fdx:P2", 0.4)))
    assert out.status == "completed" and any("no calendar" in w for w in out.warnings)


def test_no_decline_without_one() -> None:
    out = _run(_snapshot())
    assert [s for s in out.signals if s.type == "product_decline"] == []


def test_a_product_too_new_to_compare_is_left_out() -> None:
    out = _run(_snapshot(launch="fdx:P3"))
    assert not [s for s in out.signals if s.scope.product_id == "fdx:P3"]


def test_the_menu_class_change_is_a_signal() -> None:
    # P2 at RUH falls hard: from popular to below the popularity threshold
    out = _run(_snapshot(decline=("fdx:RUH-01", "fdx:P2", 0.1)))
    change = [s for s in out.signals if s.type == "product_class_change" and s.scope.product_id == "fdx:P2"]
    assert change and change[0].details["from"] != change[0].details["to"]


@pytest.mark.parametrize("flag", [False])
def test_the_switch_turns_the_engine_off(monkeypatch, flag) -> None:
    monkeypatch.setattr(pp, "ENABLED", flag)
    out = _run(_snapshot())
    assert out.status == "skipped" and "BE_INSIGHTS_PRODUCTS" in out.warnings[0]


def test_a_branch_wide_drop_is_not_a_product_decline() -> None:
    """Every product at the branch falls with it (about -38%, past the -30% bar): the branch fell, not a product."""
    out = _run(_snapshot(branch_drop=("fdx:RUH-01", 0.62)))
    assert [s for s in out.signals if s.type == "product_decline"] == []


def test_one_product_down_40_pct_in_a_flat_branch_is_a_decline() -> None:
    out = _run(_snapshot(decline=("fdx:RUH-01", "fdx:P2", 0.6)))
    (d,) = [s for s in out.signals if s.type == "product_decline"]
    assert d.scope.product_id == "fdx:P2" and d.details["pct_change"] <= -pp.DECLINE_PCT
    assert d.details["pct_change"] - d.details["branch_pct_change"] <= -pp.RELATIVE_POINTS
    assert d.details["share_now"] < d.details["share_before"]
