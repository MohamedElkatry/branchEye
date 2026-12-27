"""In-session /code-review (high) of fix/pre-launch-hardening, 23 Dec 2026: one test per confirmed finding, each
failing before its fix (CLAUDE.md: verify before you fix), plus one guard that the F7 fix does not over-exclude."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest

from contracts.data import Capabilities, DataSource
from data import calendar_context as cc
from data.snapshot import Snapshot
from engines.forecast import interval_diagnostics as idg
from engines.forecast import promotions as pr
from engines.forecast import schedules as sc
from engines.forecast.closures import BranchMeta, Closure, confirmed_until
from engines.forecast import data_checks
from engines.forecast.data_checks import check_branch
from eval import holdout as ho
from eval.benchmarks import common

END = date(2023, 6, 30)  # a Friday


def _frame(days: int, end: date = END) -> pd.DataFrame:
    idx = pd.date_range(pd.Timestamp(end) - pd.Timedelta(days=days - 1), periods=days, freq="D")
    f = pd.DataFrame({"value": 1000.0 + 100.0 * idx.day_of_week, "first_hour": 8.0, "last_hour": 20.0}, index=idx)
    f["lines"], f["positive_amount"], f["negative_amount"] = 10.0, f["value"], 0.0
    return f


# ---------------------------------------------------------------- 1, 2, 5: F7 "behind"
def test_f7_a_declared_closed_weekday_does_not_hide_a_branch_that_stopped_selling():
    """Finding 1: "behind" was measured from trained_cutoff, which counts declared closed days as known, so the last
    closed Friday before the cutoff looked like recent data. It is now measured in open days from the last usable
    day."""
    check = check_branch(
        _frame(120, end=END - timedelta(days=40)), END, BranchMeta(data_until=END, closed_weekdays=frozenset({4}))
    )
    assert check.status == "excluded"
    assert any("open days before the source's confirmed 2023-06-30" in r for r in check.reasons)


def test_f7_a_long_declared_closure_is_not_mistaken_for_a_stopped_branch():
    """Guard for finding 1's fix: 20 declared closure days (a renovation) right before the cutoff are not open days
    without sales, so the branch is not excluded."""
    closures = tuple(Closure(day=END - timedelta(days=i), declared_on=END - timedelta(days=30)) for i in range(20))
    check = check_branch(_frame(120, end=END - timedelta(days=20)), END, BranchMeta(data_until=END, closures=closures))
    assert check.status != "excluded"


def test_f7_a_source_far_behind_the_tenant_is_excluded_not_forecast_into_the_past():
    """Finding 2: the branch's own source confirms data only until 40 days before the tenant's other branches, so its
    forecast would start 40 days in the past. Excluded with the reason when the run knows the tenant's present."""
    f = _frame(120, end=END - timedelta(days=40))
    check = check_branch(f, END, BranchMeta(data_until=END - timedelta(days=40), tenant_until=END))
    assert check.status == "excluded"
    assert any("behind the tenant's other branches (2023-06-30)" in r for r in check.reasons)
    assert check_branch(f, END, BranchMeta(data_until=END - timedelta(days=40))).status != "excluded"  # no tenant view


def test_the_tenants_present_ignores_lines_past_a_sources_data_until_or_dated_after_the_snapshot():
    metas = {"a": BranchMeta(data_until=date(2026, 11, 30)), "b": BranchMeta(), "c": BranchMeta()}
    last = {"a": date(2026, 12, 30), "b": date(2026, 11, 30), "c": date(2027, 6, 1)}  # a: stray line; c: wrong clock
    present = data_checks.tenant_until
    assert present(last, metas, cap=date(2026, 12, 2)) == date(2026, 12, 2)
    assert present({"a": date(2026, 12, 30)}, metas, cap=date(2027, 1, 1)) == date(2026, 11, 30)
    assert present({}, metas, cap=date(2026, 12, 2)) is None


def _run(snap):
    pytest.importorskip("statsmodels")
    from engines.base import RunContext
    from engines.forecast.engine import ForecastEngine
    from engines.forecast.models import CANDIDATES

    engine = ForecastEngine()
    engine.evaluated_models = tuple(CANDIDATES[n] for n in ("naive", "seasonal_naive", "weekday_mean_4w"))
    return engine.run(RunContext(run_id="r", snapshot=snap, outputs={}))


def _with_future_line(data_until: date | None, created: datetime) -> Snapshot:
    """3 synthetic branches up to 30 Nov 2026, one line dated 30 Dec (a wrong device clock), taken on `created`."""
    from eval.runtime_scale import synthetic_snapshot

    snap = synthetic_snapshot(branches=3, days=120)
    lines = snap.tables["sales-lines"]
    bad = lines.iloc[[0]].assign(line_id="bogus", business_date=pd.Timestamp("2026-12-30"))
    sources = [
        DataSource(
            source_id="pos", branch_ids=["br000", "br001", "br002"], capabilities=["sales"], data_until=data_until
        )
    ]
    caps = Capabilities(tenant_id="t", available=["sales"], sources=sources, data_origin="synthetic")
    branches = pd.DataFrame([dict(branch_id=b, name=b, source_id="pos") for b in ("br000", "br001", "br002")])
    tables = {**snap.tables, "sales-lines": pd.concat([lines, bad], ignore_index=True), "branches": branches}
    return Snapshot("s", caps, tables, snap.quality, created_at=created)


