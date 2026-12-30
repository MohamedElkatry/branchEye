"""Code review of 30 Dec 2026 on the merged bench planner: each finding reproduced here before it was fixed."""

from __future__ import annotations

import json
import re
from datetime import date
from typing import Any

import pytest

from agent.words import normalize
from contracts.tools import ChatRequest
from eval.model_bench import fixtures, hybrid
from eval.model_bench.dates import times
from eval.model_bench.reader import read

TODAY = date(2026, 12, 28)
CITIES = ["Riyadh", "Jeddah"]


# 1. a city of the user's, named after «فرع», is not a place they lack
def test_an_arabic_branch_word_naming_the_users_own_city_is_not_strange() -> None:
    said = read("كم مبيعات فرع الرياض الشهر اللي فات؟", CITIES, {"R1": "Olaya", "J1": "Tahlia"}, TODAY)
    assert not said.unsure and not said.strange, (said.unsure, said.strange)


# 2. "expected" and a forecast of a past period are not questions about the future
@pytest.mark.parametrize(
    ("message", "period"),
    [("هل الهدر أعلى من المتوقع الشهر الماضي؟", "last_month"),
     ("How accurate was the forecast last month?", "last_month"),
     ("What will help cut waste this month?", "this_month")],
)  # fmt: skip
def test_a_past_or_current_period_is_not_the_future(message: str, period: str) -> None:
    assert read(message, CITIES, {"R1": "Olaya"}, TODAY).period == period


def test_a_question_about_next_month_is_still_the_future() -> None:
    assert read("What will sales be next month?", CITIES, {"R1": "Olaya"}, TODAY).period == "future"


# 5. a day range written from the larger number starts in the month before
@pytest.mark.parametrize(
    ("message", "asked"),
    [
        ("sales from 25 to 5 december", "2026-11-25..2026-12-05"),
        ("between 20 and 3 november", "2026-10-20..2026-11-03"),
    ],
)
def test_a_day_range_never_ends_before_it_starts(message: str, asked: str) -> None:
    assert times(normalize(message), TODAY).asked == [asked]


# 6. a capitalised word that is no branch's place is not a branch the user lacks
def test_a_capitalised_word_beside_a_named_branch_is_not_a_branch() -> None:
    answer = _ask(
        "Show sales for Olaya in Google Sheets", {"workflow": "kpi", "metric": "net_sales", "branches": ["R1"]}
    )
    assert "can't find" not in answer and "248,600" in answer, answer


def test_a_calendar_name_is_not_a_branch() -> None:
    said = read("How did sales compare with Hijri last year?", CITIES, {"R1": "Olaya"}, TODAY)
    assert "Hijri" not in said.unsure + said.strange


# 3. a share of a total that is zero or negative is never shown, and never crashes the turn
class Obeying:
    model, temperature = "scripted", 0.2

    def __init__(self, form: dict[str, Any]):
        self.form = form

    def _send(self, payload, time_limit):
        return {"choices": [{"message": {"content": json.dumps(self.form)}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 100, "completion_tokens": 20}}  # fmt: skip


def _ask(message: str, form: dict[str, Any], branches: list[str] | None = None, lang: str = "en") -> str:
    usr = fixtures.user(lang, branches)
    req = ChatRequest(conversation_id="c", message=message, user=usr, history=[])
    return hybrid.chat(Obeying({"period": "this_month", **form}), req, fixtures.BenchDotNet(usr))["answer"]


@pytest.mark.parametrize("profits", [(500.0, -500.0), (500.0, -700.0)])
def test_a_share_of_a_zero_or_negative_total_is_refused(monkeypatch, profits) -> None:
    kpi = {b: dict(v) for b, v in fixtures.KPI.items()}
    kpi["R1"]["operating_profit"], kpi["R2"]["operating_profit"] = (profits[0], 0.0), (profits[1], 0.0)
    monkeypatch.setattr(fixtures, "KPI", kpi)
    form = {"workflow": "kpi", "metric": "operating_profit", "branches": ["R1", "R2"]}
    answer = _ask("What share of total operating profit does each branch have this month?", form, ["R1", "R2"])
    assert not re.search(r"-\d[\d.]*%|\d+% of the total", answer), answer


# 4. with no data date at all, today is not called "after the data"
def test_no_data_date_does_not_invent_a_last_complete_day() -> None:
    usr = fixtures.user("en")
    flows = hybrid.Workflows(hybrid.Run(_NoTools(), 0.0), usr, fixtures.facts(), "en", "2026-12-28",  # type: ignore[arg-type]
                             hybrid.Reading(), list(usr.branch_ids), {}, {})  # fmt: skip
    assert flows.last == TODAY


class _NoTools:
    def available_tools(self) -> list[Any]:
        return []
