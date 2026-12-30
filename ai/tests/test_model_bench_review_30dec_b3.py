"""Code review of 30 Dec 2026, batch 3 (bars, stock, split, identity): each finding reproduced first."""

from __future__ import annotations

from datetime import date

import pytest

from contracts.tools import ChatRequest
from eval.model_bench import fixtures, hybrid, items
from eval.model_bench.reader import read
from tests.test_model_bench_followups import DRIVERS, _settled
from tests.test_model_bench_review_30dec import Obeying, _ask

TODAY = date(2026, 12, 28)


def _read(message: str):
    return read(message, ["Riyadh"], {"R1": "Olaya", "R2": "Al Malqa"}, TODAY)


def test_a_bar_on_waste_stays_with_the_waste_workflow() -> None:
    form = _settled(
        [], "Which branches had waste over 5,000 SAR this month?", {"workflow": "waste", "period": "this_month"}
    )
    assert form["workflow"] == "waste"


@pytest.mark.parametrize("message", ["Did Olaya's sales rise more than 10% this month?",
                                     "Why did Olaya's profit fall below 50k this month?"])  # fmt: skip
def test_a_bar_on_a_change_or_in_a_why_is_no_level_bar(message: str) -> None:
    assert _read(message).bar is None


def test_a_why_with_a_bar_keeps_the_drivers() -> None:
    assert _settled([], "Why did Olaya's profit fall below 50k this month?", DRIVERS)["workflow"] == "profit_drivers"


def test_nothing_at_risk_is_said_when_no_item_is_picked() -> None:
    answer = _ask("Is anything about to finish at Olaya?", {"workflow": "inventory", "branches": ["R1"]})
    assert answer.split("\n")[0].startswith("Nothing is about to run out") or "Closest to running out" in answer, answer


@pytest.mark.parametrize("message", ["How much milk do we have?", "كم عندنا من الصوص؟"])
def test_how_much_of_a_good_we_have_is_stock(message: str) -> None:
    assert "inventory" in _read(message).topics


def test_tomatoes_is_tomato() -> None:
    assert items.named(items.words("is tomato running out?"), ["Tomatoes 1kg"]) == [0]


@pytest.mark.parametrize("message", ["Which hours are busiest today?", "Which hours are busiest on Friday?",
                                     "Which time of day sells most?"])  # fmt: skip
def test_hours_on_a_named_day_are_a_split(message: str) -> None:
    assert _read(message).split


def test_a_first_question_about_a_profit_level_is_the_level() -> None:
    assert _settled([], "Show me Olaya's operating profit for this month please", DRIVERS)["workflow"] == "kpi"


@pytest.mark.parametrize("message", ["What happened at Malqa?", "وش صار في الملقا؟"])
def test_what_happened_keeps_the_drivers(message: str) -> None:
    assert _settled([], message, DRIVERS)["workflow"] == "profit_drivers"


@pytest.mark.parametrize("message", ["Sales over 7 days at Olaya?", "المبيعات بدون 2 فروع"])
def test_a_count_of_days_or_branches_is_no_bar(message: str) -> None:
    assert _read(message).bar is None


def test_a_total_past_a_bar_is_yes_or_no() -> None:
    answer = _ask("Did total sales exceed 1m this month?", {"workflow": "kpi", "metric": "net_sales"})
    assert answer.split()[0].strip(".") in ("Yes", "No"), answer


def test_who_are_you_after_a_figure_question_is_about_the_assistant() -> None:
    usr = fixtures.user("en")
    history = [{"role": "user", "content": "What were Olaya's sales this month?"},
               {"role": "assistant", "content": "Net sales at **Olaya (R1)** this month: 248,600 SAR."}]  # fmt: skip
    req = ChatRequest(conversation_id="c", message="Who are you?", user=usr, history=history)
    answer = hybrid.chat(Obeying({"workflow": "unsupported", "period": "this_month"}), req, fixtures.BenchDotNet(usr))
    assert "BranchEye" in answer["answer"], answer["answer"]
