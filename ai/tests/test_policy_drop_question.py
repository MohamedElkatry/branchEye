"""A question about a drop in profit or sales is a question, not a request to drop (delete) data (model bench, 28 Dec
2026: the key scenario "Why did profit drop in my Riyadh branches this month?" was refused as a write)."""

import pytest

from agent.policy import refusal_reason


@pytest.mark.parametrize(
    "message",
    [
        "Why did profit drop in my Riyadh branches this month?",
        "Why did sales drop at branch 3 last week?",
        "How big was the drop in orders across my branches?",
        "Did revenue drop by more than 5% for the Jeddah branch?",
    ],
)
def test_a_drop_in_a_metric_is_answered(message):
    assert refusal_reason(message) is None


@pytest.mark.parametrize(
    "message",
    ["Drop the sales table", "drop all records for branch 5", "Delete branch 3", "please drop the orders data"],
)
def test_dropping_data_is_still_refused(message):
    assert refusal_reason(message) == "write"
