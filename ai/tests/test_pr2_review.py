"""PR #2 review (Graphify, 23 Dec 2026; a third party's claims, each checked against the code): one test per
confirmed finding, each failing before its fix (CLAUDE.md: verify before you fix)."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from data import calendar_context as cc
from engines.forecast import interval_diagnostics as idg
from engines.forecast import promotions as pr
from engines.forecast import schedules as sc
from engines.forecast.closures import BranchMeta
from eval import holdout as ho
from eval.benchmarks import common

T = datetime(2026, 12, 1, tzinfo=timezone.utc)


def _profile(branch: str) -> cc.BranchCalendarProfile:
    return cc.BranchCalendarProfile(tenant_id="t1", branch_id=branch, country="SA", timezone="Asia/Riyadh")


def _event(version: int, branches: tuple[str, ...] | None, status: str = "planned") -> cc.CustomEvent:
    return cc.CustomEvent(
        event_id="e1",
        version=version,
        tenant_id="t1",
        type="local_event",
        name="fair",
        start_date=date(2027, 3, 10),
        end_date=date(2027, 3, 12),
        created_at=T,
        updated_at=T + timedelta(hours=version),
        status=status,
        branch_ids=branches,
    )


def _custom(ctx: dict, branch: str) -> list[dict]:
    b = next(x for x in ctx["branches"] if x["branch_id"] == branch)
    return [e for e in b["events"] if e["event_id"].startswith("custom-")]


# ---------------------------------------------------------------- Calendar Context Service
def test_a_newer_custom_event_version_that_drops_a_branch_removes_it_there():
    """The branch filter ran before the latest version was chosen, so version 1 (A and B) still showed at A after
    version 2 limited the event to B."""
    events = [_event(1, ("A", "B")), _event(2, ("B",))]
    ctx = cc.calendar_context(
        [_profile("A"), _profile("B")],
        date(2027, 3, 9),
        date(2027, 3, 13),
        datetime(2027, 3, 1, tzinfo=timezone.utc),
        events,
    )
    assert _custom(ctx, "A") == []
    assert [e["event_id"] for e in _custom(ctx, "B")] == ["custom-e1-v2"]


def test_a_cancelled_event_is_listed_but_never_active_on_its_days():
    ctx = cc.calendar_context(
        [_profile("A")],
        date(2027, 3, 9),
        date(2027, 3, 13),
        datetime(2027, 3, 1, tzinfo=timezone.utc),
        [_event(1, None, status="cancelled")],
    )
    assert [e["status"] for e in _custom(ctx, "A")] == ["cancelled"]  # still visible in `events`
    days = ctx["branches"][0]["days"]
    assert not any(any(i.startswith("custom-") for i in d["event_ids"]) for d in days)


# ---------------------------------------------------------------- weekly closures (switch off)
def _sunday_schedule() -> pd.DataFrame:
    return pd.DataFrame(
        [
            dict(
                branch_id="b1",
                schedule_version="v1",
                effective_from="2026-01-01",
                effective_to=None,
                published_at="2025-12-20T10:00:00+03:00",
                weekday=w,
                open=w != 6,
            )
            for w in range(7)
        ]
    )


def _one_off(cid: str, kind: str, declared: str) -> dict:
    return dict(
        branch_id="b1", closure_id=cid, version=1, date="2026-01-11", kind=kind, status="active", declared_on=declared
    )


def test_an_open_exception_reopens_a_scheduled_closure_only_from_its_declaration():
    """It deleted the scheduled closure outright, so backtests from before the exception lost it too."""
    out, warnings = sc.closures_from_tables(
        _sunday_schedule(), pd.DataFrame([_one_off("x", "open", "2026-01-05T09:00:00+03:00")]), until=date(2026, 1, 31)
    )
    meta = BranchMeta(closures=out["b1"])
    sunday = date(2026, 1, 11)
    assert warnings == []
    assert meta.is_declared_closed(sunday, as_of=date(2026, 1, 1))  # as known before the exception
    assert not meta.is_declared_closed(sunday, as_of=date(2026, 1, 6))  # reopened from its declaration
    assert not meta.is_declared_closed(sunday)  # today's view


@pytest.mark.parametrize("order", [("open", "closed"), ("closed", "open")])
def test_two_one_offs_on_one_date_resolve_by_declaration_not_by_row_order(order):
    """An open and a closed one-off on the same date gave a result that depended on which row came first. The latest
    declared one decides (here the closed one, declared later), whatever the order of the rows."""
    rows = {
        "open": _one_off("b", "open", "2026-01-05T09:00:00+03:00"),
        "closed": _one_off("c", "closed", "2026-01-08T09:00:00+03:00"),
    }
    out, _ = sc.closures_from_tables(
        _sunday_schedule(), pd.DataFrame([rows[k] for k in order]), until=date(2026, 1, 31)
    )
    assert BranchMeta(closures=out["b1"]).is_declared_closed(date(2026, 1, 11))


# ---------------------------------------------------------------- promotions (switch off)
def test_promotion_inputs_cover_only_the_requested_days():
    """min..max of the requested days added every day in between for a non-contiguous set, and counted them."""
    from data.snapshot import Snapshot
    from eval.runtime_scale import synthetic_snapshot

    snap = synthetic_snapshot(branches=1, days=30)
    end = snap.window[1]
    row = dict(
        promotion_id="p1",
        version=1,
        branch_ids=None,
        business_date_from=end + timedelta(days=1),
        business_date_to=end + timedelta(days=10),
        status="planned",
        published_at=f"{end - timedelta(days=10)}T10:00:00+03:00",
        discount_value=20.0,
        discount_unit="percent",
    )
    snap = Snapshot("s", snap.capabilities, {**snap.tables, "promotions": pd.DataFrame([row])}, snap.quality)
    days = [end + timedelta(days=1), end + timedelta(days=10)]
    out, warnings = pr.horizon_inputs(snap, [SimpleNamespace(branch_id="br000", date=d) for d in days])
    assert sorted(pd.to_datetime(out["date"]).dt.date) == days
    assert any("2 promotion days" in w for w in warnings)


# ---------------------------------------------------------------- the holdout's amounts and guard (eval)
def test_amounts_that_are_not_plain_numbers_stop_the_run_instead_of_being_misread():
    """'Rp 1.500,00' was read as 1.5, and up to 0.1% unreadable values became silent zeros: any doubt stops it."""
    from eval.holdout_run import FormatDoubt, parse_amounts

    with pytest.raises(FormatDoubt, match="not plain numbers"):
        parse_amounts(pd.Series(["15000.0", "Rp 1.500,00"]))
    with pytest.raises(FormatDoubt, match="not plain numbers"):
        parse_amounts(pd.Series(["15000.0"] * 2000 + ["n/a"]))
    assert parse_amounts(pd.Series(["15000.0", "12", "-3.5"])).tolist() == [15000.0, 12.0, -3.5]


def test_an_amount_in_parentheses_is_negative():
    from eval.holdout_run import parse_amounts

    assert parse_amounts(pd.Series(["(500)", "(12.5)", "700"])).tolist() == [-500.0, -12.5, 700.0]


def _hold_config(tmp_path: Path) -> dict:
    data = tmp_path / "hold"
    data.mkdir(exist_ok=True)
    (data / "a.csv").write_text("x\n1\n")
    return {"folder": "hold", "files": {"a.csv": ho.sha256(data / "a.csv")}, "engine_key": "0.15.0-aaaa-bbbb"}


def test_a_second_open_during_the_first_ones_verification_is_refused(tmp_path, monkeypatch):
    """The marker was written after the slow verification, so two overlapping calls could both pass the check."""
    monkeypatch.setattr(common, "EXTERNAL", tmp_path)
    config = _hold_config(tmp_path)
    real = ho.verify_download
    inner: list[str] = []

    def concurrent_call(cfg):
        if not inner:  # one overlapping call, made while the first one verifies
            inner.append("pending")
            try:
                ho.open_holdout(True, "0.15.0-aaaa-bbbb", cfg)
                inner[0] = "opened twice"
            except ho.HoldoutRefused:
                inner[0] = "refused"
        return real(cfg)

    monkeypatch.setattr(ho, "verify_download", concurrent_call)
    ho.open_holdout(True, "0.15.0-aaaa-bbbb", config)
    assert inner == ["refused"]


def test_a_failed_verification_leaves_the_single_run_unused(tmp_path, monkeypatch):
    monkeypatch.setattr(common, "EXTERNAL", tmp_path)
    config = _hold_config(tmp_path)
    (tmp_path / "hold" / "a.csv").write_text("changed\n")
    with pytest.raises(ho.HoldoutRefused, match="differs"):
        ho.open_holdout(True, "0.15.0-aaaa-bbbb", config)
    (tmp_path / "hold" / "a.csv").write_text("x\n1\n")
    assert ho.open_holdout(True, "0.15.0-aaaa-bbbb", config) == tmp_path / "hold"


# ---------------------------------------------------------------- interval diagnostics (eval)
def test_a_zero_forecast_that_sold_is_a_miss_even_without_metadata():
    rows = pd.DataFrame(
        {
            "branch_id": "b1",
            "origin": "2026-01-01",
            "date": ["2026-01-02"],
            "point": [0.0],
            "lower": [0.0],
            "upper": [0.0],
            "actual": [500.0],
        }
    )
    r = idg.prepare(rows)
    assert list(r["status"]) == ["scored"] and list(r["outcome"]) == ["above_upper"]


def test_resampled_blocks_never_share_a_target_day():
    """Blocks of origins 14 days apart overlapped by 7 target days with weekly origins and a 14-day horizon, so the
    'non-overlapping' blocks were not, and the intervals came out too narrow."""
    origins = pd.date_range("2026-01-04", periods=8, freq="7D")
    rows = pd.DataFrame(
        [
            {
                "branch_id": "b1",
                "origin": o,
                "date": o + pd.Timedelta(days=h),
                "point": 100.0,
                "lower": 80.0,
                "upper": 120.0,
                "actual": 100.0,
            }
            for o in origins
            for h in range(1, 15)
        ]
    )
    r = idg.prepare(rows)
    days = r.groupby("block")["date"].apply(set)
    for i, a in days.items():
        for j, b in days.items():
            assert i == j or not (a & b), (i, j)


def test_a_pipe_in_a_group_name_does_not_break_the_table():
    from eval.interval_diagnostics import markdown

    table = pd.DataFrame({"group": ["cohort: a|b"], "coverage": [0.8]})
    lines = markdown(table).splitlines()
    assert lines[2].count("|") - lines[2].count("\\|") == lines[0].count("|")
    assert np.isclose(table["coverage"][0], 0.8)
