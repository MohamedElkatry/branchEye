"""User test 1, fault 1: a question about a place that is not the user's (another branch of the tenant, or a city where
the user has no branch) is answered with that limitation, never with the user's own or every branch's figures.
Still open: Arabic branch names are not in the data, so «العليا» is not read."""

from __future__ import annotations

import json
import re
from typing import Any

import pytest

from contracts.tools import ChatRequest
from eval.model_bench import fixtures, hybrid
from eval.model_bench.reader import elsewhere, is_city

OWN = {"R2": "Al Malqa"}
TENANT = {"R1": "Olaya", "R2": "Al Malqa", "R3": "Al Sulimaniyah", "J1": "Tahlia"}


@pytest.mark.parametrize(
    ("message", "found"),
    [
        ("How's Olaya doing?", []),  # a branch of the tenant outside access is not known by name (30 Dec 2026)
        ("What were sales at the Khobar branch this month?", ["Khobar"]),
        ("كم مبيعات فرع الخبر؟", ["الخبر"]),
        ("How is our Abha branch doing?", ["Abha"]),
        ("Sales in Jeddah", ["Jeddah"]),  # the user has no Jeddah branch
        ("How's Al Malqa doing?", []),  # their own branch
        ("Sales in Riyadh", []),  # their own city
        ("How's business this month?", []),
        ("What's my best-selling product?", []),
    ],
)
def test_places_that_are_not_the_users(message: str, found: list[str]) -> None:
    assert elsewhere(message, OWN, ["Riyadh"], TENANT) == found


class Obeying:
    model, temperature = "scripted", 0.2

    def __init__(self, form: dict[str, Any]):
        self.form = form

    def _send(self, payload, time_limit):
        return {"choices": [{"message": {"content": json.dumps(self.form)}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 100, "completion_tokens": 20}}  # fmt: skip


def _chat(message: str, branches: list[str]) -> dict[str, Any]:
    usr = fixtures.user("en" if re.search(r"[a-z]", message) else "ar", branches)
    form = {"workflow": "kpi", "period": "this_month", "metric": "net_sales"}
    req = ChatRequest(conversation_id="c", message=message, user=usr, history=[])
    return hybrid.chat(Obeying(form), req, fixtures.BenchDotNet(usr))


@pytest.mark.parametrize("message", ["Our Abha branch?", "كم مبيعات فرع الخبر؟", "Sales at the Khobar branch?"])
def test_a_place_that_is_not_the_users_gets_the_limitation_and_no_figure(message: str) -> None:
    out = _chat(message, ["R2"])
    assert out["calls"] == [], out["calls"]
    assert not re.search(r"\d{2,}", out["answer"].replace("R2", "")), out["answer"]
    assert "Al Malqa" in out["answer"]  # their own branches are named, so they know what they can ask about
    assert "Olaya" not in out["answer"] and "(R1)" not in out["answer"]  # another branch's name is not repeated


def test_leaving_out_a_place_that_is_not_the_users_still_answers() -> None:
    out = _chat("Sales this month for all my branches except Khobar", ["R1", "R2"])
    assert out["calls"], out["answer"]


def test_naming_the_users_own_branch_beside_it_answers_for_their_branch() -> None:
    out = _chat("Compare Al Malqa with Olaya", ["R2"])
    assert out["calls"] and "Olaya (R1)" not in out["answer"]


def test_a_city_is_told_from_a_branch_name() -> None:
    assert is_city("Khobar") and is_city("الخبر") and is_city("Abha")
    assert not is_city("Olaya") and not is_city("Al Malqa")


def test_a_follow_up_about_a_place_that_is_not_the_users_is_not_answered_for_the_branch_before() -> None:
    usr = fixtures.user("en", ["R2"])
    history = [{"role": "user", "content": "Al Malqa's sales this month?"}, {"role": "assistant", "content": "..."}]
    req = ChatRequest(conversation_id="c", message="and Khobar?", user=usr, history=history)
    out = hybrid.chat(Obeying({"workflow": "kpi", "period": "this_month"}), req, fixtures.BenchDotNet(usr))
    assert out["calls"] == [] and "Khobar" in out["answer"], out["answer"]
