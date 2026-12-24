"""Pre-launch item 3: one hard deadline per turn, across the single agent, the orchestrator and every specialist.

The budget (agent/budget.py) stops new calls in time; the hard wall (Agent.chat) answers even when a call overruns its
own time limit: with what is already checked, a clear message and what became of a draft. The stream never hangs.
"""

import threading
import time

from agent.loop import FALLBACK_TEXT, Agent, AgentConfig
from app.stream import events
from clients.llm_client import LLMReply
from contracts.tools import ChatRequest, ChatResponse, ToolCall
from tests.test_agent import FakeDotNet, user
from tests.test_assistant_orchestrator import FORECAST, KPI, Model, turn

RELEASE = threading.Event()  # set at the end of each test, so no worker thread outlives it


class Hangs:
    """A model call that ignores its time limit (a runtime that never answers)."""

    model = "hangs"

    def __init__(self, first=None):
        self.first = list(first or [])

    def complete(self, system, messages, tools, time_limit=None):
        if self.first:
            return self.first.pop(0)
        RELEASE.wait(5)
        return LLMReply(text="Too late.")


def ask(llm, dotnet=None, message="How were sales today?", lang="en", progress=None, **config):
    config = {"deadline_s": 1.2, "reserve_s": 0.0, "hard_grace_s": 0.2, **config}  # a call needs 1 s left to start
    agent = Agent(llm, dotnet or FakeDotNet(), AgentConfig(**config))
    req = ChatRequest(conversation_id="c", message=message, user=user(language=lang, **_perms()))
    started = time.monotonic()
    resp = agent.chat(req, progress)
    return resp, agent.last_trace, time.monotonic() - started


def _perms():
    return {"permissions": ["analytics.read", "forecast.read", "purchasing.create"]}


def teardown_function():
    RELEASE.set()
    time.sleep(0.05)
    RELEASE.clear()


def test_a_model_call_that_overruns_is_cut_at_the_wall_with_the_fixed_reply():
    resp, trace, took = ask(Hangs())
    assert trace.llm_calls == [] and 1.2 <= took < 2.5  # the call started and never came back: the wall answered
    assert resp.text == FALLBACK_TEXT["deadline"]["en"]
    assert "turn_deadline" in trace.error_codes and trace.outcome == "fallback:deadline"


def test_the_wall_reply_is_in_arabic_for_an_arabic_user():
    resp, _, _ = ask(Hangs(), message="كم المبيعات اليوم؟", lang="ar")
    assert resp.text == FALLBACK_TEXT["deadline"]["ar"]


def test_no_progress_is_reported_after_the_turn_has_answered():
    seen = []
    resp, _, _ = ask(Hangs(), progress=seen.append)
    count = len(seen)
    RELEASE.set()  # the abandoned call returns now; its turn must stay silent
    time.sleep(0.2)
    assert len(seen) == count


def test_a_draft_in_flight_at_the_wall_is_reported_as_maybe_created():
    class SlowDraft(FakeDotNet):
        def call_tool(self, method, endpoint, args, user_token, tenant_id=None, timeout=None, idempotency_key=None):
            RELEASE.wait(5)  # .NET may create it after we stop waiting
            return {"draft_id": "PR-1"}

    draft = ToolCall(
        id="d",
        name="create_purchase_request_draft",
        arguments={"branch_id": "3", "lines": [{"item_id": "m", "qty": 2}]},
    )
    resp, trace, took = ask(
        Hangs([LLMReply(tool_calls=[draft])]), SlowDraft(), message="Create a purchase request for 2 of m"
    )
    assert took < 2.5 and "turn_deadline" in trace.error_codes
    assert "may have been created" in resp.text and "check your drafts" in resp.text


def test_the_wall_keeps_the_specialists_findings_that_were_already_checked():
    def hang(messages):
        RELEASE.wait(5)
        return LLMReply(text="late")

    started = time.monotonic()
    resp, trace, _ = turn(
        Model([FORECAST], [4380.0], specialist={KPI: hang}),
        deadline_s=2.5,
        reserve_s=0.0,
        hard_grace_s=0.3,
        synthesis_reserve_s=0.0,
    )
    assert time.monotonic() - started < 4.0
    assert "4,380" in resp.text and FALLBACK_TEXT["deadline_partial"]["en"] in resp.text
    assert "turn_deadline" in trace.error_codes and trace.outcome == "answered"
    assert resp.evidence_refs  # the shown value keeps its evidence


def test_when_time_runs_out_before_the_merge_the_checked_findings_come_with_the_message():
    class SlowMerge(Model):
        def complete(self, system, messages, tools, time_limit=None):
            if not tools:  # the merge: never answers in time
                RELEASE.wait(5)
            return super().complete(system, messages, tools, time_limit)

    resp, trace, _ = turn(
        SlowMerge([KPI, FORECAST], [151230.0, 4380.0]), deadline_s=2.5, reserve_s=0.0, hard_grace_s=0.3
    )
    assert "151,230" in resp.text and "4,380" in resp.text
    assert FALLBACK_TEXT["deadline_partial"]["en"] in resp.text


def test_a_turn_that_finishes_in_time_is_untouched():
    resp, trace, _ = ask(Hangs([LLMReply(text="Hello.")]), deadline_s=5.0)
    assert resp.text == "Hello." and "turn_deadline" not in trace.error_codes


def test_the_stream_ends_with_an_answer_even_if_the_turn_never_returns():
    def never(progress):
        RELEASE.wait(5)
        return ChatResponse(conversation_id="c", text="late")

    started = time.monotonic()
    out = list(events(never, ping_s=0.1, give_up_s=0.3, late=lambda: ChatResponse(conversation_id="c", text="stop")))
    assert time.monotonic() - started < 1.5
    assert out[-1].startswith("event: answer") and '"stop"' in out[-1]


def test_an_interrupt_in_the_turn_reaches_the_caller_not_the_fixed_reply():
    import pytest

    class Interrupted:
        model = "x"

        def complete(self, *a, **k):
            raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        ask(Interrupted())


def test_nothing_starts_after_the_turn_has_answered_not_even_a_draft():
    """The abandoned worker comes back after the wall and asks for a draft: it is refused, .NET is never called."""
    fake = FakeDotNet()
    draft = ToolCall(
        id="d",
        name="create_purchase_request_draft",
        arguments={"branch_id": "3", "lines": [{"item_id": "m", "qty": 2}]},
    )

    class LateDraft:
        model = "late"

        def complete(self, system, messages, tools, time_limit=None):
            RELEASE.wait(5)  # past the wall
            return LLMReply(tool_calls=[draft])

    resp, _, _ = ask(LateDraft(), fake, message="Create a purchase request for 2 of m")
    RELEASE.set()
    time.sleep(0.3)  # the worker now asks for the draft
    assert fake.calls == [] and "may have been created" not in resp.text
