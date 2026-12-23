"""The native Ollama adapter (/api/chat): the context window is set per request (fixes G8 in code), tool calls are
parsed, and the context check can't be fooled by the prompt cache. Fake HTTP; no model."""

import json
from typing import Any

import httpx
import pytest

from clients.llm_client import LLMError, get_llm
from clients.ollama_llm import OllamaLLM
from contracts.tools import ToolCall


def reply(message: dict[str, Any], done_reason: str = "stop", **extra: Any) -> httpx.Response:
    body = {
        "model": "m",
        "message": message,
        "done": True,
        "done_reason": done_reason,
        "prompt_eval_count": 177,
        "eval_count": 19,
        **extra,
    }
    return httpx.Response(200, json=body)


def runtime(*answers: Any, show: dict[str, Any] | None = None):
    sent: list[tuple[str, dict[str, Any]]] = []
    queue = list(answers)

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        body = json.loads(request.content) if request.content else {}
        sent.append((path, body))
        if path == "/api/show":
            return httpx.Response(200, json=show if show is not None else {"capabilities": ["completion", "tools"]})
        answer = queue.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    llm = OllamaLLM(model="m", client=httpx.Client(transport=httpx.MockTransport(handler)), num_ctx=16384)
    return llm, sent


def chats(sent):
    return [body for path, body in sent if path == "/api/chat"]


def test_the_context_window_and_options_are_sent_natively():
    from agent.tools.catalog import TOOLS

    llm, sent = runtime(reply({"role": "assistant", "content": "hi"}))
    llm.complete("SYS", [{"role": "user", "content": "q"}], TOOLS[:1])
    body = chats(sent)[0]
    assert body["options"] == {"num_ctx": 16384, "num_predict": 2048, "temperature": 0.2}
    assert body["think"] is False and body["stream"] is False
    assert body["messages"][0] == {"role": "system", "content": "SYS"}
    assert body["tools"][0]["function"]["name"] == "get_kpis"


def test_tool_calls_are_parsed_and_tool_results_name_their_tool():
    call = {"id": "call_x1", "function": {"index": 0, "name": "get_kpis", "arguments": {"period": "today"}}}
    llm, sent = runtime(
        reply({"role": "assistant", "content": "", "tool_calls": [call]}),
        reply({"role": "assistant", "content": "<think>x</think>Done."}),
    )
    r = llm.complete("s", [{"role": "user", "content": "q"}], [])
    assert r.stop_reason == "tool_use" and r.tool_calls == [
        ToolCall(id="call_x1", name="get_kpis", arguments={"period": "today"})
    ]
    assert r.usage["prompt_tokens"] == 177 and r.usage["completion_tokens"] == 19 and "latency_ms" in r.usage
    history = [
        {"role": "user", "content": "q"},
        {"role": "assistant", "content": "", "tool_calls": [c.model_dump() for c in r.tool_calls]},
        {"role": "tool", "tool_call_id": "call_x1", "content": "{}", "is_error": False},
        {"role": "system", "content": "injected"},
    ]
    assert llm.complete("s", history, []).text == "Done."
    out = chats(sent)[1]["messages"]
    assert [m["role"] for m in out] == ["system", "user", "assistant", "tool"]
    assert out[2]["tool_calls"] == [{"function": {"name": "get_kpis", "arguments": {"period": "today"}}}]
    assert out[3]["tool_name"] == "get_kpis"


def test_a_cut_off_tool_call_and_bad_arguments_are_errors():
    call = {"function": {"name": "get_kpis", "arguments": {"period": "today"}}}
    llm, _ = runtime(reply({"role": "assistant", "content": "", "tool_calls": [call]}, done_reason="length"))
    with pytest.raises(LLMError):
        llm.complete("s", [{"role": "user", "content": "q"}], [])
    llm, _ = runtime(
        reply({"role": "assistant", "content": "", "tool_calls": [{"function": {"name": "x", "arguments": "{oops"}}]})
    )
    with pytest.raises(LLMError):
        llm.complete("s", [{"role": "user", "content": "q"}], [])


def test_a_missing_model_is_not_retried_and_a_dead_runtime_is():
    llm, sent = runtime(httpx.Response(404, json={"error": "model 'm' not found"}))
    with pytest.raises(LLMError) as err:
        llm.complete("s", [{"role": "user", "content": "q"}], [])
    assert not err.value.retryable and len(chats(sent)) == 1
    llm, sent = runtime(httpx.ConnectError("refused"), httpx.ConnectError("refused"))
    with pytest.raises(LLMError):
        llm.complete("s", [{"role": "user", "content": "q"}], [])
    assert len(chats(sent)) == 2


def test_a_cloud_model_is_refused_before_any_data_is_sent():
    llm, sent = runtime(reply({"role": "assistant", "content": "hi"}), show={"remote_host": "https://ollama.com:443"})
    with pytest.raises(LLMError, match="cloud"):
        llm.complete("s", [{"role": "user", "content": "secret sales"}], [])
    assert chats(sent) == []


def test_the_context_check_starts_each_prompt_with_a_new_token():
    llm, sent = runtime(
        reply({"role": "assistant", "content": "OK"}, prompt_eval_count=10_500),
        reply({"role": "assistant", "content": "OK"}, prompt_eval_count=2050),
    )
    assert llm.check_context(min_tokens=8192).ok
    check = llm.check_context(min_tokens=8192)
    assert not check.ok and check.prompt_tokens == 2050
    first, second = chats(sent)
    assert first["messages"][0]["content"] != second["messages"][0]["content"]  # no prompt-cache reuse
    assert first["options"]["num_ctx"] == 16384 and len(first["messages"][-1]["content"]) >= 4 * 8192


@pytest.mark.parametrize(
    "provider, base_url, native",
    [
        ("ollama", "", True),
        ("ollama", "http://localhost:11434/v1", True),
        ("local", "", True),
        ("local", "http://gpu:8000/v1", False),
        ("vllm", "http://localhost:8000/v1", False),
    ],
)
def test_ollama_uses_the_native_api_and_other_runtimes_the_openai_one(provider, base_url, native):
    llm = get_llm(provider, "m", base_url=base_url)
    assert isinstance(llm, OllamaLLM) is native
    if native:
        assert llm.base_url == "http://localhost:11434"


def test_a_cut_context_says_the_models_own_maximum():
    info = {"model_info": {"gemma2.context_length": 8192}, "capabilities": ["completion"]}
    llm, _ = runtime(reply({"role": "assistant", "content": "OK"}, prompt_eval_count=4099), show=info)
    check = llm.check_context(min_tokens=8192)
    assert not check.ok and check.model_max == 8192 and "maximum context is 8192" in check.detail()
