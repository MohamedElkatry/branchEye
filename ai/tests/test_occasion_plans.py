"""Occasion planning (C-046). SYNTHETIC data; the calendar tables give the dates for any year."""

from __future__ import annotations

from datetime import date, timedelta

import pandas as pd
import pytest

from connect import i18n
from contracts.results import OccasionPlansResult
from data import occasions as occ
from data.snapshot import Snapshot
from engines.base import EngineOutput, RunContext
from engines.occasion_plans import engine as op
from tests import test_alerts as t


@pytest.fixture(scope="module")
def snap() -> Snapshot:
    return t._snap(None, days=120)


def _run(snap, screen: EngineOutput | None = None, window_end: date | None = None) -> EngineOutput:
    outputs = {} if screen is None else {"forecast_screen": screen}
    return op.OccasionPlanEngine().run(RunContext(run_id="r", snapshot=snap, outputs=outputs))


def test_plans_for_the_occasions_coming_up_are_expected_or_confirmed(snap, monkeypatch) -> None:
    last = snap.window[1]
    frame = occ.occasion_frame(last - timedelta(days=100), last + timedelta(days=60), "SA", last)
    out = _run(snap)
    res = OccasionPlansResult.model_validate(out.result)
    assert res.label == "expected" and res.lookahead_days == op.LOOKAHEAD_DAYS
    spans = {(s.key, s.start) for s in occ.spans(frame) if s.end > last and s.start <= last + timedelta(days=60)}
    saudi = {(i.occasion, i.start) for i in res.items if i.branch_id.startswith("fdx:")}
    assert saudi <= spans
    for i in res.items:
        assert i.status in ("expected", "confirmed") and i.days_until == (i.start - last).days
        assert i.hints, "every plan says something, or says there is no history"
        for h in i.hints:
            for lang in ("en", "ar"):
                assert i18n.render(h.text_key, h.params, lang)


def _next_year_span(snap, key: str) -> tuple[occ.Span, occ.Span]:
    """(the span a year after the snapshot, the span inside the snapshot) for one occasion key."""
    first, last = snap.window
    frame = occ.occasion_frame(first, last + timedelta(days=420), "SA", last)
    spans = [s for s in occ.spans(frame) if s.key == key]
    past = next(s for s in spans if s.end <= last and s.start > first)
    return next(s for s in spans if s.start > last), past


def test_last_time_is_measured_from_final_days_before_the_snapshot_end(snap) -> None:
    ctx = RunContext(run_id="r", snapshot=snap, outputs={})
    nxt, past = _next_year_span(snap, "eid_adha")  # the mock covers the previous Eid al-Adha
    frame = occ.occasion_frame(snap.window[0], snap.window[1] + timedelta(days=60), "SA", snap.window[1])
    plan = op.OccasionPlanEngine()._plan(ctx, "fdx:RUH-01", nxt, past, frame, None, snap.window[1])
    lt = plan.last_time
    assert lt is not None and (lt.start, lt.end) == (past.start, past.end) and lt.baseline_days >= op.MIN_BASELINE_DAYS
    d = ctx.marts.branch_daily
    d = d[(d["branch_id"].astype(str) == "fdx:RUH-01") & ~d["is_missing_day"] & d["is_final"]]
    on = d[d["business_date"].between(pd.Timestamp(past.start), pd.Timestamp(past.end))]
    busy = frame[list(occ.OCCASIONS)].any(axis=1)  # a baseline day is one without any occasion
    before = d[
        d["business_date"].between(
            pd.Timestamp(past.start) - pd.Timedelta(days=28), pd.Timestamp(past.start) - pd.Timedelta(days=1)
        )
    ]
    before = before[~before["business_date"].map(lambda x: bool(busy.get(x, False)))]
    assert lt.days_compared == len(on) and lt.baseline_days == len(before)
    assert lt.sales_change_pct == round(
        (on["net_sales"].mean() - before["net_sales"].mean()) / before["net_sales"].mean() * 100, 1
    )
    assert lt.orders_change_pct == round(
        (on["orders"].mean() - before["orders"].mean()) / before["orders"].mean() * 100, 1
    )
    assert plan.forecast is None and plan.status == "expected" and plan.days_until > 300
    assert all(h.text_key.startswith("occasion.hint.") for h in plan.hints)


