"""Phase 7: progress events and the C-031 fields. The stream ends with the JSON the plain endpoint returns, and nothing
about the data leaves before the answer is checked."""

import json
import time

import pytest
from fastapi.testclient import TestClient

import app.main as main
from agent.loop import Agent, AgentConfig
from app.settings import Settings
from app.stream import events
from clients.llm_client import LLMError, LLMReply, ScriptedLLM
from contracts.tools import ChatProgress, ChatRequest, ChatResponse, ToolCall
from tests.test_actions import ARGS, ASK, Server, call, chat
from tests.test_agent import FakeDotNet, user

KEY = {"X-Internal-Key": "dev-internal-key"}
KPI = ToolCall(id="1", name="get_kpis", arguments={"period": "this_month"})
CALL_THEN_TAG = [LLMReply(tool_calls=[KPI]), LLMReply(text="Net sales were {{ev:1}}.")]


class Closing(FakeDotNet):
    """The client as the endpoint uses it, also once it closes its connections (the forecast branch adds that)."""

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return None


def parse(body):
    out = []
    for block in body.strip().split("\n\n"):
        if not block.startswith(":"):
            name, data = block.split("\n", 1)
            out.append((name.removeprefix("event: "), json.loads(data.removeprefix("data: "))))
    return out


@pytest.fixture
def post(monkeypatch, tmp_path):
    monkeypatch.setattr(main, "tenant_client", lambda *a, **k: Closing())

    def send(path, replies, key=KEY, tenant="t", **settings):
        monkeypatch.setattr(main, "llm_for", lambda *a, **k: ScriptedLLM(list(replies)))
        main.app.dependency_overrides[main.get_settings] = lambda: Settings(cache_dir=str(tmp_path), **settings)
        body = ChatRequest(conversation_id="c", message="sales?", user=user(tenant_id=tenant)).model_dump(mode="json")
        return TestClient(main.app).post(path, json=body, headers=key)

    yield send
    main.app.dependency_overrides.clear()


@pytest.mark.parametrize("details", [False, True])
def test_the_stream_ends_with_the_plain_endpoints_answer(post, details):
    plain = post("/internal/chat", CALL_THEN_TAG, assistant_response_details=details).json()
    res = post("/internal/chat/stream", CALL_THEN_TAG, assistant_response_details=details)
    got = parse(res.text)
    assert res.headers["content-type"].startswith("text/event-stream")
    assert [n for n, _ in got].count("answer") == 1 and got[-1] == ("answer", plain)
    assert "1,000" in plain["text"] and ("status" in plain) is details


def test_progress_says_what_is_being_done_and_never_what_was_found(post):
    got = parse(post("/internal/chat/stream", CALL_THEN_TAG).text)
    steps = [d for n, d in got if n == "progress"]
    assert [s["stage"] for s in steps] == ["reading", "thinking", "tool", "thinking", "checking"]
    assert steps[2] == {"stage": "tool", "tool": "get_kpis"}
    assert "1000" not in json.dumps(steps) and "sales?" not in json.dumps(steps)


def test_a_made_up_tool_name_is_not_repeated_to_the_user():
    seen = []
    llm = ScriptedLLM([LLMReply(tool_calls=[ToolCall(id="1", name="net_sales_were_999999", arguments={})])])
    Agent(llm, FakeDotNet()).chat(ChatRequest(conversation_id="c", message="q", user=user()), seen.append)
    assert "999999" not in str(seen) and any(s.stage == "tool" and s.tool is None for s in seen)


def test_the_stream_needs_the_key_and_a_valid_tenant(post):
    assert post("/internal/chat/stream", [], key={}).status_code == 401
    assert post("/internal/chat/stream", [], tenant="../x").status_code == 400


def test_a_broken_turn_still_ends_with_an_answer(post):
    got = parse(post("/internal/chat/stream", [LLMReply(text="")]).text)
    assert got[-1][0] == "answer" and got[-1][1]["text"]


def test_a_failing_listener_does_not_cost_the_answer():
    def broken(event):
        raise RuntimeError("gone")

    resp = Agent(ScriptedLLM([LLMReply(text="Hello.")]), FakeDotNet()).chat(
        ChatRequest(conversation_id="c", message="hi", user=user()), broken
    )
    assert resp.text == "Hello."


def test_a_quiet_turn_is_kept_alive_and_a_crash_closes_the_stream():
    def slow(progress):
        progress(ChatProgress(stage="thinking"))
        time.sleep(0.2)
        return ChatResponse(conversation_id="c", text="x")

    got = list(events(slow, ping_s=0.05))
    assert ": ping\n\n" in got and got[-1].startswith("event: answer")

    def crash(progress):
        raise SystemExit

    assert list(events(crash, ping_s=0.05)) == []


# ---------------------------------------------------------------- C-031 fields
def test_details_are_off_by_default_so_the_agreed_contract_is_unchanged(post):
    body = post("/internal/chat", CALL_THEN_TAG).json()
    assert set(body) == set(ChatResponse.model_fields) and not Settings().assistant_response_details


def details(server, replies, **kw):
    return chat(server, replies, response_details=True, **kw)[0]


def test_evidence_and_status_of_a_complete_answer():
    llm = ScriptedLLM(list(CALL_THEN_TAG))
    resp = Agent(llm, FakeDotNet(), AgentConfig(response_details=True)).chat(
        ChatRequest(conversation_id="c", message="sales?", user=user())
    )
    assert (resp.status, resp.error_code, resp.proposed_actions) == ("ok", None, [])
    assert [(e.value, e.tool) for e in resp.evidence] == [(1000.0, "get_kpis")]
    assert len(resp.evidence) == len(resp.evidence_refs)


def test_a_draft_is_a_proposed_action_even_when_the_model_failed():
    resp = details(Server(), [LLMReply(tool_calls=[call()]), LLMError("down", retryable=True)])
    assert [(a.id, a.state) for a in resp.proposed_actions] == [("PR-1", "created")]
    assert (resp.status, resp.error_code) == ("unavailable", "llm_unavailable")


@pytest.mark.parametrize(
    "server, replies, message, status",
    [
        (Server(), [LLMReply(text="Sales were 5,000.")], "sales?", "partial"),  # its number was removed
        (Server(503), [LLMReply(tool_calls=[call()]), LLMReply(text="It failed.")], ASK, "partial"),
        (Server(), [LLMReply(text="no", stop_reason="refusal")], "x", "refused"),
        (Server(), [LLMReply(text="Hello.")], "x" * 5000, "refused"),
        (Server(), [LLMReply(text="Hello.")], "hi", "ok"),
    ],
)
def test_the_status_says_how_complete_the_answer_is(server, replies, message, status):
    resp = details(server, replies, message=message)
    assert resp.status == status and ARGS
    assert (resp.error_code is None) or status != "ok"