def test_one_future_dated_line_puts_no_branch_behind_when_completeness_is_unconfirmed():
    """Finding 5: with no data_until, the stray line 30 days later made the other branches 'possibly stopped' and
    `stale`. The tenant's present is capped at the snapshot's creation day (a line dated later is a wrong clock)."""
    out = _run(_with_future_line(None, created=datetime(2026, 12, 1, 6, 0, tzinfo=timezone.utc)))
    by_id = {b["branch_id"]: b for b in out.result["branches"]}
    for b in ("br001", "br002"):
        assert by_id[b]["checks"]["quality_status"] != "stale", b
    assert not [w for w in out.warnings if "possibly stopped" in w]


# ---------------------------------------------------------------- 6: a lagging live source
def test_a_lagging_live_source_still_holds_back_completeness_only_a_file_import_ends():
    """Finding 6: a delivery source 15 days behind the POS was treated as ended, so the days it still owes counted as
    complete. Only a history import (kind 'file') more than 14 days behind the newest source has ended."""
    today = date(2026, 12, 20)
    pos = DataSource(source_id="pos", branch_ids=["b1"], capabilities=["sales"], data_until=today)
    delivery = DataSource(
        source_id="dlv", kind="other", branch_ids=["b1"], capabilities=["sales"], data_until=today - timedelta(days=15)
    )
    history = DataSource(
        source_id="csv", kind="file", branch_ids=["b1"], capabilities=["sales"], data_until=date(2025, 1, 31)
    )
    assert confirmed_until([pos, delivery]) == today - timedelta(days=15)
    assert confirmed_until([pos, history]) == today


# ---------------------------------------------------------------- 3: schedules with NaT
def test_an_empty_effective_to_or_declared_on_read_as_nat_neither_crashes_nor_drops_the_row():
    """Finding 3: pandas gives NaT for an empty datetime cell; NaT is truthy, so min(NaT, until) raised outside the
    try (the whole run would stop), and a closure with an empty declared_on was dropped."""
    rows = pd.DataFrame(
        [
            dict(
                branch_id="b1",
                schedule_version="v1",
                effective_from=pd.Timestamp("2026-01-01"),
                effective_to=pd.NaT,
                published_at=pd.Timestamp("2025-12-20T10:00:00+03:00"),
                weekday=w,
                open=w != 6,
            )
            for w in range(7)
        ]
    )
    out, warnings = sc.closures_from_tables(rows, None, until=date(2026, 1, 31))
    assert warnings == [] and [c.day.day for c in out["b1"]] == [4, 11, 18, 25]  # January 2026 Sundays
    closures = pd.DataFrame(
        [
            dict(
                branch_id="b1",
                closure_id="c1",
                version=1,
                date=pd.Timestamp("2026-01-07"),
                kind="closed",
                status="active",
                declared_on=pd.NaT,
            ),
            dict(
                branch_id="b1",
                closure_id="c2",
                version=1,
                date=pd.Timestamp("2026-01-08"),
                kind="closed",
                status="active",
                declared_on=pd.Timestamp("2026-01-01T09:00:00+03:00"),
            ),
        ]
    )
    out, warnings = sc.closures_from_tables(None, closures, until=date(2026, 1, 31))
    assert warnings == [] and {(c.day.day, c.declared_on) for c in out["b1"]} == {(7, None), (8, date(2026, 1, 1))}


# ---------------------------------------------------------------- 4, 10: the Calendar Context Service and its tool
def _ruh() -> cc.BranchCalendarProfile:
    return cc.BranchCalendarProfile(tenant_id="t1", branch_id="RUH-01", country="SA", timezone="Asia/Riyadh")


def test_a_confirmed_ramadan_record_waits_for_shawwal_before_claiming_its_end():
    """Finding 4: between the Ramadan and the Shawwal announcements (1447: 17 Feb and 18 Mar 2026) the 'confirmed'
    Ramadan record carried the Umm al-Qura end date. A confirmed record now needs every date it spans announced;
    until then the expected record stays, not superseded (the days already show the announced 1 Ramadan)."""
    mid = cc.calendar_context(
        [_ruh()], date(2026, 3, 1), date(2026, 3, 12), datetime(2026, 3, 1, 9, tzinfo=timezone.utc)
    )
    ram = [e for e in mid["branches"][0]["events"] if e["type"] in ("ramadan", "last_ten_nights")]
    assert {e["status"] for e in ram} == {"expected"} and all(e["superseded_by"] is None for e in ram)
    after = cc.calendar_context(
        [_ruh()], date(2026, 3, 1), date(2026, 3, 12), datetime(2026, 3, 25, 9, tzinfo=timezone.utc)
    )
    conf = [e for e in after["branches"][0]["events"] if e["type"] == "ramadan" and e["status"] == "confirmed"]
    assert len(conf) == 1 and conf[0]["end_date"] == "2026-03-19"
    assert "N2516805" in conf[0]["source_ref"] and "N2541040" in conf[0]["source_ref"]  # both announcements


