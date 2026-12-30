"""A question with a bar ("more than 240k", "over 33%") is answered yes or no, or with the branches past it
(user test 1, fault 7). Code compares; the bar's own number is never written as if it were data."""

from __future__ import annotations

import pytest

from tests.test_model_bench_review_30dec import _ask

SALES = {"workflow": "kpi", "metric": "net_sales"}


@pytest.mark.parametrize(
    ("message", "lang", "first"),
    [("Did Olaya sell more than 240k this month?", "en", "Yes"),
     ("Did Olaya sell more than 250k this month?", "en", "No"),
     ("Were Olaya's sales below 300,000 this month?", "en", "Yes"),
     ("هل مبيعات العليا أكثر من 240 ألف هذا الشهر؟", "ar", "نعم"), ("هل مبيعات العليا فوق 260 ألف؟", "ar", "لا")],
)  # fmt: skip
def test_one_branch_past_a_bar_is_yes_or_no(message: str, lang: str, first: str) -> None:
    answer = _ask(message, {**SALES, "branches": ["R1"]}, lang=lang)
    assert answer.split()[0].strip(":،,.") == first and "248,600" in answer, answer


def test_the_branches_past_a_bar_lead() -> None:
    form = {"workflow": "conditional", "condition": {"metric": "cost_of_sales_pct", "test": "level", "op": ">",
            "value": 33, "then": "food_cost", "else": "food_cost"}}  # fmt: skip
    answer = _ask("Which branches have food cost over 33%?", form)
    first = answer.split("\n")[0]
    assert "Al Sulimaniyah" in first and "Olaya" not in first and "Tahlia" not in first, answer


def test_no_branch_past_the_bar_is_said() -> None:
    answer = _ask("Is any branch's labour above 30%?", {"workflow": "kpi", "metric": "labour_pct"})
    assert answer.startswith("No"), answer


@pytest.mark.parametrize("message", ["Did sales rise more than last month?", "Sales over the last week?",
                                     "If food cost is over 33% show supplier prices"])  # fmt: skip
def test_no_bar_without_a_number_or_in_a_condition(message: str) -> None:
    from datetime import date

    from eval.model_bench.reader import read

    assert read(message, ["Riyadh"], {"R1": "Olaya"}, date(2026, 12, 28)).bar is None
