"""No cache, history, prompt, trace or log line mixes tenants: one Agent serving two tenants one after the other."""

import json
import logging
from datetime import datetime, timezone

from agent import calendar_stub
from agent.audit import audit_record
from agent.context import BranchFacts, StaticFacts
from agent.loop import Agent, AgentConfig
from clients.llm_client import LLMReply, ScriptedLLM
from contracts.tools import ChatRequest, ToolCall
from tests.test_agent import FakeDotNet, user

NOW = datetime(2026, 12, 24, 9, 0, tzinfo=timezone.utc)


def test_the_second_tenant_never_sees_the_first(caplog):
    facts = StaticFacts(
        {
            "3": BranchFacts(branch_id="3", name="AlphaCafe-Olaya"),
            "7": BranchFacts(branch_id="7", name="BetaBakery-Malqa"),
        }
    )
    seen: list[str] = []

    class Spy(ScriptedLLM):
        def complete(self, system, messages, tools, time_limit=None):
            seen.append(system + json.dumps(messages, ensure_ascii=False))
            return super().complete(system, messages, tools, time_limit)

    llm = Spy([LLMReply(text="ok")] * 4)
    agent = Agent(
        llm,
        FakeDotNet(),
        AgentConfig(context_reads=False),
        facts=facts,
        now=lambda: NOW,
        calendar_service=calendar_stub,
    )
    first = user(tenant_id="alpha", user_id="u1", branch_ids=["3"])
    second = user(tenant_id="beta", user_id="u2", branch_ids=["7"])
    history = [{"role": "user", "content": "AlphaSecret-5521"}, {"role": "assistant", "content": "noted"}]
    with caplog.at_level(logging.DEBUG):
        agent.chat(ChatRequest(conversation_id="c1", message="hello", user=first, history=history))
        trace_one = agent.last_trace
        agent.chat(ChatRequest(conversation_id="c2", message="hello", user=second))
        trace_two = agent.last_trace
    assert "AlphaCafe-Olaya" in seen[0] and "AlphaSecret-5521" in seen[0]
    assert not any(w in seen[1] for w in ("AlphaCafe", "AlphaSecret", "alpha")) and "BetaBakery-Malqa" in seen[1]
    assert trace_one.tenant_id == "alpha" and trace_two.tenant_id == "beta"
    assert trace_one.conversation != trace_two.conversation
    assert audit_record(second, trace_two)["tenant_id"] == "beta"
    lines = [r.getMessage() for r in caplog.records if r.name == "brancheye.assistant.audit"]
    assert len(lines) == 2 and "alpha" not in lines[1] and "beta" not in lines[0]


def test_the_tool_call_carries_only_the_users_own_tenant_and_token():
    calls = FakeDotNet()
    llm = ScriptedLLM(
        [
            LLMReply(
                tool_calls=[ToolCall(id="1", name="get_kpis", arguments={"period": "today", "tenant_id": "alpha"})]
            ),
            LLMReply(tool_calls=[ToolCall(id="2", name="get_kpis", arguments={"period": "today"})]),
            LLMReply(text="ok"),
        ]
    )
    agent = Agent(llm, calls, AgentConfig(context_reads=False), now=lambda: NOW)
    agent.chat(ChatRequest(conversation_id="c", message="sales?", user=user(tenant_id="beta", user_token="beta-jwt")))
    assert set(calls.tenants) == {"beta"} and {c[3] for c in calls.calls} == {"beta-jwt"}
    assert "alpha" not in json.dumps(calls.calls)  # the model's tenant_id never went to .NET
