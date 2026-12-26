"""D5: get_calendar_context. The trusted branch scope becomes the Calendar Context Service's input (structured
BranchCalendarProfile objects); the LLM never sets branch ids. Before the forecast branch merges the service is the
stub; the service-level tests also run against the real one (data/calendar_context.py) as soon as it is importable.
The tool stays hidden by default until then."""

import importlib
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
from agent.tools.shaping import shape
from agent.verify import Outcome, compose, verify
from clients.llm_client import LLMReply, ScriptedLLM
from contracts.tools import ChatRequest, ToolCall
from tests.test_agent import FakeDotNet, user

try:
    REAL = importlib.import_module("data.calendar_context")
except ModuleNotFoundError:
    REAL = None  # not merged yet: the stub only
SERVICES = [pytest.param(calendar_stub, id="stub")] + ([pytest.param(REAL, id="real")] if REAL else [])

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


@pytest.mark.parametrize("service", SERVICES)
def test_branch_order_does_not_change_the_answer(service):
    a = run_calendar(ARGS, user(branch_ids=["5", "3", "8"]), FACTS, NOW, service)
    b = run_calendar(ARGS, user(branch_ids=["8", "3", "5", "3"]), FACTS, NOW, service)
    assert a == b and [x["branch_id"] for x in a["branches"]] == ["3", "5", "8"]


@pytest.mark.parametrize("service", SERVICES)
@pytest.mark.parametrize("include_days", [True, False])
def test_the_tool_returns_the_service_answer_unchanged(service, include_days):
    """Parity: tool = the service's own function on the same branches, unknown facts included (branch 42 has none)."""
    u = user(branch_ids=["5", "3", "42"])
    gw = ToolGateway(FakeDotNet(), u, local={"get_calendar_context": lambda a: run_calendar(a, u, FACTS, NOW, service)})
    out = gw.execute_detailed(call(include_days=include_days))
    profiles = []
    for b in ["3", "42", "5"]:
        f = FACTS.branches.get(b) or BranchFacts(branch_id=b)
        profiles.append(
            service.BranchCalendarProfile(
                tenant_id="t", branch_id=b, country=f.country, city=f.city, timezone=f.timezone
            )
        )
    direct = service.calendar_context(profiles, date(2027, 2, 8), date(2027, 2, 14), NOW)
    if not include_days:
        for branch in direct["branches"]:
            branch.pop("days")
    assert out.result.ok and out.result.data == direct
    if service is calendar_stub:
        assert out.status == "no_data"  # the stub has no calendar data yet: said, not invented
    else:
        assert out.status == "partial" and out.missing == ["42"]  # nothing is known about branch 42's calendar


def test_a_bad_range_is_a_coded_error():
    out = gateway(["3"], Spy()).execute_detailed(call(start_date="2027-02-08", end_date="2027-09-01"))
    assert not out.result.ok and out.code == "invalid_arguments"
    assert "92 days" in out.result.error  # the model is told the limit, so it can ask again


def test_a_crash_in_the_service_is_one_failed_tool_not_a_failed_turn():
    class Broken(Spy):
        def run_tool(self, *a, **k):
            raise RuntimeError("calendar table missing: /srv/secret/path")

    out = gateway(["3"], Broken()).execute_detailed(call())
    assert not out.result.ok and out.code == "internal_error" and "secret" not in out.result.error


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


# ---------------------------------------------------------------- the service's dates survive verification
def _event(kind, en, ar, start, end, days, status="expected", year=1448):
    return {"event_id": f"SA-{kind}-{year}-{status}", "type": kind, "name_en": en, "name_ar": ar, "start_date": start,
            "end_date": end, "status": status, "days_until_start": days}  # fmt: skip


SERVICE_ANSWER = {  # the shape of the real service's answer (contract calendar_context.v1 §3)
    "contract_version": "calendar_context.v1",
    "calendar_version": "cal-2026.12.22-3f2a9c1e",
    "as_of": "2027-02-01T09:00:00+00:00",
    "branches": [
        {
            "branch_id": "3",
            "city": "Jeddah",
            "business_date_now": "2027-02-01",
            "coverage": {"status": "full", "missing": ["schedule"], "warnings": []},
            "days": [
                {
                    "date": "2027-02-08",
                    "weekday": 0,
                    "iso_year": 2027,
                    "iso_week": 6,
                    "hijri": {"year": 1448, "month": 9, "month_en": "Ramadan", "month_ar": "رمضان", "day": 1,
                              "status": "expected"},
                }
            ],
            "events": [
                _event("ramadan", "Ramadan", "رمضان", "2027-02-08", "2027-03-08", 7),
                _event("founding_day", "Founding Day", "يوم التأسيس", "2027-02-22", "2027-02-22", 21,
                       "confirmed", 2027),
            ],
        }
    ],
}  # fmt: skip
EVENTS_ONLY = {
    **SERVICE_ANSWER,
    "branches": [{k: v for k, v in b.items() if k != "days"} for b in SERVICE_ANSWER["branches"]],
}


def _checked(text, lang="en", answer=SERVICE_ANSWER):
    ledger = EvidenceLedger()
    ledger.add("get_calendar_context", answer)
    return verify(text, ledger, lang=lang, question="when?", args=[], branch_ids=["3"]), ledger


