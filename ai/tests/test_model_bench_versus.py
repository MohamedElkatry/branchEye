"""User test 1, fault 4: "compare it with last month" shows the figure now, the one before and the change (one
compare_periods call), naming the period it compares with; a short follow-up keeps asking for the comparison."""

from __future__ import annotations

import json
import re
from typing import Any

import pytest

from contracts.tools import ChatRequest
from eval.model_bench import fixtures, hybrid
from eval.model_bench.reader import complete, earlier, read

CITIES = ["Riyadh", "Jeddah"]


@pytest.mark.parametrize(
    "message",
    ["وقارنها بالشهر اللي راح", "هل تحسنت الأرباح مقارنة بالشهر الماضي؟", "Is it doing better than last month?",
     "Olaya's sales this month versus last month"],
)  # fmt: skip
def test_a_comparison_with_the_period_before_is_read(message: str) -> None:
    assert read(message, CITIES).versus


def test_a_plain_question_is_no_comparison() -> None:
    assert not read("كم مبيعات العليا هالشهر؟", CITIES).versus


def test_a_short_follow_up_keeps_the_comparison() -> None:
    history = [{"role": "user", "content": "وقارنها بالشهر اللي راح"}, {"role": "assistant", "content": "..."}]
    assert complete(read("طيب الملقا؟", CITIES, {"R2": "Al Malqa"}), earlier(history, CITIES)).versus


class Obeying:
    model, temperature = "scripted", 0.2

    def __init__(self, form: dict[str, Any]):
        self.form = form

    def _send(self, payload, time_limit):
        return {"choices": [{"message": {"content": json.dumps(self.form)}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 100, "completion_tokens": 20}}  # fmt: skip


def test_the_kpi_answer_shows_now_before_and_the_change() -> None:
    usr = fixtures.user("en")
    req = ChatRequest(conversation_id="c", message="Olaya's sales this month versus last month", user=usr, history=[])
    form = {"workflow": "kpi", "period": "this_month", "metric": "net_sales", "branches": ["R1"]}
    out = hybrid.chat(Obeying(form), req, fixtures.BenchDotNet(usr))
    assert [t for t, _ in out["calls"]] == ["compare_periods"], out["calls"]
    assert re.search(r"\d[\d,]* SAR .*\d[\d,]* SAR", out["answer"]) and "%" in out["answer"], out["answer"]
