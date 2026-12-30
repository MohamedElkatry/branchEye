"""A question the data cannot answer says so in its first words (user test 1, fault 8)."""

from __future__ import annotations

import pytest

from tests.test_model_bench_review_30dec import _ask


@pytest.mark.parametrize(
    ("message", "form", "said"),
    [("What's my best-selling product?", {"workflow": "unsupported"}, "I can't"),
     ("Sales by hour this month?", {"workflow": "kpi", "metric": "net_sales"}, "I can't"),
     ("Which day was best this month?", {"workflow": "kpi", "metric": "net_sales"}, "I can't"),
     ("وأي يوم كان الأفضل هذا الشهر؟", {"workflow": "kpi", "metric": "net_sales"}, "ما أقدر")],
)  # fmt: skip
def test_what_cannot_be_answered_says_so_first(message: str, form: dict, said: str) -> None:
    answer = _ask(message, form, lang="ar" if said == "ما أقدر" else "en")
    assert answer.startswith(said), answer


NOTSPLIT = ["What were sales last week?", "مبيعات العليا يوم الاثنين؟", "Which branch did best?"]


@pytest.mark.parametrize("message", NOTSPLIT)
def test_a_question_about_days_or_branches_is_not_split(message: str) -> None:
    from datetime import date

    from eval.model_bench.reader import read

    assert not read(message, ["Riyadh"], {"R1": "Olaya"}, date(2026, 12, 28)).split
