"""Self-hosted LLM adapter for the OpenAI-compatible Chat Completions API: vLLM (production GPU) and llama.cpp.
Ollama goes through its native API instead (clients/ollama_llm.py), because its /v1 ignores the context size.
Also holds what both share: tool schemas, the context check and the retry loop. Only `httpx` (no vendor SDK);
there is no paid fallback.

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
import uuid
from dataclasses import dataclass
from typing import Any

import httpx

from clients.llm_client import LLMError, LLMReply
from contracts.tools import ToolCall, ToolSpec

log = logging.getLogger(__name__)

DEFAULT_BASE_URL = "http://localhost:11434/v1"
# 3-bit Unsloth GGUF of Qwen/Qwen3.8-27B (13.1 GB): fits a 24 GB Mac's GPU budget with room for context.
DEFAULT_MODEL = "hf.co/unsloth/Qwen3.8-27B-GGUF:UD-Q3_K_XL"
MIN_TRY_S = 0.5  # no request starts with less time than this
CONTEXT_FILLER = "Branch sales were steady across the week. "
_THINK = re.compile(r"<think>.*?(</think>|$)", re.DOTALL)


@dataclass(frozen=True)
class ContextCheck:
    ok: bool
    prompt_tokens: int  # what the runtime says it processed
    min_tokens: int
    sent_chars: int
    model_max: int | None = None  # the model's own maximum context, when the runtime tells (Ollama)

    def detail(self) -> str:
        text = f"kept {self.prompt_tokens} prompt tokens (needs >= {self.min_tokens})"
        if not self.ok and self.model_max:
            text += f"; this model's maximum context is {self.model_max}"
        return text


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
    text = strip_thinking(msg.get("content") or "")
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
        client: httpx.Client | None = None,
        **_ignored: Any,
    ):
        # `**_ignored` takes provider-specific options (e.g. Anthropic's effort/fallbacks) without failing.
        # The context window is set in the runtime, not per request: Ollama's OpenAI-compatible /v1 ignores
        # `options.num_ctx` (Phase 0 evidence v1-context.txt). Use OLLAMA_CONTEXT_LENGTH, a Modelfile or vLLM's
        # --max-model-len, and `check_context()` to verify (docs/LOCAL_MODELS.md).
        self.model = model or DEFAULT_MODEL
        self.base_url = (base_url or DEFAULT_BASE_URL).rstrip("/")
        self.max_tokens = max_tokens
        self.temperature = temperature
        self.think = think
        self.timeout = timeout
        self.max_retries = max_retries
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        self.client = client or httpx.Client(timeout=timeout, headers=headers)

    def complete(
        self,
        system: str,
        messages: list[dict[str, Any]],
        tools: list[ToolSpec],
        time_limit: float | None = None,
    ) -> LLMReply:
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": to_api_messages(system, messages),
            "max_tokens": self.max_tokens,
            "temperature": self.temperature,
            "stream": False,
            # Thinking off by default: much faster on local hardware; numbers come from tools anyway.
            "reasoning_effort": "medium" if self.think else "none",
        }
        if tools:
            payload["tools"] = to_api_tools(tools)
            payload["tool_choice"] = "auto"
        started = time.perf_counter()
        reply = parse_reply(self._send(payload, time_limit))
        reply.usage["latency_ms"] = int((time.perf_counter() - started) * 1000)
        log.info("llm model=%s stop=%s usage=%s", reply.model, reply.stop_reason, json.dumps(reply.usage))
        return reply

    def _send(self, payload: dict[str, Any], time_limit: float | None) -> dict[str, Any]:
        return post_chat(
            self.client,
            f"{self.base_url}/chat/completions",
            payload,
            model=self.model,
            base_url=self.base_url,
            timeout=self.timeout,
            max_retries=self.max_retries,
            time_limit=time_limit,
        )

    def check_context(self, min_tokens: int = 8192, time_limit: float | None = None) -> ContextCheck:
        """Does the runtime keep a prompt of `min_tokens`? One long prefill: run it once after the runtime starts
        (scripts/check_llm_context.py, the eval, `python -m tools.models test`), not on every health check."""
        system, filler = context_probe(min_tokens)
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": filler}],
            "max_tokens": 4,
            "temperature": 0,
            "stream": False,
            "reasoning_effort": "none",
        }
        body = self._send(payload, time_limit)
        raw = (body.get("usage") or {}).get("prompt_tokens")
        return context_result(raw, min_tokens, filler)


def context_probe(min_tokens: int) -> tuple[str, str]:
    """(system, user) for the context check: ~1.3 × min_tokens of filler (6 characters per token wanted). The system
    line starts with a new id, so no runtime can reuse a cached prefix and report fewer tokens than it received."""
    filler = CONTEXT_FILLER * (6 * min_tokens // len(CONTEXT_FILLER) + 1)
    return f"Check {uuid.uuid4().hex}. Reply with OK.", filler + "\nReply with OK."


def context_result(prompt_tokens: Any, min_tokens: int, filler: str) -> ContextCheck:
    tokens = prompt_tokens if isinstance(prompt_tokens, int) else 0
    return ContextCheck(ok=tokens >= min_tokens, prompt_tokens=tokens, min_tokens=min_tokens, sent_chars=len(filler))


def post_chat(
    client: httpx.Client,
    url: str,
    payload: dict[str, Any],
    *,
    model: str,
    base_url: str,
    timeout: float,
    max_retries: int,
    time_limit: float | None,
) -> dict[str, Any]:
    """POST one chat request; retry transient failures while the time limit allows."""
    end = None if time_limit is None else time.monotonic() + time_limit
    err = LLMError("no time left for the local LLM", retryable=False)
    for attempt in range(max_retries + 1):
        per_try = timeout if end is None else min(timeout, end - time.monotonic())
        if per_try < MIN_TRY_S:
            raise err
        try:
            res = client.post(url, json=payload, timeout=per_try)
        except httpx.TimeoutException as exc:
            err = LLMError("the local LLM timed out", retryable=True)
            err.__cause__ = exc
        except httpx.HTTPError as exc:
            err = LLMError(f"could not reach the local LLM at {base_url}", retryable=True)
            err.__cause__ = exc
        else:
            if res.status_code == 200:
                try:
                    body = res.json()
                except ValueError:  # a proxy's HTML page, an empty body: not an answer, ask again
                    body = None
                if isinstance(body, dict):
                    return body
                err = LLMError("the local LLM returned an unreadable answer", retryable=True)
                if attempt == max_retries:
                    raise err
                continue
            if res.status_code == 404:
                raise LLMError(f"model '{model}' is not available on the local runtime", retryable=False)
            err = LLMError(f"the local LLM returned an error ({res.status_code})", retryable=res.status_code >= 500)
            log.error("local LLM error %s", res.status_code)  # never the body: it can echo the prompt
            if not err.retryable:
                raise err
        if attempt == max_retries:
            raise err
    raise AssertionError("unreachable")


def strip_thinking(text: str) -> str:
    """Reasoning models may put their thinking inline; it is never shown to the user."""
    return _THINK.sub("", text).strip()
