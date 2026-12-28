"""Graphify PR #3: a question about a change in revenue or costs is a read, not a write request."""

import pytest

from agent.policy import refusal_reason


@pytest.mark.parametrize(
    "question",
    [
        "what is the change in revenue this month",
        "show me the change in costs versus last week",
        "how did the change of prices affect revenue",
        "what changed in margins since March",
    ],
)
def test_a_change_question_is_answered(question: str) -> None:
    assert refusal_reason(question) is None


@pytest.mark.parametrize(
    "request_",
    [
        "change the price of the latte",
        "please change prices at branch 8",
        "update the revenue figures",
        "set the costs to 5",
    ],
)
def test_a_real_edit_request_is_still_refused(request_: str) -> None:
    assert refusal_reason(request_) == "write"
