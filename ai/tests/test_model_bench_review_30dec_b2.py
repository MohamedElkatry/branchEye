"""Code review of 30 Dec 2026, batch 2 (items, follow-ups, stock, split): each finding reproduced first."""

from __future__ import annotations

from datetime import date

import pytest

from eval.model_bench import items
from eval.model_bench.reader import complete, earlier, read
from tests.test_model_bench_followups import DRIVERS, _settled
from tests.test_model_bench_review_30dec import _ask

TODAY = date(2026, 12, 28)
NAMES = {"R1": "Olaya", "R2": "Al Malqa"}


def _read(message: str):
    return read(message, ["Riyadh"], NAMES, TODAY)


def test_a_stock_question_naming_no_item_shows_only_what_is_at_risk() -> None:
    answer = _ask("Which items will run out this week?", {"workflow": "inventory"})
    assert "enough for now" not in answer and "over-stock" not in answer.lower(), answer


def test_a_follow_up_after_a_ranking_is_not_narrowed_to_the_branch_cited() -> None:
    form = {"workflow": "compare_branches", "period": "this_month", "metric": "operating_profit"}
    history = [
        ("Which branch had the highest sales this month?", "Highest: **Olaya (R1)**\nBasis: branch R1; this month.")
    ]
    assert not _settled(history, "and profit?", form).get("branches")


@pytest.mark.parametrize("message", ["What are the top problems at Olaya this month?", "وش المشاكل في العليا؟"])
def test_a_first_question_about_problems_keeps_the_drivers(message: str) -> None:
    assert _settled([], message, DRIVERS)["workflow"] == "profit_drivers"


@pytest.mark.parametrize("message", ["How many branches do I have?", "كم عندنا فروع؟", "خلص شكرا"])
def test_a_question_that_is_not_about_stock_is_not_read_as_stock(message: str) -> None:
    assert "inventory" not in _read(message).topics


@pytest.mark.parametrize("message", ["Which day was better, yesterday or today?", "ارسل لي التقرير في اي وقت"])
def test_choosing_between_days_named_is_not_a_split(message: str) -> None:
    assert not _read(message).split


@pytest.mark.parametrize(
    ("asked", "name"), [("olives", "Olive oil 1L"), ("sauce", "Tomato sauces"), ("eggs", "Egg tray")]
)
def test_singular_and_plural_name_the_same_item(asked: str, name: str) -> None:
    assert items.named(items.words(f"Did {asked} get more expensive?"), [name]) == [0]


def test_a_follow_up_keeps_the_item() -> None:
    before = earlier([{"role": "user", "content": "Did milk get more expensive?"}], ["Riyadh"], NAMES, today=TODAY)
    assert "milk" in complete(_read("and last month?"), before).items