def test_the_calendar_tool_returns_a_structured_error_for_another_tenants_custom_event():
    """Finding 10: calendar_context raises ValueError for another tenant's custom event; run_tool let it escape
    instead of returning {"error": ...}, and the message must not carry the other tenant's event id."""
    t = datetime(2026, 12, 1, tzinfo=timezone.utc)
    other = cc.CustomEvent(
        event_id="evt-other-tenant",
        version=1,
        tenant_id="t2",
        type="local_event",
        name="x",
        start_date=date(2027, 2, 2),
        end_date=date(2027, 2, 3),
        created_at=t,
        updated_at=t,
    )
    out = cc.run_tool(
        {"start_date": "2027-02-01", "end_date": "2027-02-10"},
        allowed=[_ruh()],
        now=datetime(2027, 2, 1, 9, tzinfo=timezone.utc),
        custom_events=[other],
    )
    assert out["error"]["code"] == "tenant_mismatch" and "evt-other-tenant" not in out["error"]["message"]


# ---------------------------------------------------------------- 7: promotions, unknown is never zero
def test_horizon_days_without_a_promotion_are_unknown_not_zero():
    """Finding 7: horizon_inputs never passed complete_until, so every horizon day without a promotion read 0 ('no
    promotion') where nothing is known (CLAUDE.md rule 6). No contract declares promotions complete yet (C-018 is
    proposed), so a horizon day without one is unknown; a declared promotion day is 1."""
    from eval.runtime_scale import synthetic_snapshot

    snap = synthetic_snapshot(branches=1, days=30)
    end = snap.window[1]
    row = dict(
        promotion_id="p1",
        version=1,
        branch_ids=None,
        business_date_from=end + timedelta(days=2),
        business_date_to=end + timedelta(days=3),
        status="planned",
        published_at=f"{end - timedelta(days=10)}T10:00:00+03:00",
        discount_value=20.0,
        discount_unit="percent",
    )
    snap = Snapshot("s", snap.capabilities, {**snap.tables, "promotions": pd.DataFrame([row])}, snap.quality)
    points = [SimpleNamespace(branch_id="br000", date=end + timedelta(days=i)) for i in range(1, 15)]
    out, _ = pr.horizon_inputs(snap, points)
    by_day = dict(zip(pd.to_datetime(out["date"]).dt.date, out["promotion"], strict=True))
    assert by_day[end + timedelta(days=2)] == 1.0 and by_day[end + timedelta(days=3)] == 1.0
    assert all(pd.isna(by_day[end + timedelta(days=i)]) for i in (1, 4, 14))


# ---------------------------------------------------------------- 8: interval diagnostics
def test_coverage_counts_a_zero_forecast_that_sold_unless_the_day_was_declared_closed():
    """Finding 8: every zero-point forecast was left out as 'closed', so a 0 on a day that then sold was never a
    miss. With day_status (or method) present, only a declared closure is 'closed'."""
    rows = pd.DataFrame(
        {
            "branch_id": "b1",
            "origin": "2026-01-01",
            "date": ["2026-01-02", "2026-01-03"],
            "point": 0.0,
            "lower": 0.0,
            "upper": 0.0,
            "actual": [500.0, 0.0],
            "day_status": ["suspected_closure", "declared_closed"],
        }
    )
    assert list(idg.prepare(rows)["status"]) == ["scored", "closed"]


# ---------------------------------------------------------------- 9: the holdout opens once
def test_the_holdout_cannot_be_opened_twice_even_if_the_first_run_wrote_nothing(tmp_path: Path, monkeypatch):
    """Finding 9: the guard took effect only once results were written, so a run that failed after reading the
    holdout left it open for a second attempt. Opening now leaves a marker the guard refuses on."""
    monkeypatch.setattr(common, "EXTERNAL", tmp_path)
    data = tmp_path / "hold"
    data.mkdir()
    (data / "a.csv").write_text("x\n1\n")
    config = {"folder": "hold", "files": {"a.csv": ho.sha256(data / "a.csv")}, "engine_key": "0.15.0-aaaa-bbbb"}
    assert ho.open_holdout(True, "0.15.0-aaaa-bbbb", config) == data
    with pytest.raises(ho.HoldoutRefused, match="already"):
        ho.open_holdout(True, "0.15.0-aaaa-bbbb", config)
