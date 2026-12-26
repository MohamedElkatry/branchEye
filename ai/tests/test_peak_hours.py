"""Peak hours (C-047). SYNTHETIC data (multi-POS mock + a labour table built from it): mechanics only."""

from __future__ import annotations

import math
from dataclasses import replace

import pandas as pd
import pytest

from connect import i18n
from contracts.results import PeakHoursResult
from engines.base import RunContext
from engines.peak_hours import engine as ph
from tests import test_alerts as t


@pytest.fixture(scope="module")
def snap():
    return t._snap(None, days=60)


def _run(snap, **tables) -> tuple[RunContext, ph.EngineOutput]:
    ctx = RunContext(run_id="r", snapshot=snap, outputs={})
    return ctx, ph.PeakHoursEngine().run(ctx)


def _with_labour(snap, staff_at_peak: int):
    ctx = RunContext(run_id="r", snapshot=snap, outputs={})
    h = ctx.marts.branch_hourly
    peak = int(h.groupby("hour")["orders"].sum().idxmax())
    lab = h[["business_date", "branch_id", "hour"]].assign(
        staff_on_shift=lambda d: [staff_at_peak if x == peak else 2 for x in d["hour"]],
        labour_hours=lambda d: [float(staff_at_peak if x == peak else 2) for x in d["hour"]],
    )
    caps = snap.capabilities.model_copy(update={"available": [*snap.capabilities.available, "labour_hours"]})
    return replace(snap, tables={**snap.tables, "labour-hours": lab}, capabilities=caps), peak


def test_busy_hours_per_branch_and_network(snap) -> None:
    ctx, out = _run(snap)
    res = PeakHoursResult.model_validate(out.result)
    assert [s.scope for s in res.scopes] == ["branch"] * 3 + ["network"]
    h = ctx.marts.branch_hourly
    s = next(x for x in res.scopes if x.branch_id == "fdx:RUH-01")
    assert s.status == "available" and s.trading_days == ph.WINDOW_DAYS
    mine = h[
        (h["branch_id"].astype(str) == "fdx:RUH-01")
        & h["business_date"].between(pd.Timestamp(s.period.start), pd.Timestamp(s.period.end))
    ]
    by_hour = mine.groupby("hour")["orders"].sum()
    assert s.busiest_hour == int(by_hour.idxmax()) and s.busiest_hour_share_pct == round(
        by_hour.max() / by_hour.sum() * 100, 1
    )
    assert max(c.intensity_pct for c in s.heatmap) == 100.0 and all(0 <= c.dow <= 6 for c in s.heatmap)
    bar = next(b for b in s.hours if b.hour == s.busiest_hour)
    assert (
        bar.orders_per_day == pytest.approx(by_hour.max() / s.trading_days, abs=0.01)
        and bar.previous_orders_per_day is not None
    )
    assert s.avg_orders_per_hour == pytest.approx(by_hour.sum() / s.trading_days / (by_hour > 0).sum(), abs=0.1)
    net = res.scopes[-1]
    assert net.status == "available" and net.branch_id is None


def test_no_staffing_data_is_said_not_invented(snap) -> None:
    _, out = _run(snap)
    for s in PeakHoursResult.model_validate(out.result).scopes:
        assert s.staffing is not None and s.staffing.status == "no_labour_data" and s.staffing.add_staff is None
        assert i18n.render(s.staffing.text_key, s.staffing.params, "ar")


@pytest.mark.parametrize("staff", [1, 9])
def test_staffing_suggestion_from_the_branchs_own_productivity(snap, staff) -> None:
    withlab, peak = _with_labour(snap, staff)
    ctx, out = _run(withlab)
    s = next(x for x in PeakHoursResult.model_validate(out.result).scopes if x.branch_id == "fdx:RUH-01").staffing
    assert s is not None and s.status == "suggested" and s.peak_hour == peak and s.staff_on_shift == staff
    assert s.staff_needed == math.ceil(s.orders_at_peak / s.orders_per_staff_hour)
    assert s.add_staff == max(0, s.staff_needed - staff)
    assert s.text_key == ("peak.staffing.add" if s.add_staff else "peak.staffing.ok")
    for lang in ("en", "ar"):
        assert i18n.render(s.text_key, s.params, lang)


def test_a_short_history_and_the_switch(snap, monkeypatch) -> None:
    short = t._snap(None, days=8)
    s = PeakHoursResult.model_validate(_run(short)[1].result).scopes[0]
    assert s.status == "not_enough_data" and s.heatmap == [] and s.busiest_hour is None
    monkeypatch.setattr(ph, "ENABLED", False)
    assert _run(snap)[1].status == "skipped"


def test_a_short_previous_period_is_no_comparison(snap) -> None:
    short = t._snap(None, days=ph.WINDOW_DAYS + 5)
    s = PeakHoursResult.model_validate(_run(short)[1].result).scopes[0]
    assert s.status == "available" and s.previous_period is None and s.avg_orders_per_hour_vs_previous_pct is None
    assert all(b.previous_orders_per_day is None for b in s.hours)


def test_too_few_labour_days_give_no_staffing_suggestion(snap) -> None:
    """P1-8 (C-061): labour data on fewer than MIN_LABOUR_DAYS days of the window is no baseline for a suggestion."""
    withlab, _ = _with_labour(snap, 9)
    lab = withlab.tables["labour-hours"]
    last = sorted(lab["business_date"].unique())[-(ph.MIN_LABOUR_DAYS - 1) :]  # one day short of the minimum
    few = replace(withlab, tables={**withlab.tables, "labour-hours": lab[lab["business_date"].isin(last)]})
    for scope in PeakHoursResult.model_validate(_run(few)[1].result).scopes:
        st = scope.staffing
        assert st is not None and st.status == "no_labour_data" and st.add_staff is None and st.staff_needed is None
        if scope.branch_id:
            assert 0 < st.labour_days < ph.MIN_LABOUR_DAYS and st.min_labour_days == ph.MIN_LABOUR_DAYS
    enough = lab[lab["business_date"].isin(sorted(lab["business_date"].unique())[-ph.MIN_LABOUR_DAYS :])]
    ok = replace(withlab, tables={**withlab.tables, "labour-hours": enough})
    s = next(x for x in PeakHoursResult.model_validate(_run(ok)[1].result).scopes if x.branch_id == "fdx:RUH-01")
    assert s.staffing is not None and s.staffing.status == "suggested" and s.staffing.labour_days >= ph.MIN_LABOUR_DAYS
