"""Phase 1: the Anthropic adapter, tested against a fake SDK client (no network, no API key).

These tests pin the request shape we send and how replies, refusals and errors are handled.
A live smoke test against the real API is still needed once credentials exist (see scripts/llm_smoke.py).
"""

import json
from types import SimpleNamespace

import anthropic
import httpx2
import pytest
from pydantic import BaseModel

from agent.loop import FALLBACK_TEXT, Agent
from agent.tools.catalog import BY_NAME, TOOLS
from clients.anthropic_llm import AnthropicLLM, replay_blocks, strict_schema, to_api_messages
from clients.llm_client import LLMError, get_llm
from contracts.tools import ChatRequest, ToolSpec, UserContext


# ---------------------------------------------------------------- fake SDK
class Block(BaseModel):
    model_config = {"extra": "allow"}
    type: str


def resp(blocks, stop="end_turn", model="claude-sonnet-5-5"):
    return SimpleNamespace(
        content=[Block(**b) for b in blocks],
        stop_reason=stop,
        model=model,
        usage=SimpleNamespace(model_dump=lambda: {"input_tokens": 10, "output_tokens": 5}),
    )


class FakeMessages:
    def __init__(self, replies):
        self.replies = list(replies)
        self.requests = []

    def create(self, **params):
        self.requests.append(json.loads(json.dumps(params)))  # snapshot: later mutation can't hide bugs
        r = self.replies.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


def fake_llm(replies, **kw):
    msgs = FakeMessages(replies)
    client = SimpleNamespace(beta=SimpleNamespace(messages=msgs))
    return AnthropicLLM(client=client, **kw), msgs


class FakeDotNet:
    def __init__(self):
        self.calls = []

    def call_tool(self, method, endpoint, args, user_token, tenant_id=None, timeout=None):
        self.calls.append((endpoint, args, tenant_id))
        return {"net_sales": 1000.0, "unit": "SAR", "period": "this_month"}


def user(**kw):
    base = dict(
        tenant_id="t",
        user_id="u",
        role="branch_manager",
        branch_ids=["3"],
        permissions=["analytics.read"],
        language="en",
        user_token="jwt",
    )
    return UserContext(**{**base, **kw})


def chat(llm, msg="sales?", **ukw):
    fake = FakeDotNet()
    r = Agent(llm, fake).chat(ChatRequest(conversation_id="c", message=msg, user=user(**ukw)))
    return r, fake


def status_error(cls, code):
    req = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
    return cls(message="x", response=httpx2.Response(code, request=req), body=None)


# ---------------------------------------------------------------- request shape
def test_request_uses_sonnet_strict_tools_auto_choice_and_fallbacks():
    llm, msgs = fake_llm([resp([{"type": "text", "text": "hi"}])])
    llm.complete("SYS", [{"role": "user", "content": "hello"}], TOOLS[:2])
    p = msgs.requests[0]
    assert p["model"] == "claude-sonnet-5-5"
    assert p["tool_choice"] == {"type": "auto"}  # forced tool choice is a 400 on Sonnet 5.5
    assert all(t["strict"] is True for t in p["tools"])
    assert p["output_config"] == {"effort": "medium"}
    assert p["fallbacks"] == "default" and p["betas"] == ["server-side-fallback-2026-07-01"]
    assert "thinking" not in p and "temperature" not in p  # both rejected / unneeded on Sonnet 5.5
    assert p["system"] == [{"type": "text", "text": "SYS"}]


def test_fallbacks_can_be_turned_off():
    llm, msgs = fake_llm([resp([{"type": "text", "text": "hi"}])], fallbacks=False)
    llm.complete("S", [{"role": "user", "content": "x"}], [])
    assert "fallbacks" not in msgs.requests[0] and "betas" not in msgs.requests[0] and "tools" not in msgs.requests[0]


def test_strict_schema_drops_unsupported_rules_and_keeps_them_in_description():
    for t in TOOLS:
        s = json.dumps(strict_schema(t.input_schema))
        for kw in ('"minimum"', '"maximum"', '"maxLength"', '"pattern"', '"minItems"', '"exclusiveMinimum"'):
            assert kw not in s, (t.name, kw)
    s = strict_schema(BY_NAME["get_sales_breakdown"].input_schema)
    assert s["additionalProperties"] is False and "maximum=50" in s["properties"]["top"]["description"]
    lines = strict_schema(BY_NAME["create_purchase_request_draft"].input_schema)["properties"]["lines"]
    assert lines["items"]["additionalProperties"] is False
    # the gateway's own schema is untouched
    assert BY_NAME["get_sales_breakdown"].input_schema["properties"]["top"]["maximum"] == 50


def test_messages_conversion_groups_parallel_tool_results():
    out = to_api_messages(
        [
            {"role": "user", "content": "q"},
            {
                "role": "assistant",
                "content": "",
                "tool_calls": [{"id": "a", "name": "x", "arguments": {}}, {"id": "b", "name": "y", "arguments": {}}],
            },
            {"role": "tool", "tool_call_id": "a", "content": "1"},
            {"role": "tool", "tool_call_id": "b", "content": "2", "is_error": True},
            {"role": "system", "content": "ignored"},
        ]
    )
    assert [m["role"] for m in out] == ["user", "assistant", "user"]
    assert [b["tool_use_id"] for b in out[2]["content"]] == ["a", "b"] and out[2]["content"][1]["is_error"]


