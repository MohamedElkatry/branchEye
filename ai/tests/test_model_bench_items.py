"""A question about one item is answered about that item (user test 1, fault 6)."""

from __future__ import annotations

import pytest

from tests.test_model_bench_review_30dec import _ask

PRICES = {"workflow": "supplier_prices"}
STOCK = {"workflow": "inventory"}
NOT_SURE = {"workflow": "unsupported"}


@pytest.mark.parametrize(
    ("message", "form", "lang", "first", "absent"),
    [("Did milk get more expensive?", PRICES, "en", "Fresh milk 1L", "Butter 500g"),
     ("Did the coffee beans price go up?", PRICES, "en", "Arabica beans 1kg", "Fresh milk 1L"),
     ("هل زاد سعر الحليب؟", PRICES, "ar", "Fresh milk 1L", "Butter 500g"),
     ("كم عندنا بن في العليا؟", NOT_SURE, "ar", "Arabica beans 1kg", "Fresh milk 1L")],
)  # fmt: skip
def test_the_item_asked_about_is_the_answer(message: str, form: dict, lang: str, first: str, absent: str) -> None:
    answer = _ask(message, form, lang=lang)
    assert first in answer.split("\n")[0] and absent not in answer, answer


def test_a_question_naming_no_item_lists_them_all() -> None:
    answer = _ask("Did any supplier raise prices this month?", PRICES)
    assert "Fresh milk 1L" in answer and "Butter 500g" in answer, answer


@pytest.mark.parametrize("message", ["في شي بيخلص قريب؟", "Is anything going to run out soon?", "وش ينفد عندنا؟"])
def test_a_question_about_running_out_is_about_stock(message: str) -> None:
    answer = _ask(message, NOT_SURE, lang="en" if message.isascii() else "ar")
    assert "Arabica beans 1kg" in answer.split("\n")[0], answer  # the stock the bench has
