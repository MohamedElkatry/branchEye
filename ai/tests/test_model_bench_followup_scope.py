"""User test 1, fault 2: a follow-up that names no place of its own keeps the branches or cities of the question before
it ("Olaya or Al Malqa?" then "in profit?"), and a branch the words name is used when the model named none."""

from __future__ import annotations

import json
import re
from typing import Any

from contracts.tools import ChatRequest
from eval.model_bench import fixtures, hybrid
from eval.model_bench.reader import complete, earlier, read

CITIES = ["Riyadh", "Jeddah"]
NAMES = {b: fixtures.NAMES[b] for b in fixtures.ALL}


def _history(*questions: str) -> list[dict[str, str]]:
    out = []
    for q in questions:
        out += [{"role": "user", "content": q}, {"role": "assistant", "content": "..."}]
    return out


def test_a_follow_up_keeps_the_branches_named_before() -> None:
    before = earlier(_history("Who is better, Olaya or Al Malqa?"), CITIES, NAMES)
    said = complete(read("in profit?", CITIES, NAMES), before)
    assert said.branches == ["R1", "R2"]


def test_a_follow_up_keeps_the_city_named_before() -> None:
    before = earlier(_history("Net sales last week by branch", "only Riyadh"), CITIES, NAMES)
    said = complete(read("what about profit", CITIES, NAMES), before)
    assert said.cities == ["Riyadh"]


def test_a_follow_up_that_names_its_own_place_is_not_overridden() -> None:
    before = earlier(_history("Olaya's sales this month?"), CITIES, NAMES)
    assert complete(read("and Tahlia?", CITIES, NAMES), before).branches == ["J1"]
    assert complete(read("and Jeddah?", CITIES, NAMES), before).cities == ["Jeddah"]


def test_a_new_question_does_not_take_the_old_scope() -> None:
    before = earlier(_history("Olaya's sales this month?"), CITIES, NAMES)
    said = complete(
        read("Which branch had the highest waste this month across the whole chain?", CITIES, NAMES), before
    )
    assert said.branches == [] and said.cities == []


class Obeying:
    model, temperature = "scripted", 0.2

    def __init__(self, form: dict[str, Any]):
        self.form = form

    def _send(self, payload, time_limit):
        return {"choices": [{"message": {"content": json.dumps(self.form)}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 100, "completion_tokens": 20}}  # fmt: skip


def test_the_follow_up_answer_shows_only_the_branches_asked_about_before() -> None:
    usr = fixtures.user("en")
    req = ChatRequest(conversation_id="c", message="in profit?", user=usr,
                      history=_history("Who is better, Olaya or Al Malqa?"))  # fmt: skip
    form = {"workflow": "kpi", "period": "this_month", "metric": "operating_profit"}  # the model drops the branches
    out = hybrid.chat(Obeying(form), req, fixtures.BenchDotNet(usr))
    assert "Olaya" in out["answer"] and "Al Malqa" in out["answer"]
    assert not re.search(r"Tahlia|Al Sulimaniyah", out["answer"]), out["answer"]
