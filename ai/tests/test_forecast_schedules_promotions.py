"""Tasks 10 and 11 (pre-launch hardening): the AI side of the proposed .NET contracts for planned promotions (C-018)
and weekly schedules / closures (C-017), both behind switches that are OFF. SYNTHETIC tables; no backend exists yet
(docs/handoff/PROMOTIONS.md, WEEKLY_CLOSURES.md)."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import numpy as np
import pandas as pd
import pytest

from engines.forecast import promotions as pr
from engines.forecast import schedules as sc
from engines.forecast.closures import BranchMeta

UTC = timezone.utc


def _week(branch, version, effective_from, published, closed=(6,), effective_to=None):
    return [
        dict(
            branch_id=branch,
            schedule_version=version,
            effective_from=effective_from,
            effective_to=effective_to,
            published_at=published,
            weekday=w,
            open=w not in closed,
        )
        for w in range(7)
    ]


# ---------------------------------------------------------------- Task 11: schedules -> dated declared closures
def test_both_switches_are_off_by_default_and_out_of_the_config_hash():
    assert sc.enabled({}) is False and pr.enabled({}) is False
    assert sc.ENABLED is False and pr.ENABLED is False  # CI and the image run with the defaults
    assert sc.config() is False and pr.config() is False


def test_a_closed_weekday_becomes_dated_closures_known_from_its_publication():
    rows = pd.DataFrame(_week("b1", "v1", "2026-01-01", "2025-12-20T10:00:00+03:00"))
    out, warnings = sc.closures_from_tables(rows, None, until=date(2026, 1, 31))
    days = [c.day for c in out["b1"]]
    assert warnings == [] and days == [date(2026, 1, d) for d in (4, 11, 18, 25)]  # the Sundays from effective_from
    first = out["b1"][0]
    assert not first.known_by(date(2025, 12, 19)) and first.known_by(date(2025, 12, 20))  # point in time


def test_a_schedule_change_applies_from_its_effective_date_only():
    rows = pd.DataFrame(
        _week("b1", "v1", "2026-01-01", "2025-12-20T10:00:00+03:00", effective_to="2026-02-28")
        + _week("b1", "v2", "2026-03-01", "2026-02-15T10:00:00+03:00", closed=())
    )
    out, _ = sc.closures_from_tables(rows, None, until=date(2026, 3, 31))
    assert max(c.day for c in out["b1"]) == date(2026, 2, 22)  # the last Sunday before the change


def test_one_off_closures_openings_and_cancellations():
    weekly = pd.DataFrame(_week("b1", "v1", "2026-01-01", "2025-12-20T10:00:00+03:00"))
    one_off = pd.DataFrame(
        [
            dict(
                branch_id="b1",
                closure_id="c1",
                version=1,
                date="2026-01-14",
                kind="closed",
                declared_on="2026-01-05T09:00:00+03:00",
                status="active",
            ),
            dict(
                branch_id="b1",
                closure_id="c2",
                version=1,
                date="2026-01-18",
                kind="open",
                declared_on="2026-01-10T09:00:00+03:00",
                status="active",
            ),  # a Sunday opening
            dict(
                branch_id="b1",
                closure_id="c3",
                version=1,
                date="2026-01-25",
                kind="closed",
                declared_on="2026-01-10T09:00:00+03:00",
                status="active",
            ),
            dict(
                branch_id="b1",
                closure_id="c3",
                version=2,
                date="2026-01-25",
                kind="closed",
                declared_on="2026-01-10T09:00:00+03:00",
                status="cancelled",
            ),  # cancelling a one-off on a Sunday
        ]
    )
    out, warnings = sc.closures_from_tables(weekly, one_off, until=date(2026, 1, 31))
    days = {c.day: c.declared_on for c in out["b1"] if c.revoked_on is None}  # in force today
    assert warnings == []
    assert days[date(2026, 1, 14)] == date(2026, 1, 5)  # the one-off, known from its declaration
    assert date(2026, 1, 18) not in days  # the opening reopens the scheduled Sunday closure...
    meta = BranchMeta(closures=out["b1"])
    assert meta.is_declared_closed(date(2026, 1, 18), as_of=date(2026, 1, 9))  # ...only from its declaration (10 Jan)
    assert not meta.is_declared_closed(date(2026, 1, 18), as_of=date(2026, 1, 10))
    assert days[date(2026, 1, 25)] == date(2025, 12, 20)  # the weekly closure survives the cancelled one-off


def test_invalid_schedule_rows_are_dropped_with_a_reason(caplog):
    no_offset = pd.DataFrame(_week("b1", "v1", "2026-01-01", "2025-12-20T10:00:00"))
    all_closed = pd.DataFrame(_week("b2", "v1", "2026-01-01", "2025-12-20T10:00:00+03:00", closed=tuple(range(7))))
    six_days = pd.DataFrame(_week("b3", "v1", "2026-01-01", "2025-12-20T10:00:00+03:00")[:6])
    out, warnings = sc.closures_from_tables(pd.concat([no_offset, all_closed, six_days]), None, until=date(2026, 1, 31))
    assert out == {} and len(warnings) == 3
    # pre-launch 3 (A): a row that raises is reported by code and type; its value stays in the internal log
    assert any("INPUT_ROW_INVALID: ValueError" in w for w in warnings)
    assert any("every day closed" in w for w in warnings)
    assert not any("2025-12-20T10:00:00" in w for w in warnings)
    assert any("no UTC offset" in r.getMessage() for r in caplog.records if r.name == "brancheye.failures")


# ---------------------------------------------------------------- Task 10: promotions as known-future inputs
def _promo(pid, version, start, end, published, status="planned", branches=None, pct=20.0):
    return dict(
        promotion_id=pid,
        version=version,
        branch_ids=branches,
        business_date_from=start,
        business_date_to=end,
        status=status,
        published_at=published,
        discount_value=pct,
        discount_unit="percent",
    )


def test_promotions_are_validated_and_bad_rows_reported():
    rows = pd.DataFrame(
        [
            _promo("p1", 1, "2026-02-10", "2026-02-12", "2026-02-01T09:00:00+03:00"),
            _promo("p2", 1, "2026-02-10", "2026-02-12", "2026-02-01T09:00:00"),  # no offset
            _promo("p3", 1, "2026-02-12", "2026-02-10", "2026-02-01T09:00:00+03:00"),  # ends before it starts
            _promo("p4", 1, "2026-02-10", "2026-02-12", "2026-02-01T09:00:00+03:00", status="maybe"),
        ]
    )
    parsed, warnings = pr.parse(rows)
    assert [p.promotion_id for p in parsed] == ["p1"] and len(warnings) == 3


def test_only_versions_published_by_the_origin_count_and_cancellations_remove():
    rows = pd.DataFrame(
        [
            _promo("p1", 1, "2026-02-10", "2026-02-12", "2026-02-01T09:00:00+03:00", pct=20.0),
            _promo("p1", 2, "2026-02-10", "2026-02-12", "2026-02-08T09:00:00+03:00", pct=30.0),
            _promo("p1", 3, "2026-02-10", "2026-02-12", "2026-02-09T09:00:00+03:00", status="cancelled"),
        ]
    )
    parsed, _ = pr.parse(rows)

    def at(day: int) -> pd.DataFrame:
        return pr.daily_inputs(
            parsed, "b1", date(2026, 2, 9), date(2026, 2, 13), datetime(2026, 2, day, 12, tzinfo=UTC)
        )

    assert at(5).loc["2026-02-10", "discount_pct"] == 20.0  # origin 5 Feb: version 1
    assert at(8).loc["2026-02-11", "discount_pct"] == 30.0  # origin 8 Feb: version 2
    assert at(9)["promotion"].sum() == 0  # origin 9 Feb: cancelled
    assert at(1).loc["2026-02-10", "promotion"] == 1  # 1 Feb 12:00 UTC is after 09:00 Riyadh (06:00 UTC): known
    assert (
        pr.daily_inputs(parsed, "b1", date(2026, 2, 9), date(2026, 2, 13), datetime(2026, 1, 31, tzinfo=UTC))[
            "promotion"
        ].sum()
        == 0
    )


def test_a_backfilled_promotion_is_never_used_for_its_own_days_and_missing_data_is_unknown():
    rows = pd.DataFrame([_promo("late", 1, "2026-02-10", "2026-02-12", "2026-02-11T09:00:00+03:00")])
    parsed, _ = pr.parse(rows)
    days = pr.daily_inputs(parsed, "b1", date(2026, 2, 9), date(2026, 2, 13), datetime(2026, 2, 20, tzinfo=UTC))
    assert days.loc["2026-02-10", "promotion"] == 0 and days.loc["2026-02-11", "promotion"] == 0  # entered after
    assert days.loc["2026-02-12", "promotion"] == 1  # published the day before: known in advance for that day
    assert pr.daily_inputs(None, "b1", date(2026, 2, 9), date(2026, 2, 13), datetime(2026, 2, 20, tzinfo=UTC)) is None
    partial = pr.daily_inputs(
        [],
        "b1",
        date(2026, 2, 9),
        date(2026, 2, 13),
        datetime(2026, 2, 20, tzinfo=UTC),
        complete_until=date(2026, 2, 11),
    )
    assert partial.loc["2026-02-11", "promotion"] == 0 and np.isnan(partial.loc["2026-02-12", "promotion"])


def test_promotions_scoped_to_other_branches_do_not_apply():
    parsed, _ = pr.parse(
        pd.DataFrame([_promo("p1", 1, "2026-02-10", "2026-02-12", "2026-02-01T09:00:00+03:00", branches=["b2"])])
    )
    as_of = datetime(2026, 2, 5, tzinfo=UTC)
    assert pr.daily_inputs(parsed, "b1", date(2026, 2, 9), date(2026, 2, 13), as_of)["promotion"].sum() == 0
    assert pr.daily_inputs(parsed, "b2", date(2026, 2, 9), date(2026, 2, 13), as_of)["promotion"].sum() == 3


@pytest.mark.parametrize("days_ahead", [1, 7])
def test_the_inputs_cover_exactly_the_requested_window(days_ahead):
    start = date(2026, 2, 9)
    out = pr.daily_inputs([], "b1", start, start + timedelta(days=days_ahead - 1), datetime(2026, 2, 1, tzinfo=UTC))
    assert len(out) == days_ahead