# ---------------------------------------------------------------- the tool loop end to end
def test_tool_loop_replays_thinking_blocks_unchanged():
    thinking = {"type": "thinking", "thinking": "", "signature": "sig-123"}
    tool_use = {"type": "tool_use", "id": "tu1", "name": "get_kpis", "input": {"period": "this_month"}}
    llm, msgs = fake_llm(
        [
            resp([thinking, tool_use], stop="tool_use"),
            resp([{"type": "text", "text": "Net sales this month are 1,000 SAR."}]),
        ]
    )
    r, fake = chat(llm)
    assert r.text.startswith("Net sales this month are 1,000 SAR.\nBasis:") and len(fake.calls) == 1
    second = msgs.requests[1]["messages"]
    assert second[1] == {"role": "assistant", "content": [thinking, tool_use]}
    assert second[2]["content"][0]["tool_use_id"] == "tu1"
    assert json.loads(second[2]["content"][0]["content"])["data"]["net_sales"] == "1000.0 {{ev:1}}"  # G7 tag


def test_gateway_denial_goes_back_as_tool_error():
    tool_use = {
        "type": "tool_use",
        "id": "tu1",
        "name": "get_kpis",
        "input": {"period": "this_month", "branch_id": "8"},
    }
    llm, msgs = fake_llm([resp([tool_use], stop="tool_use"), resp([{"type": "text", "text": "No access."}])])
    r, fake = chat(llm)
    assert fake.calls == []
    result = msgs.requests[1]["messages"][2]["content"][0]
    error = json.loads(result["content"])["error"]  # a fixed code + sentence, never upstream text (G4)
    assert result["is_error"] is True and error["code"] == "out_of_scope" and "outside" in error["message"]


def test_arabic_user_gets_arabic_fallback_text():
    llm, _ = fake_llm([resp([], stop="refusal")])
    r, _ = chat(llm, msg="وش صار؟", language="ar")
    assert r.text == FALLBACK_TEXT["refused"]["ar"]


# ---------------------------------------------------------------- refusals, truncation, fallbacks
def test_refusal_returns_fixed_text_not_partial_content():
    llm, _ = fake_llm([resp([{"type": "text", "text": "partial"}], stop="refusal")])
    r, _ = chat(llm)
    assert r.text == FALLBACK_TEXT["refused"]["en"]


def test_truncated_tool_call_is_not_executed():
    tool_use = {"type": "tool_use", "id": "tu1", "name": "get_kpis", "input": {}}
    llm, _ = fake_llm([resp([tool_use], stop="max_tokens")])
    r, fake = chat(llm)
    assert fake.calls == [] and r.text == FALLBACK_TEXT["unavailable"]["en"]


def test_empty_answer_is_reported_not_blank():
    llm, _ = fake_llm([resp([{"type": "thinking", "thinking": "", "signature": "s"}])])
    r, _ = chat(llm)
    assert r.text == FALLBACK_TEXT["empty"]["en"]


def test_mid_output_fallback_drops_declined_models_thinking_and_tool_use():
    blocks = [
        {"type": "thinking", "thinking": "", "signature": "old"},
        {"type": "tool_use", "id": "old", "name": "get_kpis", "input": {}},
        {"type": "text", "text": "Let me check. "},
        {"type": "fallback", "from": {"model": "a"}, "to": {"model": "b"}},
        {"type": "thinking", "thinking": "", "signature": "new"},
        {"type": "tool_use", "id": "new", "name": "get_kpis", "input": {"period": "today"}},
        {"type": "server_side_thing", "x": 1},
    ]
    kept = replay_blocks(blocks)
    assert [b.get("signature") or b.get("id") or b["type"] for b in kept] == ["text", "fallback", "new", "new"]
    llm, msgs = fake_llm([resp(blocks, stop="tool_use"), resp([{"type": "text", "text": "ok"}])])
    r, fake = chat(llm)
    assert len(fake.calls) == 1 and fake.calls[0][1]["period"] == "today"  # only the fallback model's call ran


# ---------------------------------------------------------------- provider errors
@pytest.mark.parametrize(
    "exc,retryable",
    [
        (status_error(anthropic.RateLimitError, 429), True),
        (status_error(anthropic.InternalServerError, 500), True),
        (status_error(anthropic.AuthenticationError, 401), False),
        (status_error(anthropic.BadRequestError, 400), False),
        (anthropic.APITimeoutError(request=httpx2.Request("POST", "https://api.anthropic.com/v1/messages")), True),
        (anthropic.APIConnectionError(request=httpx2.Request("POST", "https://api.anthropic.com/v1/messages")), True),
    ],
)
def test_provider_errors_become_llm_errors(exc, retryable):
    llm, _ = fake_llm([exc])
    with pytest.raises(LLMError) as info:
        llm.complete("S", [{"role": "user", "content": "x"}], [])
    assert info.value.retryable is retryable


def test_missing_credentials_give_llm_error_not_crash(monkeypatch):
    for var in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_PROFILE", "ANTHROPIC_CONFIG_DIR"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("HOME", "/nonexistent-home-for-test")  # no stored profile either
    llm = AnthropicLLM(max_retries=0)
    with pytest.raises(LLMError) as info:
        llm.complete("S", [{"role": "user", "content": "x"}], [])
    assert not info.value.retryable and "credentials" in str(info.value)


def test_provider_outage_gives_friendly_answer_not_500():
    llm, _ = fake_llm([status_error(anthropic.InternalServerError, 503)])
    r, fake = chat(llm)
    assert r.text == FALLBACK_TEXT["unavailable"]["en"] and fake.calls == []


# ---------------------------------------------------------------- config
def test_get_llm_builds_anthropic_with_options(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key-not-real")
    llm = get_llm("anthropic", "", "", timeout=5.0, max_retries=1, effort="low")
    assert isinstance(llm, AnthropicLLM) and llm.model == "claude-sonnet-5-5" and llm.effort == "low"
    assert llm.client.max_retries == 1
    with pytest.raises(ValueError):
        get_llm("someone-else")


def test_toolspec_is_provider_neutral():
    assert "strict" not in ToolSpec.model_fields
