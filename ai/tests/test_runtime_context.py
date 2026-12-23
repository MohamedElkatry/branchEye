"""G8: the runtime's real context is checked, not assumed. Ollama's OpenAI-compatible /v1 ignores options.num_ctx
and silently cuts long prompts from the front (Phase 0 evidence v1-context.txt)."""

import json

import httpx

from clients.local_llm import LocalLLM


def runtime(prompt_tokens: int):
    sent = []

    def handler(request):
        sent.append(json.loads(request.content))
        body = {
            "model": "m",
            "choices": [{"message": {"content": "OK"}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": prompt_tokens, "completion_tokens": 1},
        }
        return httpx.Response(200, json=body)

    return LocalLLM(client=httpx.Client(transport=httpx.MockTransport(handler))), sent


def test_requests_no_longer_send_the_ignored_num_ctx_option():
    llm, sent = runtime(10)
    llm.complete("s", [{"role": "user", "content": "q"}], [])
    assert "options" not in sent[0]


def test_a_runtime_that_cuts_the_prompt_fails_the_check():
    llm, _ = runtime(2050)  # what Ollama's 4,096 default did to a 10,823-token prompt
    check = llm.check_context(min_tokens=8192)
    assert not check.ok and check.prompt_tokens == 2050 and check.min_tokens == 8192


def test_a_runtime_with_enough_context_passes():
    llm, sent = runtime(10_500)
    check = llm.check_context(min_tokens=8192)
    assert check.ok
    assert len(sent[0]["messages"][-1]["content"]) >= 4 * 8192  # sent clearly more than the minimum
    assert sent[0]["max_tokens"] <= 8 and "tools" not in sent[0]
