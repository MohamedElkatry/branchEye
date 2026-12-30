"""The first day of the week: Sunday (the default), Saturday or Monday, per the owner (29 Dec 2026).

The bench planner computes a week's days itself (to check that a result covers the period asked for, and to name
the dates it may print). .NET resolves `this_week` on its side; the per-tenant setting is a contract request.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from eval.model_bench import hybrid
from eval.model_bench.hybrid import WEEK_STARTS, covers, previous_period, span

# 2026-12-29 is a Tuesday; 2026-12-26 a Saturday; 2026-12-27 a Sunday; 2026-12-28 a Monday
CASES = [
    ("monday", "2026-12-29", "2026-12-28", "2026-12-21", "2026-12-27"),
    ("sunday", "2026-12-29", "2026-12-27", "2026-12-20", "2026-12-26"),
    ("saturday", "2026-12-29", "2026-12-26", "2026-12-19", "2026-12-25"),
    # today is the first day of the week: this week is today alone
    ("monday", "2026-12-28", "2026-12-28", "2026-12-21", "2026-12-27"),
    ("sunday", "2026-12-27", "2026-12-27", "2026-12-20", "2026-12-26"),
    ("saturday", "2026-12-26", "2026-12-26", "2026-12-19", "2026-12-25"),
    # today is the last day of the week
    ("monday", "2027-01-03", "2026-12-28", "2026-12-21", "2026-12-27"),
    ("sunday", "2027-01-02", "2026-12-27", "2026-12-20", "2026-12-26"),
    ("saturday", "2027-01-01", "2026-12-26", "2026-12-19", "2026-12-25"),
]


@pytest.mark.parametrize(("start", "today", "this_first", "last_first", "last_end"), CASES)
def test_this_and_last_week_follow_the_first_day(
    start: str, today: str, this_first: str, last_first: str, last_end: str
) -> None:
    assert span("this_week", today, start) == (date.fromisoformat(this_first), date.fromisoformat(today))
    assert span("last_week", today, start) == (date.fromisoformat(last_first), date.fromisoformat(last_end))


def test_sunday_is_the_default() -> None:
    assert hybrid.WEEK_START == "sunday"
    assert span("this_week", "2026-12-29") == (date(2026, 12, 27), date(2026, 12, 29))


def test_the_module_setting_reaches_every_helper(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(hybrid, "WEEK_START", "saturday")
    assert span("this_week", "2026-12-29")[0] == date(2026, 12, 26)
    # a result labelled with Saturday's week covers "this week"; Monday's week does not
    assert covers("2026-12-26..2026-12-29", "this_week", "2026-12-29")
    assert not covers("2026-12-28..2026-12-29", "this_week", "2026-12-29")


def test_an_unknown_first_day_is_an_error_not_a_silent_pass() -> None:
    with pytest.raises(KeyError):
        span("this_week", "2026-12-29", "friday")
    with pytest.raises(KeyError):
        covers("2026-12-28..2026-12-29", "this_week", "2026-12-29", week_start="friday")


def test_months_and_ranges_do_not_depend_on_the_week() -> None:
    for start in WEEK_STARTS:
        assert span("this_month", "2026-12-29", start) == (date(2026, 12, 1), date(2026, 12, 29))
        assert span("2026-11", "2026-12-29", start) == (date(2026, 11, 1), date(2026, 11, 30))
        # an unfinished week is compared with the same days a week before (full check Q2, merged 30 Dec)
        first = span("this_week", "2026-12-29", start)[0]
        assert previous_period("this_week", "2026-12-29", start) == f"{first - timedelta(days=7)}..2026-12-22"


@given(st.dates(min_value=date(2000, 1, 1), max_value=date(2100, 12, 31)), st.sampled_from(sorted(WEEK_STARTS)))
def test_week_properties(today: date, start: str) -> None:
    first, end = span("this_week", today.isoformat(), start)
    assert end == today and first <= today and (today - first).days < 7
    assert first.weekday() == WEEK_STARTS[start]
    last_first, last_end = span("last_week", today.isoformat(), start)
    assert last_end == first - timedelta(days=1) and (last_end - last_first).days == 6
    assert last_first.weekday() == WEEK_STARTS[start]


# ---------------------------------------------------------------- C-073: the tenant's setting, sent by .NET per request
def test_the_user_context_carries_the_tenants_first_day_with_sunday_when_missing() -> None:
    from pydantic import ValidationError

    from contracts.tools import UserContext

    base = dict(tenant_id="t", user_id="u", role="r", branch_ids=["R1"], permissions=[], user_token="jwt")
    assert UserContext(**base).week_start == "sunday"
    for day in ("saturday", "sunday", "monday"):
        assert UserContext(**base, week_start=day).week_start == day
    with pytest.raises(ValidationError):
        UserContext(**base, week_start="friday")


@pytest.mark.parametrize(
    ("day", "first"), [("saturday", "2026-12-26"), ("sunday", "2026-12-27"), ("monday", "2026-12-28")]
)
def test_the_planner_uses_the_users_first_day_not_the_module_default(day: str, first: str) -> None:
    from eval.model_bench import fixtures

    usr = fixtures.user("en").model_copy(update={"week_start": day})

    class NoTools:
        def available_tools(self) -> list[Any]:
            return []

    run = hybrid.Run(NoTools(), 0.0)  # type: ignore[arg-type]
    scope = list(usr.branch_ids)
    flows = hybrid.Workflows(run, usr, fixtures.facts(), "en", "2026-12-28", hybrid.Reading(), scope, {}, {})
    own = f"{first}..2026-12-28"
    assert flows.when("this_week", [{"period": own}])[0] == flows.t["periods"]["this_week"]  # its own week: "this week"
    other = "2026-12-20..2026-12-28"
    assert (
        flows.when("this_week", [{"period": other}])[0] != flows.t["periods"]["this_week"]
    )  # another span: by its dates
