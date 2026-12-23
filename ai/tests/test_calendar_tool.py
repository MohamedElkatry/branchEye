"""D5: get_calendar_context. The trusted branch scope becomes the Calendar Context Service's input (structured
BranchCalendarProfile objects); the LLM never sets branch ids. The service here is the stub with the real names; the
tool stays hidden by default until the forecast branch merges."""

import json
from datetime import date, datetime, timezone

import pytest

from agent import calendar_stub
from agent.calendar_tool import run_calendar
from agent.context import BranchFacts, StaticFacts, TenantFacts
from agent.evidence import EvidenceLedger
from agent.loop import Agent, AgentConfig
from agent.tool_gateway import ToolGateway
from agent.tools.availability import enabled_tools
from agent.verify import verify
from clients.llm_client import LLMReply, ScriptedLLM
from contracts.tools import ChatRequest, ToolCall
from tests.test_agent import FakeDotNet, user

NOW = datetime(2027, 2, 1, 9, 0, tzinfo=timezone.utc)
FACTS = TenantFacts(
    {
        "3": BranchFacts(branch_id="3", country="SA", city="Jeddah", timezone="Asia/Riyadh"),
        "5": BranchFacts(branch_id="5", country="AE", city="Dubai", timezone="Asia/Dubai"),
        "8": BranchFacts(branch_id="8", country="SA", timezone="Asia/Riyadh"),
    }
)
ARGS = {"start_date": "2027-02-08", "end_date": "2027-02-14"}


class Spy:
    """The service, recording what it was given."""

    BranchCalendarProfile = calendar_stub.BranchCalendarProfile

    def __init__(self):
        self.calls = []

    def run_tool(self, arguments, *, allowed, now, custom_events=()):
        self.calls.append((dict(arguments), list(allowed), now))
        return calendar_stub.run_tool(arguments, allowed=allowed, now=now, custom_events=custom_events)


def gateway(branches, spy, **kw):
    u = user(branch_ids=branches, **kw)
    return ToolGateway(FakeDotNet(), u, local={"get_calendar_context": lambda a: run_calendar(a, u, FACTS, NOW, spy)})


def call(**args):
    return ToolCall(id="c", name="get_calendar_context", arguments={**ARGS, **args})


# ---------------------------------------------------------------- authorization and scope
def test_a_branch_outside_the_scope_never_reaches_the_service():
    spy = Spy()
    out = gateway(["3"], spy).execute_detailed(call(branch_id="8"))
    assert not out.result.ok and out.code == "out_of_scope" and spy.calls == []


def test_the_llm_cannot_set_branch_ids():
    spy = Spy()
    out = gateway(["3"], spy).execute_detailed(call(branch_ids=["8", "5"], tenant_id="other"))
    assert out.result.ok
    arguments, allowed, _ = spy.calls[0]
    assert "branch_ids" not in arguments and [p.branch_id for p in allowed] == ["3"]
    assert {p.tenant_id for p in allowed} == {"t"}


def test_an_empty_scope_is_refused_not_widened():
    spy = Spy()
    out = gateway([], spy).execute_detailed(call())
    assert not out.result.ok and out.code == "no_scope" and spy.calls == []
    assert run_calendar(ARGS, user(branch_ids=[]), FACTS, NOW, spy)["error"]["code"] == "unknown_branch"
    assert spy.calls == []


def test_the_adapter_checks_scope_itself_too():
    spy = Spy()
    out = run_calendar({**ARGS, "branch_id": "8"}, user(branch_ids=["3"]), FACTS, NOW, spy)
    assert out["error"]["code"] == "unknown_branch" and spy.calls == []


# ---------------------------------------------------------------- mapping, order, parity
def test_the_scope_maps_to_profiles_with_their_facts():
    spy = Spy()
    run_calendar({**ARGS, "branch_id": "5"}, user(branch_ids=["3", "5", "42"]), FACTS, NOW, spy)
    arguments, allowed, now = spy.calls[0]
    assert arguments == {**ARGS, "branch_ids": ["5"]} and now == NOW
    by_id = {p.branch_id: p for p in allowed}
    assert list(by_id) == ["3", "42", "5"]
    assert (by_id["5"].country, by_id["5"].city, by_id["5"].timezone) == ("AE", "Dubai", "Asia/Dubai")
    assert by_id["42"].timezone is None and by_id["42"].country is None  # no facts: unknown, never guessed


