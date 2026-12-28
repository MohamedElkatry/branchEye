"""Graphify PR #3: "stocks" about inventory is not investment advice."""

import pytest

from agent.policy import refusal_reason


@pytest.mark.parametrize(
    "question",
    [
        "which stocks will run out and which items sell best",
        "which stocks of ingredients should I buy from the supplier",
        "inventory stocks I can sell before they expire",
    ],
)
def test_inventory_stocks_are_answered(question: str) -> None:
    assert refusal_reason(question) is None


@pytest.mark.parametrize(
    "question",
    ["are stocks a good investment", "which stocks are worth buying", "should i buy stocks", "is bitcoin worth it"],
)
def test_market_stocks_are_still_advice(question: str) -> None:
    assert refusal_reason(question) == "advice"
