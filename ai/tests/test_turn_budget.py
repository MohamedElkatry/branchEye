"""G1: one deadline per turn; every LLM and .NET call gets only the time that is left (plan ASSISTANT_AGENTS.md)."""

import httpx
import pytest

from agent.budget import TurnBudget
from agent.loop import Agent, AgentConfig
from clients.dotnet_client import DotNetClient
from clients.llm_client import LLMError, LLMReply
from clients.local_llm import LocalLLM
from contracts.tools import ChatRequest, ToolCall
from tests.test_agent import FakeDotNet, user


class Clock:
    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t


def test_budget_gives_each_call_only_the_time_left():
    clock = Clock()
    budget = TurnBudget(45.0, reserve=2.0, clock=clock)
    assert budget.call_limit(cap=120.0) == pytest.approx(43.0)  # what is left, minus the reserve for the answer
    assert budget.call_limit(cap=10.0) == pytest.approx(10.0)  # or the call's own cap, if smaller
    clock.t += 40.0
    assert budget.call_limit(cap=120.0) == pytest.approx(3.0)
    clock.t += 3.5
    assert budget.call_limit(cap=120.0) is None  # below the floor: start nothing new


class SlowLLM:
    """Every call 'takes' 20 s on the fake clock and records the time limit it was given."""

    def __init__(self, clock: Clock) -> None:
        self.clock = clock
        self.limits: list[float | None] = []

    def complete(self, system, messages, tools, time_limit=None):
        self.limits.append(time_limit)
        self.clock.t += 20.0
        n = len(self.limits)
        args = {"period": "this_month", "branch_id": "3", "_n": n}  # "_n" is dropped by the gateway (undeclared)
        return LLMReply(tool_calls=[ToolCall(id=f"c{n}", name="get_kpis", arguments=args)])


def test_turn_stops_at_the_deadline_and_never_starts_a_call_after_it():
    clock = Clock()
    llm = SlowLLM(clock)
    agent = Agent(llm, FakeDotNet(), AgentConfig(deadline_s=45.0, reserve_s=2.0), clock=clock)
    resp = agent.chat(ChatRequest(conversation_id="x", message="q", user=user()))
    # calls start at 0 s (43 s usable), 20 s (23 s) and 40 s (3 s); at 60 s nothing is left, so no 4th call
    assert llm.limits == [pytest.approx(43.0), pytest.approx(23.0), pytest.approx(3.0)]
    assert "in time" in resp.text  # a fixed fallback, never invented content
    assert agent.last_trace is not None and "turn_deadline" in agent.last_trace.error_codes


def test_local_llm_never_waits_longer_than_its_time_limit():
    seen = []

    def handler(request):
        seen.append(request.extensions["timeout"]["read"])
        body = {"model": "m", "choices": [{"message": {"content": "hi"}, "finish_reason": "stop"}]}
        return httpx.Response(200, json=body)

    llm = LocalLLM(client=httpx.Client(transport=httpx.MockTransport(handler)), timeout=120.0)
    llm.complete("s", [{"role": "user", "content": "q"}], [], time_limit=7.5)
    assert 0 < seen[0] <= 7.5


def test_local_llm_does_not_retry_without_time_left():
    sent = []

    def handler(request):
        sent.append(request)
        raise httpx.ReadTimeout("slow", request=request)

    llm = LocalLLM(client=httpx.Client(transport=httpx.MockTransport(handler)), max_retries=5)
    with pytest.raises(LLMError):
        llm.complete("s", [{"role": "user", "content": "q"}], [], time_limit=0.0)
    assert sent == []  # no time at all: not even one request


def test_dotnet_tool_call_gets_the_time_limit():
    seen = []

    def handler(request):
        seen.append(request.extensions["timeout"]["read"])
        return httpx.Response(200, json={"net_sales": 1.0})

    http = httpx.Client(base_url="http://dotnet", transport=httpx.MockTransport(handler))
    client = DotNetClient(base_url="http://dotnet", service_token="s", tenant_id="t", http=http, timeout=60.0)
    client.call_tool("GET", "/ai/tools/kpis", {"period": "today"}, "jwt", tenant_id="t", timeout=4.0)
    assert 0 < seen[0] <= 4.0
