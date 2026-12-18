"""Local, self-hosted LLM adapter (default provider) for the provider-agnostic `LLMClient` interface.

Speaks the OpenAI-compatible Chat Completions API that every local runtime serves, so the same adapter runs:
  - Ollama      (dev, Mac):   BE_LLM_BASE_URL=http://localhost:11434/v1   (default)
  - llama.cpp   (dev):        BE_LLM_BASE_URL=http://localhost:8080/v1
  - vLLM        (prod, GPU):  BE_LLM_BASE_URL=http://<host>:8000/v1
Only `httpx` is used (no vendor SDK), and nothing leaves our own infrastructure. There is no paid fallback.

Neutral message format (same as the agent loop and the Anthropic adapter):
  {"role": "user", "content": str}
  {"role": "assistant", "content": str, "tool_calls": [{"id", "name", "arguments"}], ...}
  {"role": "tool", "tool_call_id": str, "content": str, "is_error": bool}

Security is unchanged: the Tool Gateway still validates every argument and forces tenant/branch scope,
whatever this model returns.
"""

from __future__ import annotations

import json
import logging
import re
import time
from typing import Any

import httpx

from clients.llm_client import LLMError, LLMReply
from contracts.tools import ToolCall, ToolSpec

log = logging.getLogger(__name__)

DEFAULT_BASE_URL = "http://localhost:11434/v1"
# 3-bit Unsloth GGUF of Qwen/Qwen3.8-27B (13.1 GB): fits a 24 GB Mac's GPU budget with room for context.
DEFAULT_MODEL = "hf.co/unsloth/Qwen3.8-27B-GGUF:UD-Q3_K_XL"
_THINK = re.compile(r"<think>.*?(</think>|$)", re.DOTALL)
_STOP = {"stop": "end_turn", "tool_calls": "tool_use", "length": "max_tokens", "content_filter": "refusal"}


def to_api_tools(tools: list[ToolSpec]) -> list[dict[str, Any]]:
    return [
        {"type": "function", "function": {"name": t.name, "description": t.description, "parameters": t.input_schema}}
        for t in tools
    ]


def to_api_messages(system: str, messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = [{"role": "system", "content": system}]
    for m in messages:
        role = m.get("role")
        if role == "user":
            out.append({"role": "user", "content": m["content"]})
        elif role == "assistant":
            msg: dict[str, Any] = {"role": "assistant", "content": m.get("content") or ""}
            if m.get("tool_calls"):
                msg["tool_calls"] = [
                    {
                        "id": c["id"],
                        "type": "function",
                        "function": {"name": c["name"], "arguments": json.dumps(c["arguments"], ensure_ascii=False)},
                    }
                    for c in m["tool_calls"]
                ]
            out.append(msg)
        elif role == "tool":
            out.append({"role": "tool", "tool_call_id": m["tool_call_id"], "content": str(m.get("content", ""))})
        # any other role is ignored: the loop never produces one, and history is filtered upstream
    return out


def parse_reply(body: dict[str, Any]) -> LLMReply:
    try:
        choice = body["choices"][0]
        msg = choice.get("message") or {}
    except (KeyError, IndexError, TypeError) as exc:
        raise LLMError("the local LLM returned an unexpected response", retryable=True) from exc
    finish = choice.get("finish_reason") or ""
    # Reasoning models may put their thinking inline; it is never shown to the user.
    text = _THINK.sub("", msg.get("content") or "").strip()
    calls: list[ToolCall] = []
    for i, c in enumerate(msg.get("tool_calls") or []):
        fn = c.get("function") or {}
        raw = fn.get("arguments") or "{}"
        try:
            args = json.loads(raw) if isinstance(raw, str) else raw
        except json.JSONDecodeError as exc:
            raise LLMError("the local LLM produced invalid tool arguments", retryable=True) from exc
        if not isinstance(args, dict) or not fn.get("name"):
            raise LLMError("the local LLM produced a malformed tool call", retryable=True)
        calls.append(ToolCall(id=c.get("id") or f"call_{i}", name=fn["name"], arguments=args))
    if finish == "length" and calls:
        # A tool call cut off by the token limit may have incomplete arguments: do not run it.
        raise LLMError("the model's reply was cut off while calling a tool", retryable=True)
    usage = {k: v for k, v in (body.get("usage") or {}).items() if isinstance(v, int)}
    stop = "tool_use" if calls else _STOP.get(finish, finish)
    return LLMReply(text=text, tool_calls=calls, usage=usage, stop_reason=stop, model=body.get("model", ""))


class LocalLLM:
    def __init__(
        self,
        model: str = DEFAULT_MODEL,
        base_url: str = DEFAULT_BASE_URL,
        api_key: str = "",
        *,
        timeout: float = 120.0,
        max_retries: int = 1,
        max_tokens: int = 2048,
        temperature: float = 0.2,
        think: bool = False,
        num_ctx: int = 16384,
        client: httpx.Client | None = None,
        **_ignored: Any,
    ):
        # `**_ignored` takes provider-specific options (e.g. Anthropic's effort/fallbacks) without failing.
        self.model = model or DEFAULT_MODEL
        self.base_url = (base_url or DEFAULT_BASE_URL).rstrip("/")
        self.max_tokens = max_tokens
        self.temperature = temperature
        self.think = think
        self.num_ctx = num_ctx
        self.max_retries = max_retries
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        self.client = client or httpx.Client(timeout=timeout, headers=headers)

    def complete(self, system: str, messages: list[dict[str, Any]], tools: list[ToolSpec]) -> LLMReply:
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": to_api_messages(system, messages),
            "max_tokens": self.max_tokens,
            "temperature": self.temperature,
            "stream": False,
            # Thinking off by default: much faster on local hardware; numbers come from tools anyway.
            "reasoning_effort": "medium" if self.think else "none",
            "options": {"num_ctx": self.num_ctx},  # Ollama: context window (ignored by other runtimes)
        }
        if tools:
            payload["tools"] = to_api_tools(tools)
            payload["tool_choice"] = "auto"
        url = f"{self.base_url}/chat/completions"
        for attempt in range(self.max_retries + 1):
            started = time.perf_counter()
            try:
                res = self.client.post(url, json=payload)
            except httpx.TimeoutException as exc:
                err = LLMError("the local LLM timed out", retryable=True)
                err.__cause__ = exc
            except httpx.HTTPError as exc:
                err = LLMError(f"could not reach the local LLM at {self.base_url}", retryable=True)
                err.__cause__ = exc
            else:
                if res.status_code == 200:
                    reply = parse_reply(res.json())
                    reply.usage["latency_ms"] = int((time.perf_counter() - started) * 1000)
                    log.info("llm model=%s stop=%s usage=%s", reply.model, reply.stop_reason, json.dumps(reply.usage))
                    return reply
                if res.status_code == 404:
                    raise LLMError(f"model '{self.model}' is not available on the local runtime", retryable=False)
                err = LLMError(f"the local LLM returned an error ({res.status_code})", retryable=res.status_code >= 500)
                log.error("local LLM error %s: %s", res.status_code, res.text[:500])
                if not err.retryable:
                    raise err
            if attempt == self.max_retries:
                raise err
        raise AssertionError("unreachable")
