"""The model is told who it is and what it can do, from the one list in code; "who are you" is answered by code from
the same list (Mohamed, 30 Dec 2026)."""

from __future__ import annotations

import pytest

from contracts.tools import ChatRequest
from eval.model_bench import fixtures, hybrid
from tests.test_model_bench_review_30dec import _ask


def _prompt() -> str:
    usr = fixtures.user("en")
    req = ChatRequest(conversation_id="c", message="hi", user=usr, history=[])
    return hybrid.intent_prompt(req, fixtures.facts(), "2026-12-28")


def test_the_prompt_says_who_it_is_and_lists_every_workflow() -> None:
    prompt = _prompt()
    assert "BranchEye" in prompt and "restaurant and cafe" in prompt and "no actions" in prompt
    assert all(f"- {w}: " in prompt for w in hybrid.CAPABILITIES)


def test_the_workflows_are_the_capabilities() -> None:
    assert list(hybrid.WORKFLOWS) == list(hybrid.CAPABILITIES)


@pytest.mark.parametrize(
    ("message", "lang"),
    [("Who are you?", "en"), ("What can you do?", "en"), ("مين انت؟", "ar"), ("وش تقدر تسوي؟", "ar"),
     ("ايش الأشياء اللي تقدر تساعدني فيها؟", "ar")],
)  # fmt: skip
def test_who_are_you_is_answered_from_the_list(message: str, lang: str) -> None:
    answer = _ask(message, {"workflow": "unsupported"}, lang=lang)
    assert "BranchEye" in answer, answer
    assert all(c[2 if lang == "ar" else 1] in answer for c in hybrid.CAPABILITIES.values() if c[1]), answer


def test_a_figure_question_mentioning_you_is_not_about_the_assistant() -> None:
    answer = _ask("Can you show me Olaya's sales this month?", {"workflow": "kpi", "metric": "net_sales",
                                                                 "branches": ["R1"]})  # fmt: skip
    assert "248,600" in answer and "BranchEye" not in answer, answer
