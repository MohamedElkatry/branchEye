"""User test 1, fault 3: dates the tools' period names cannot say ("yesterday", one day, a range of days, a quarter, a
month without its year, "last 7 days") are read by code into a date range; a named time the tools cannot cover
(Ramadan, Eid, last year) is "?", answered with that limitation, never with this month's figures."""

from __future__ import annotations

import json
import re
from typing import Any

import pytest

from contracts.tools import ChatRequest
from eval.model_bench import fixtures, hybrid
from eval.model_bench.dates import resolve

TODAY = "2026-12-28"  # a Monday; data until 27 Dec


@pytest.mark.parametrize(
    ("message", "period"),
    [
        ("How were sales yesterday?", "2026-12-27..2026-12-27"),
        ("كيف المبيعات أمس؟", "2026-12-27..2026-12-27"),
        ("طب امبارح؟", "2026-12-27..2026-12-27"),
        ("وآخر ٧ أيام؟", "2026-12-21..2026-12-27"),
        ("sales for the last 3 days", "2026-12-25..2026-12-27"),
        ("Sales for December 1 to 10?", "2026-12-01..2026-12-10"),
        ("Sales from 15 to 20 December for Olaya", "2026-12-15..2026-12-20"),
        ("من ١ إلى ١٠ ديسمبر", "2026-12-01..2026-12-10"),
        ("كم كانت مبيعات العليا يوم ٢٣ سبتمبر؟", "2026-09-23..2026-09-23"),
        ("What were Al Malqa's sales on November 15?", "2026-11-15..2026-11-15"),
        ("And November 14 to 16?", "2026-11-14..2026-11-16"),
        ("كم بعنا في نوفمبر؟", "2026-11-01..2026-11-30"),
        ("وأكتوبر؟", "2026-10-01..2026-10-31"),
        ("And last quarter?", "2026-07-01..2026-09-30"),
        ("Sales this quarter", "2026-10-01..2026-12-28"),
        ("and Q3?", "2026-07-01..2026-09-30"),
        ("الربع الماضي", "2026-07-01..2026-09-30"),
        # days 1-7 or the first calendar week: ambiguous, so said, not guessed (merged with the full check, 30 Dec)
        ("كم كانت المبيعات في أول أسبوع من ديسمبر؟", "?"),
        ("وفي رمضان؟", "?"),
        ("How did we do last year?", "2025-01-01..2025-12-31"),  # a range; the tools say there is no data
        ("sales in Eid", "?"),
        ("How's business this month?", "this_month"),  # the tools' own names
        ("Net sales last week by branch", "last_week"),
        ("What's my best-selling product?", None),
        ("Is any branch's labour above 30%?", None),
    ],
)
def test_dates_read_by_code(message: str, period: str | None) -> None:
    """The same days: a range that is one of the tools' periods is read under its name ("November" is last_month)."""
    got = resolve(message, TODAY)
    if got in (None, "?") or period in (None, "?"):
        assert got == period
    else:
        assert hybrid.span(str(got), TODAY) == hybrid.span(period, TODAY)


def test_a_month_later_in_the_year_than_today_is_last_years() -> None:
    assert resolve("sales in December", "2027-02-10") == "2026-12-01..2026-12-31"


class Obeying:
    model, temperature = "scripted", 0.2

    def __init__(self, form: dict[str, Any]):
        self.form = form

    def _send(self, payload, time_limit):
        return {"choices": [{"message": {"content": json.dumps(self.form)}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 100, "completion_tokens": 20}}  # fmt: skip


def _chat(message: str) -> dict[str, Any]:
    usr = fixtures.user("en" if re.search(r"[a-z]", message) else "ar")
    req = ChatRequest(conversation_id="c", message=message, user=usr, history=[])
    form = {"workflow": "kpi", "period": "this_month", "metric": "net_sales"}  # the model's guess
    return hybrid.chat(Obeying(form), req, fixtures.BenchDotNet(usr))


def test_yesterday_is_asked_of_the_tools_as_that_day() -> None:
    out = _chat("How were sales yesterday?")
    today = fixtures.NOW.date()
    day = (today.toordinal() - 1, today)
    asked = {a.get("period") for _, a in out["calls"]}
    assert asked and all(p and p.startswith(str(today.fromordinal(day[0]))) for p in asked), out["calls"]


def test_a_time_the_tools_cannot_cover_gets_the_limitation_and_no_figure() -> None:
    out = _chat("وفي رمضان؟")
    assert out["calls"] == [] and not re.search(r"\d{3,}", out["answer"]), out["answer"]