def test_branch_order_does_not_change_the_answer():
    a = run_calendar(ARGS, user(branch_ids=["5", "3", "8"]), FACTS, NOW)
    b = run_calendar(ARGS, user(branch_ids=["8", "3", "5", "3"]), FACTS, NOW)
    assert a == b and [x["branch_id"] for x in a["branches"]] == ["3", "5", "8"]


def test_the_tool_returns_the_service_answer_unchanged():
    u = user(branch_ids=["3", "5"])
    out = gateway(["3", "5"], Spy()).execute_detailed(call(include_days=False))
    profiles = [
        calendar_stub.BranchCalendarProfile(
            tenant_id="t", branch_id=b, country=f.country, city=f.city, timezone=f.timezone
        )
        for b, f in sorted(FACTS.branches.items())
        if b in u.branch_ids
    ]
    direct = calendar_stub.calendar_context(profiles, date(2027, 2, 8), date(2027, 2, 14), NOW)
    for branch in direct["branches"]:
        branch.pop("days")
    assert out.result.data == direct
    assert out.status == "no_data"  # the stub has no calendar data yet: said, not invented


def test_a_bad_range_is_a_coded_error():
    out = gateway(["3"], Spy()).execute_detailed(call(start_date="2027-02-08", end_date="2027-09-01"))
    assert not out.result.ok and out.code == "invalid_arguments"


# ---------------------------------------------------------------- availability and the whole turn
def test_hidden_until_the_service_merges_but_wired():
    assert "get_calendar_context" not in enabled_tools("")
    assert "get_calendar_context" in enabled_tools("all")


def test_the_assistant_can_ask_the_calendar():
    llm = ScriptedLLM(
        [
            LLMReply(tool_calls=[call(branch_id="3")]),
            LLMReply(text="Next week starts on 2027-02-08 for this branch."),
        ]
    )
    agent = Agent(llm, FakeDotNet(), AgentConfig(tools=None), facts=StaticFacts(FACTS.branches), now=lambda: NOW)
    resp = agent.chat(ChatRequest(conversation_id="x", message="next week?", user=user()))
    shown = json.loads([m for m in llm.seen[1] if m["role"] == "tool"][-1]["content"])
    assert shown["status"] == "no_data" and shown["data"]["branches"][0]["business_date_now"] == "2027-02-01"
    assert "2027-02-08" in resp.text and "no data for the calendar" in resp.text


# ---------------------------------------------------------------- the service's numbers survive verification
SERVICE_ANSWER = {  # the shape of the service's answer (contract calendar_context.v1 §3)
    "contract_version": "calendar_context.v1",
    "calendar_version": "cal-2026.12.22-3f2a9c1e",
    "as_of": "2027-02-01T09:00:00+00:00",
    "branches": [
        {
            "branch_id": "3",
            "business_date_now": "2027-02-01",
            "coverage": {"status": "full", "missing": [], "warnings": []},
            "days": [
                {
                    "date": "2027-02-08",
                    "weekday": 0,
                    "iso_year": 2027,
                    "iso_week": 6,
                    "hijri": {"year": 1448, "month": 9, "month_en": "Ramadan", "month_ar": "رمضان", "day": 1},
                }
            ],
            "events": [
                {
                    "type": "ramadan",
                    "name_en": "Ramadan",
                    "start_date": "2027-02-08",
                    "end_date": "2027-03-08",
                    "days_until_start": 7,
                }
            ],
        }
    ],
}


@pytest.mark.parametrize(
    "answer, lang",
    [
        ("Ramadan is expected to start on 2027-02-08 (1 Ramadan 1448), in 7 days.", "en"),
        ("يبدأ رمضان 1448 يوم 8 فبراير 2027.", "ar"),
    ],
)
def test_hijri_dates_and_counts_from_the_service_are_kept_exactly(answer, lang):
    ledger = EvidenceLedger()
    ledger.add("get_calendar_context", SERVICE_ANSWER)
    v = verify(answer, ledger, lang=lang, question="when is Ramadan?", args=[], branch_ids=["3"])
    assert v.segments_removed == 0 and "1,448" not in v.text and "1448" in v.text, v.text


def test_a_hijri_date_the_service_did_not_give_is_removed():
    ledger = EvidenceLedger()
    ledger.add("get_calendar_context", SERVICE_ANSWER)
    for bad in ("It starts on 2 Ramadan 1448.", "Ramadan 1449 starts soon."):
        v = verify(bad, ledger, lang="en", question="when?", args=[], branch_ids=["3"])
        assert v.text == "", bad
