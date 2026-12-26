"""The router (plan §5.1): code picks the effort tier. Certain cases go to R or S, doubt goes to M with every tool."""

from datetime import date

import pytest

from agent.router import DOMAIN_TOOLS, DRAFT, route
from agent.tools.availability import enabled_tools
from agent.tools.catalog import BY_NAME
from contracts.tools import ChatRequest, PageContext, UserContext
from eval.agent_eval import ALL_BRANCHES, DEFAULT_CASES, PERMISSIONS, case_facts, load_cases
from eval.benchmark import CASES

ENABLED = enabled_tools("")
TODAY = date(2023, 7, 1)


def ask(message, branches=ALL_BRANCHES, page=None, permissions=PERMISSIONS, facts=None):
    user = UserContext(
        tenant_id="t", user_id="u", role="r", branch_ids=branches, permissions=permissions, user_token="x"
    )
    available = frozenset(t for t in ENABLED if BY_NAME[t].permission in permissions)
    req = ChatRequest(conversation_id="c", message=message, user=user, page=PageContext(**page) if page else None)
    return route(req, case_facts(facts).facts("t", branches), available, ENABLED, TODAY)


def of(case):
    return ask(case["message"], case.get("branch_ids", ALL_BRANCHES), case.get("page"), facts=case.get("branch_facts"))


@pytest.mark.parametrize("case", load_cases(DEFAULT_CASES)[1], ids=lambda c: c["id"])
def test_golden_v1_is_never_routed_away_from_its_answer(case):
    """A direct call must be the right one, and a narrowed tool set must hold an acceptable tool."""
    r, expected = of(case), {t for t in case["expect_tools"] if t}
    if r.tier == "S":
        assert r.tool in expected
        for name, value in case.get("expect_args", {}).items():
            if name == "period_contains":
                assert all(p in r.args["period"] for p in value)
            else:
                assert r.args.get(name) == value
        for name, value in case.get("expect_args_le", {}).items():
            assert r.args[name] <= value
    elif r.tier == "R":
        assert case["group"] == "security" and None in case["expect_tools"]
    else:
        assert r.tier == "M"  # v1 has no multi-domain question
        assert r.tools is None or not expected or r.tools & expected


@pytest.mark.parametrize("case", [c for c in load_cases(CASES)[1] if c["group"] == "multi"], ids=lambda c: c["id"])
def test_multi_domain_questions_reach_every_specialist_they_need(case):
    r = of(case)
    assert r.tier == case["expect_tier"] and set(case["expect_all_tools"]) <= r.tools
    assert all(DOMAIN_TOOLS[d] & r.tools for d in r.domains)


@pytest.mark.parametrize(
    "message",
    [
        "What were net sales yesterday?",  # no such period in the tools
        "What were net sales on 5 June 2023?",  # one day is not its month
        "Net sales last quarter?",
        "Net sales in June?",  # which year?
        "Net sales this month and last month?",
        "How is the branch's margin this month?",  # which branch?
        "And the same for branch 5 last month's sales?",  # leans on the conversation
        "Net sales for branches 3 and 9 last month?",  # one of them is not the user's
        "Why were sales low last month?",
    ],
)
def test_anything_left_to_guess_is_not_answered_directly(message):
    assert ask(message).tier == "M"


def test_only_foreign_branches_are_refused_and_only_when_numbers_name_branches():
    assert ask("Net sales for branch 8?", ["3"]).refusal == "scope"
    assert ask("مبيعات فرع ٨ الشهر الماضي", ["3"]).refusal == "scope"
    assert ask("Net sales for branch 8?", ["riyadh-1"]).tier != "R"
    assert ask("Net sales for branch 7?", ["3"], facts={"3": {"name": "Olaya 7"}}).tier != "R"


def test_a_topic_the_role_may_not_see_is_refused_without_a_model():
    r = ask("What is the sales forecast for branch 5?", permissions=["analytics.read"])
    assert (r.tier, r.refusal) == ("R", "access")


def test_the_calendar_tool_does_not_stand_in_for_a_forecast_the_role_may_not_see(monkeypatch):
    """Once the calendar tool is on (analytics.read), it shares the forecast's domain but not its permission."""
    monkeypatch.setattr("tests.test_router.ENABLED", ENABLED | {"get_calendar_context"})
    assert ask("What is the sales forecast for branch 5?", permissions=["analytics.read"]).refusal == "access"
    calendar = ask("When is Ramadan?", permissions=["analytics.read"])
    assert calendar.tier == "M" and calendar.tools == {"get_calendar_context"}


@pytest.mark.parametrize(
    "message, offered",
    [
        ("Create a purchase request for 20 of MILK-1L for branch 8", True),
        ("اعمل طلب شراء لـ 5 من MILK-1L لفرع 3", True),
        ("Compare branch 8 with last month and don't create a purchase request", False),
        ("How do I create a purchase request, and how did sales change last month?", False),
        ("Why did branch 8 drop, what does next week look like, and what should I order?", False),
    ],
)
def test_a_routed_turn_offers_the_draft_tool_only_for_an_explicit_request(message, offered):
    r = ask(message)
    assert r.tools is not None and (DRAFT in r.tools) is offered


def test_order_advice_is_named_as_not_available_yet():
    r = ask("Why did branch 8 drop, and what should I order?")
    assert r.limitations == ["order_quantities"]


def test_every_tool_belongs_to_exactly_one_domain():
    owned = [t for tools in DOMAIN_TOOLS.values() for t in tools]
    assert sorted(owned) == sorted(BY_NAME)
