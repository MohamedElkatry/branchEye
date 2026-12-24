"""Local (self-hosted) LLM adapter: request shape, reply parsing, errors. No model needed (fake HTTP)."""

import json

import httpx
import pytest

from agent.loop import Agent
from app.settings import Settings
from clients.llm_client import LLMError, get_llm
from clients.local_llm import DEFAULT_MODEL, LocalLLM, to_api_messages
from clients.ollama_llm import OllamaLLM
from contracts.tools import ChatRequest, UserContext
from tests.test_agent import FakeDotNet


def ok(message, finish="stop", usage=None):
    return httpx.Response(
        200,
        json={
            "model": "qwen",
            "choices": [{"message": message, "finish_reason": finish}],
            "usage": usage or {"prompt_tokens": 10, "completion_tokens": 5},
        },
    )


def llm_with(*responses):
    sent, queue = [], list(responses)

    def handler(request):
        sent.append(json.loads(request.content))
        r = queue.pop(0)
        if isinstance(r, Exception):
            raise r
        return r

    return LocalLLM(client=httpx.Client(transport=httpx.MockTransport(handler)), max_retries=1), sent


def tool_msg(name, args, cid="c1"):
    return {
        "role": "assistant",
        "content": "",
        "tool_calls": [{"id": cid, "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}],
    }


def test_local_is_the_default_provider_with_no_paid_fallback():
    s = Settings()
    assert s.llm_provider == "local" and s.llm_fallbacks is False
    llm = get_llm(s.llm_provider, s.llm_model, effort="medium", fallbacks=False)  # anthropic options ignored
    # Ollama goes through its native API, so the context size is set per request (G8)
    assert isinstance(llm, OllamaLLM) and llm.model == DEFAULT_MODEL and llm.base_url.endswith(":11434")


def test_request_has_system_tools_and_thinking_off():
    from agent.tools.catalog import TOOLS

    llm, sent = llm_with(ok({"content": "hi"}))
    llm.complete("SYS", [{"role": "user", "content": "q"}], TOOLS[:2])
    p = sent[0]
    assert p["messages"][0] == {"role": "system", "content": "SYS"}
    assert p["tools"][0]["type"] == "function" and p["tools"][0]["function"]["name"] == "get_kpis"
    assert p["tool_choice"] == "auto" and p["reasoning_effort"] == "none" and p["stream"] is False


def test_tool_call_parsed_and_think_tags_stripped():
    llm, _ = llm_with(
        ok(tool_msg("get_kpis", {"period": "this_month"}), finish="tool_calls"),
        ok({"content": "<think>secret</think>Net sales are 1,000."}),
    )
    r1 = llm.complete("s", [{"role": "user", "content": "q"}], [])
    assert r1.stop_reason == "tool_use" and r1.tool_calls[0].arguments == {"period": "this_month"}
    assert r1.usage["prompt_tokens"] == 10 and "latency_ms" in r1.usage
    r2 = llm.complete("s", [{"role": "user", "content": "q"}], [])
    assert r2.text == "Net sales are 1,000."


def test_neutral_messages_round_trip_to_openai_format():
    msgs = [
        {"role": "user", "content": "q"},
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [{"id": "c1", "name": "get_kpis", "arguments": {"period": "today"}}],
        },
        {"role": "tool", "tool_call_id": "c1", "content": "{}", "is_error": False},
        {"role": "system", "content": "injected"},
    ]
    out = to_api_messages("SYS", msgs)
    assert [m["role"] for m in out] == ["system", "user", "assistant", "tool"]  # stray system turn dropped
    assert json.loads(out[2]["tool_calls"][0]["function"]["arguments"]) == {"period": "today"}


def test_invalid_tool_json_and_truncated_tool_call_are_errors():
    bad = {
        "role": "assistant",
        "content": "",
        "tool_calls": [{"id": "c", "type": "function", "function": {"name": "get_kpis", "arguments": "{oops"}}],
    }
    llm, _ = llm_with(ok(bad, "tool_calls"))
    with pytest.raises(LLMError):
        llm.complete("s", [{"role": "user", "content": "q"}], [])
    llm, _ = llm_with(ok(tool_msg("get_kpis", {"period": "today"}), finish="length"))
    with pytest.raises(LLMError):
        llm.complete("s", [{"role": "user", "content": "q"}], [])


def test_runtime_down_retries_then_agent_shows_unavailable():
    err = httpx.ConnectError("refused")
    llm, sent = llm_with(err, err)
    user = UserContext(
        tenant_id="t",
        user_id="u",
        role="r",
        branch_ids=["3"],
        permissions=["analytics.read"],
        language="ar",
        user_token="jwt",
    )
    resp = Agent(llm, FakeDotNet()).chat(ChatRequest(conversation_id="x", message="كم المبيعات؟", user=user))
    assert resp.text == "المساعد غير متاح مؤقتًا. حاول مرة ثانية بعد قليل." and len(sent) == 2


def test_missing_model_is_not_retried():
    llm, sent = llm_with(httpx.Response(404, json={"error": "model not found"}))
    with pytest.raises(LLMError) as e:
        llm.complete("s", [{"role": "user", "content": "q"}], [])
    assert not e.value.retryable and len(sent) == 1


def test_agent_loop_with_local_llm_keeps_gateway_scope():
    """The local model asks for another tenant and branch_ids: the gateway still forces the user's scope."""
    llm, _ = llm_with(
        ok(tool_msg("get_kpis", {"period": "this_month", "tenant_id": "other", "branch_ids": "3,5,8"}), "tool_calls"),
        ok({"content": "Net sales this month are 1000.0."}),
    )
    fake = FakeDotNet()
    user = UserContext(
        tenant_id="t",
        user_id="u",
        role="r",
        branch_ids=["3"],
        permissions=["analytics.read"],
        language="en",
        user_token="jwt",
    )
    resp = Agent(llm, fake).chat(ChatRequest(conversation_id="x", message="sales?", user=user))
    args = fake.calls[0][2]
    assert "tenant_id" not in args and args["branch_ids"] == "3" and fake.tenants == ["t"]
    assert resp.text.startswith("Net sales")


def test_an_unreadable_200_is_retried_and_then_an_llm_error():
    llm, sent = llm_with(httpx.Response(200, text="<html>loading</html>"), ok({"content": "Hello"}))
    assert llm.complete("s", [{"role": "user", "content": "hi"}], []).text == "Hello" and len(sent) == 2
    llm, _ = llm_with(*[httpx.Response(200, text="") for _ in range(5)])
    with pytest.raises(LLMError) as raised:
        llm.complete("s", [{"role": "user", "content": "hi"}], [])
    assert raised.value.retryable
