"""The forecast branch's asynchronous /internal/runs queue and the assistant's chat (plain and streamed) live in one
app (app/main.py). A run that is in progress must not hold up, or be held up by, a chat turn: they share the process,
not a lock, a client or a queue."""

import json
import threading
import time

import pytest
from fastapi.testclient import TestClient

import app.main as main
from app.settings import Settings
from clients.llm_client import LLMReply, ScriptedLLM
from contracts.tools import ChatRequest, ToolCall
from tests.test_agent import FakeDotNet, user

KEY = {"X-Internal-Key": "dev-internal-key"}
KPI = ToolCall(id="1", name="get_kpis", arguments={"period": "this_month"})
REPLIES = [LLMReply(tool_calls=[KPI]), LLMReply(text="Net sales were {{ev:1}}.")]


class Closing(FakeDotNet):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return None


@pytest.fixture
def api(monkeypatch, tmp_path):
    monkeypatch.setattr(main, "tenant_client", lambda *a, **k: Closing())
    monkeypatch.setattr(main, "llm_for", lambda *a, **k: ScriptedLLM(list(REPLIES)))
    main.app.dependency_overrides[main.get_settings] = lambda: Settings(cache_dir=str(tmp_path))
    yield TestClient(main.app)
    main.app.dependency_overrides.clear()


def _chat(api, path, tenant):
    body = ChatRequest(conversation_id="c", message="sales?", user=user(tenant_id=tenant)).model_dump(mode="json")
    return api.post(path, json=body, headers=KEY)


def _wait(api, url, wanted, seconds=10.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        state = api.get(url, headers=KEY).json()
        if state["status"] in wanted:
            return state
        time.sleep(0.02)
    raise AssertionError(f"{url} never reached {wanted}")


def test_chat_and_streamed_chat_answer_while_a_run_is_in_progress(api, monkeypatch):
    started, release = threading.Event(), threading.Event()

    def blocked_run(settings, tenant, body, run_id):  # a run that takes as long as the test lets it
        started.set()
        assert release.wait(30)
        return {"tenant_id": tenant, "run_id": run_id, "status": "ok"}

    monkeypatch.setattr(main, "_run", blocked_run)
    posted = api.post("/internal/runs", headers=KEY, json={"tenant_id": "coexist-a", "publish": False})
    try:
        assert posted.status_code == 202 and started.wait(10)
        url = posted.json()["status_url"]
        assert api.get(url, headers=KEY).json()["status"] == "running"
        for tenant in ("coexist-a", "coexist-b"):  # the run's own tenant and another one
            plain = _chat(api, "/internal/chat", tenant)
            assert plain.status_code == 200 and "1,000" in plain.json()["text"]
            streamed = _chat(api, "/internal/chat/stream", tenant)
            assert streamed.status_code == 200 and streamed.headers["content-type"].startswith("text/event-stream")
            events = [b for b in streamed.text.split("\n\n") if b.startswith("event: answer")]
            assert len(events) == 1 and "1,000" in json.loads(events[0].split("data: ", 1)[1])["text"]
        assert api.get(url, headers=KEY).json()["status"] == "running"  # chatting did not end or disturb the run
        again = api.post("/internal/runs", headers=KEY, json={"tenant_id": "coexist-a", "publish": False})
        assert again.status_code == 409  # the queue's own rule is unchanged: one run per tenant
    finally:
        release.set()
    done = _wait(api, url, ("finished", "failed"))
    assert done["status"] == "finished" and done["result"]["run_id"] == posted.json()["run_id"]


def test_a_failing_run_does_not_break_the_next_chat_turn(api, monkeypatch):
    def broken(settings, tenant, body, run_id):
        raise RuntimeError("engine crashed")

    monkeypatch.setattr(main, "_run", broken)
    posted = api.post("/internal/runs", headers=KEY, json={"tenant_id": "coexist-c", "publish": False})
    assert posted.status_code == 202
    assert _wait(api, posted.json()["status_url"], ("failed",))["status"] == "failed"
    assert _chat(api, "/internal/chat", "coexist-c").json()["text"].startswith("Net sales were")
