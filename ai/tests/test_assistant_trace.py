"""Request-level observability: one redacted trace per turn (route, tier, model, tokens, latency, tool calls)."""

import json
import logging

from agent.loop import Agent
from clients.llm_client import LLMReply, ScriptedLLM
from contracts.tools import ChatRequest, ToolCall
from tests.test_agent import FakeDotNet, user


def test_one_redacted_trace_per_turn(caplog):
    llm = ScriptedLLM(
        [
            LLMReply(
                tool_calls=[ToolCall(id="c1", name="get_kpis", arguments={"period": "this_month"})],
                usage={"prompt_tokens": 900, "completion_tokens": 30},
                model="qwen-test",
            ),
            LLMReply(
                text="Net sales this month are 1,000.",
                usage={"prompt_tokens": 950, "completion_tokens": 20},
                model="qwen-test",
            ),
        ]
    )
    agent = Agent(llm, FakeDotNet())
    with caplog.at_level(logging.INFO, logger="brancheye.assistant.trace"):
        agent.chat(ChatRequest(conversation_id="conv-secret-id", message="what are my sales?", user=user()))
    lines = [r.getMessage() for r in caplog.records if r.name == "brancheye.assistant.trace"]
    assert len(lines) == 1
    trace = json.loads(lines[0].split(" ", 1)[1])
    assert trace["route"] == "single_agent" and trace["outcome"] == "answered" and trace["model"] == "qwen-test"
    assert [c["prompt_tokens"] for c in trace["llm_calls"]] == [900, 950]
    assert trace["tool_calls"][0]["name"] == "get_kpis" and trace["tool_calls"][0]["status"] == "ok"
    assert trace["total_ms"] >= 0 and trace["tenant_id"] == "t"
    for secret in ("user-jwt", "conv-secret-id", "what are my sales", "1000.0"):
        assert secret not in lines[0]  # no token, no raw conversation id, no message text, no tool payload
    assert agent.last_trace is not None and agent.last_trace.request_id == trace["request_id"]