@pytest.mark.parametrize("answer", [SERVICE_ANSWER, EVENTS_ONLY], ids=["with days", "events only"])
@pytest.mark.parametrize(
    "text, lang",
    [
        ("Ramadan 1448 is expected to start on 2027-02-08, in 7 days, and to end on 8 March 2027.", "en"),
        ("The first day of Ramadan 1448 is expected on 8 February 2027.", "en"),
        ("يبدأ رمضان 1448 يوم 8 فبراير 2027 وينتهي يوم 8 مارس 2027.", "ar"),
    ],
)
def test_event_dates_and_hijri_years_from_the_service_are_kept_exactly(text, lang, answer):
    v, _ = _checked(text, lang, answer)
    assert v.segments_removed == 0 and v.text == text


@pytest.mark.parametrize("text", ["It starts on 1 Ramadan 1448.", "It starts on the 1st of Ramadan 1448."])
def test_a_full_hijri_date_the_service_gave_is_kept(text):
    assert _checked(text)[0].text == text


@pytest.mark.parametrize(
    "text",
    [
        "It starts on 2 Ramadan 1448.",
        "It starts on the 2nd of Ramadan 1448.",
        "It starts on 21 Ramadan 1448.",
        "Ramadan 1449 starts soon.",
        "Ramadan ends on 2027-03-09.",
        "You sold 6 cakes.",  # the ISO week number is a position, never a measure
    ],
)
def test_a_date_or_number_the_service_did_not_give_is_removed(text):
    assert _checked(text)[0].text == ""


# ---------------------------------------------------------------- what code adds to a calendar answer
def _composed(text, lang="en", outcome=None, stale=None):
    v, ledger = _checked(text, lang)
    outcome = outcome or Outcome(tool="get_calendar_context", ok=True, status="ok")
    return compose(v, ledger, [outcome], lang=lang, stale_data=stale)


def test_an_unannounced_date_is_labelled_expected_when_the_model_does_not_say_so():
    assert "expected dates may still change" in _composed("Ramadan starts on 2027-02-08.")
    assert "التواريخ المتوقعة قد تتغير" in _composed("يبدأ رمضان يوم 8 فبراير 2027.", "ar")
    assert "may still change" not in _composed("Ramadan is expected to start on 2027-02-08.")
    assert "may still change" not in _composed("Founding Day is on 2027-02-22.")  # confirmed


def test_a_calendar_answer_has_no_note_about_old_sales_data():
    assert "complete only until" not in _composed("Founding Day is on 2027-02-22.", stale={"3": "2027-01-20"})


def test_a_branch_with_no_calendar_is_named():
    partial = Outcome(tool="get_calendar_context", ok=True, status="partial", missing=["42"])
    assert "no calendar data for branch 42" in _composed("Founding Day is on 2027-02-22.", outcome=partial)


# ---------------------------------------------------------------- long answers fit the tool limit, and say how
def _long(branches=1, days=31):
    b = SERVICE_ANSWER["branches"][0]
    rows = [{**b, "branch_id": str(i), "city": f"City {i}", "days": b["days"] * days} for i in range(1, branches + 1)]
    return {**SERVICE_ANSWER, "branches": rows}


def _shaped(data, max_bytes=12_000):
    scope = [b["branch_id"] for b in data["branches"]]
    return shape("get_calendar_context", {}, data, user(branch_ids=scope), max_bytes=max_bytes)


def test_an_answer_that_fits_is_left_alone():
    data = _long(days=7)
    out = _shaped(data)
    assert out.data == data and out.notes == []


def test_a_month_for_one_branch_drops_the_daily_rows_and_says_so():
    data = _long(days=92)
    out = _shaped(data)
    assert out.error is None and "days" not in out.data["branches"][0]
    assert out.data["branches"][0]["events"] == data["branches"][0]["events"]
    assert any("Daily rows left out" in n for n in out.notes)


def test_many_branches_with_one_calendar_are_listed_together():
    out = _shaped(_long(branches=50))
    assert out.error is None and "branches" not in out.data and len(out.data["groups"]) == 1
    assert out.data["groups"][0]["branch_ids"] == [str(i) for i in range(1, 51)]
    assert any("listed together" in n for n in out.notes)
    assert len(json.dumps(out.data, ensure_ascii=False)) <= 12_000


if REAL is not None:  # not a skip before the merge: CI fails on skips it does not know (tests/skip_guard.py)

    @pytest.mark.parametrize("branches, days", [(1, 31), (1, 92), (3, 31), (10, 92), (50, 31)])
    def test_real_answers_fit_the_tool_limit(branches, days):
        ids = [str(i) for i in range(1, branches + 1)]
        riyadh = {b: BranchFacts(branch_id=b, country="SA", city="Riyadh", timezone="Asia/Riyadh") for b in ids}
        u, facts = user(branch_ids=ids), TenantFacts(riyadh)
        gw = ToolGateway(
            FakeDotNet(), u, local={"get_calendar_context": lambda a: run_calendar(a, u, facts, NOW, REAL)}
        )
        end = date.fromordinal(date(2027, 2, 1).toordinal() + days - 1)
        out = gw.execute_detailed(call(start_date="2027-02-01", end_date=end.isoformat()))
        assert out.result.ok and out.bytes_out <= 12_000