def test_forecast_change_uses_only_the_served_days_and_hints_follow_the_numbers() -> None:
    days = [
        {"date": f"2031-03-{d:02d}", "net_sales": 1000.0, "orders": 20.0, "tags": [], "day_status": "expected_open"}
        for d in range(1, 8)
    ]
    days += [{"date": f"2031-03-{d:02d}", "net_sales": 1500.0, "orders": 30.0, "tags": ["ramadan"],
              "day_status": "expected_open"} for d in range(8, 11)]  # fmt: skip
    span = occ.Span("ramadan", date(2031, 3, 8), date(2031, 4, 6), False)
    fc = op.OccasionPlanEngine._forecast({"days": days}, span)
    assert fc is not None and fc.days == 3 and fc.sales_change_pct == 50.0 and fc.orders_change_pct == 50.0
    kinds = [h.kind for h in op.OccasionPlanEngine._hints(fc, None, 21, 20)]
    assert kinds == ["staff_up", "peak_shift", "stock_up"]
    flat = op.OccasionForecast(days=2, sales_change_pct=3.0, orders_change_pct=-2.0)
    assert op.OccasionPlanEngine._hints(flat, None, None, None) == []  # small changes: no hint
    assert [h.kind for h in op.OccasionPlanEngine._hints(None, None, None, None)] == ["no_history"]
    low = op.OccasionForecast(days=2, sales_change_pct=-20.0, orders_change_pct=-25.0)
    assert [h.kind for h in op.OccasionPlanEngine._hints(low, None, None, None)] == ["staff_down", "stock_down"]
    partial = [{**d, "orders": None} for d in days]  # a partial average is never shown
    assert op.OccasionPlanEngine._forecast({"days": partial}, span).orders_change_pct is None
    assert (
        op.OccasionPlanEngine._forecast(None, span) is None
        and op.OccasionPlanEngine._forecast({"days": days[:7]}, span) is None
    )


def test_off_switch_unpublished_screen_and_countries_without_a_calendar(snap, monkeypatch) -> None:
    ctx = RunContext(run_id="r", snapshot=snap, outputs={})
    out = op.OccasionPlanEngine().run(ctx)
    us = [i for i in OccasionPlansResult.model_validate(out.result).items if i.branch_id.startswith("sq:")]
    assert all(i.occasion in occ.SAUDI_OCCASIONS | occ.HIJRI_OCCASIONS for i in us)  # UAE: only the Hijri estimate
    assert not [i for i in us if i.occasion in occ.SAUDI_OCCASIONS]  # no Saudi day for a UAE branch
    monkeypatch.setattr(op, "ENABLED", False)
    assert op.OccasionPlanEngine().run(ctx).status == "skipped"


def test_a_span_that_starts_inside_the_lookahead_is_reported_whole_and_closures_are_not_the_occasion() -> None:
    from datetime import date, timedelta

    from data import occasions as occ_

    last = date(2026, 12, 24)
    frame = occ_.occasion_frame(
        last - timedelta(days=100), last + timedelta(days=op.LOOKAHEAD_DAYS + op.SPAN_MARGIN_DAYS), "SA", last
    )
    ramadan = next(s for s in occ_.spans(frame) if s.key == "ramadan" and s.start > last)
    assert (ramadan.end - ramadan.start).days >= 19  # the key's whole run (20 days), not cut at the lookahead
    scope = {"days": [
        {"date": (ramadan.start + timedelta(days=i)).isoformat(), "tags": ["ramadan"],
         "net_sales": 0.0 if i == 0 else 150.0,
         "orders": 10, "day_status": "declared_closed" if i == 0 else "open"} for i in range(3)
    ] + [{"date": (ramadan.start - timedelta(days=i)).isoformat(), "tags": [], "net_sales": 100.0, "orders": 10,
          "day_status": "open"} for i in range(1, 5)]}  # fmt: skip
    fc = op.OccasionPlanEngine._forecast(scope, ramadan)
    assert fc is not None and fc.days == 2 and fc.sales_change_pct == 50.0
