"""Ollama through its native /api/chat (plan G8, fixed in code): the OpenAI-compatible /v1 ignores a per-request
context size, so a long prompt was cut from the front; /api/chat applies `options.num_ctx` (verified 23 Dec 2026).
Any installed Ollama model works: the name is the only setting.

Ollama also offers "cloud" models that run on ollama.com: a request to one would send tenant data off this machine,
so they are refused unless external models are allowed (BE_LLM_ALLOW_EXTERNAL, PDPL review first).
"""

from __future__ import annotations

import json
import logging
import re
import time
from dataclasses import replace
from typing import Any

import httpx

from clients.llm_client import LLMError, LLMReply
from clients.local_llm import (
    DEFAULT_MODEL,
    ContextCheck,
    context_probe,
    context_result,
    post_chat,
    strip_thinking,
    to_api_tools,
)
from contracts.tools import ToolCall, ToolSpec

log = logging.getLogger(__name__)
OLLAMA_URL = "http://localhost:11434"
CLOUD_NAME = re.compile(r"(?::|-)cloud$")
_DONE = {"stop": "end_turn", "length": "max_tokens"}


def to_ollama_messages(system: str, messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = [{"role": "system", "content": system}]
    names: dict[str, str] = {}  # tool call id -> tool name: Ollama names a tool result by its tool
    for m in messages:
        role = m.get("role")
        if role == "user":
            out.append({"role": "user", "content": m["content"]})
        elif role == "assistant":
            msg: dict[str, Any] = {"role": "assistant", "content": m.get("content") or ""}
            calls = m.get("tool_calls") or []
            if calls:
                msg["tool_calls"] = [{"function": {"name": c["name"], "arguments": c["arguments"]}} for c in calls]
                names.update({c["id"]: c["name"] for c in calls})
            out.append(msg)
        elif role == "tool":
            item: dict[str, Any] = {"role": "tool", "content": str(m.get("content", ""))}
            if name := names.get(str(m.get("tool_call_id", ""))):
                item["tool_name"] = name
            out.append(item)
        # any other role is ignored: the loop never produces one, and history is filtered upstream
    return out


def parse_ollama(body: dict[str, Any]) -> LLMReply:
    msg = body.get("message")
    if not isinstance(msg, dict):
        raise LLMError("the local LLM returned an unexpected response", retryable=True)
    calls: list[ToolCall] = []
    for i, c in enumerate(msg.get("tool_calls") or []):
        fn = c.get("function") or {}
        raw = fn.get("arguments") or {}
        try:
            args = json.loads(raw) if isinstance(raw, str) else raw
        except json.JSONDecodeError as exc:
            raise LLMError("the local LLM produced invalid tool arguments", retryable=True) from exc
        if not isinstance(args, dict) or not fn.get("name"):
            raise LLMError("the local LLM produced a malformed tool call", retryable=True)
        calls.append(ToolCall(id=c.get("id") or f"call_{i}", name=fn["name"], arguments=args))
    done = str(body.get("done_reason") or "")
    if done == "length" and calls:
        raise LLMError("the model's reply was cut off while calling a tool", retryable=True)
    usage = {
        key: value
        for key, value in (
            ("prompt_tokens", body.get("prompt_eval_count")),
            ("completion_tokens", body.get("eval_count")),
        )
        if isinstance(value, int)
    }
    return LLMReply(
        text=strip_thinking(msg.get("content") or ""),
        tool_calls=calls,
        usage=usage,  # prompt_tokens: tokens evaluated this call (a cached prefix is not counted again)
        stop_reason="tool_use" if calls else _DONE.get(done, done),
        model=str(body.get("model", "")),
    )


class OllamaLLM:
    def __init__(
        self,
        model: str = DEFAULT_MODEL,
        base_url: str = "",
        api_key: str = "",
        *,
        timeout: float = 120.0,
        max_retries: int = 1,
        max_tokens: int = 2048,
        temperature: float = 0.2,
        think: bool = False,
        num_ctx: int = 16384,
        allow_cloud: bool = False,
        client: httpx.Client | None = None,
        **_ignored: Any,
    ):
        self.model = model or DEFAULT_MODEL
        url = (base_url or OLLAMA_URL).rstrip("/")
        self.base_url = url[: -len("/v1")] if url.endswith("/v1") else url
        self.max_tokens = max_tokens
        self.temperature = temperature
        self.think = think
        self.num_ctx = num_ctx
        self.timeout = timeout
        self.max_retries = max_retries
        self.allow_cloud = allow_cloud
        self._checked_local = False
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        self.client = client or httpx.Client(timeout=timeout, headers=headers)

    def complete(
        self,
        system: str,
        messages: list[dict[str, Any]],
        tools: list[ToolSpec],
        time_limit: float | None = None,
    ) -> LLMReply:
        started = time.perf_counter()
        self._ensure_local(time_limit)
        payload = self._payload(to_ollama_messages(system, messages), self.max_tokens, self.temperature)
        if tools:
            payload["tools"] = to_api_tools(tools)
        left = None if time_limit is None else time_limit - (time.perf_counter() - started)
        reply = parse_ollama(self._send(payload, left))
        reply.usage["latency_ms"] = int((time.perf_counter() - started) * 1000)
        log.info("llm model=%s stop=%s usage=%s", reply.model, reply.stop_reason, json.dumps(reply.usage))
        return reply

    def check_context(self, min_tokens: int = 8192, time_limit: float | None = None) -> ContextCheck:
        """Does the loaded model keep a prompt of `min_tokens`? (The context is set per request, so this also
        confirms num_ctx took effect.)"""
        self._ensure_local(time_limit)
        system, filler = context_probe(min_tokens)
        messages = [{"role": "system", "content": system}, {"role": "user", "content": filler}]
        body = self._send(self._payload(messages, 4, 0.0), time_limit)
        result = context_result(body.get("prompt_eval_count"), min_tokens, filler)
        return result if result.ok else replace(result, model_max=self._model_max())

    def _model_max(self) -> int | None:
        try:
            info = self.show().get("model_info") or {}
        except LLMError:
            return None
        sizes = [v for k, v in info.items() if k.endswith(".context_length") and isinstance(v, int)]
        return sizes[0] if sizes else None

    def installed(self) -> list[dict[str, Any]]:
        """Models pulled on this Ollama (GET /api/tags)."""
        return list(self._get("/api/tags").get("models") or [])

    def running(self) -> list[dict[str, Any]]:
        """Loaded models with their GPU memory and context (GET /api/ps)."""
        return list(self._get("/api/ps").get("models") or [])

    def show(self, time_limit: float | None = None) -> dict[str, Any]:
        """Details of this model, including its capabilities (POST /api/show)."""
        body = post_chat(
            self.client,
            f"{self.base_url}/api/show",
            {"model": self.model},
            model=self.model,
            base_url=self.base_url,
            timeout=min(self.timeout, 30.0),
            max_retries=0,
            time_limit=time_limit,
        )
        return body

    def _payload(self, messages: list[dict[str, Any]], num_predict: int, temperature: float) -> dict[str, Any]:
        return {
            "model": self.model,
            "messages": messages,
            "stream": False,
            # Thinking off by default: much faster on local hardware; numbers come from tools anyway.
            "think": self.think,
            "options": {"num_ctx": self.num_ctx, "num_predict": num_predict, "temperature": temperature},
        }

    def _send(self, payload: dict[str, Any], time_limit: float | None) -> dict[str, Any]:
        return post_chat(
            self.client,
            f"{self.base_url}/api/chat",
            payload,
            model=self.model,
            base_url=self.base_url,
            timeout=self.timeout,
            max_retries=self.max_retries,
            time_limit=time_limit,
        )

    def _get(self, path: str) -> dict[str, Any]:
        try:
            res = self.client.get(f"{self.base_url}{path}", timeout=10)
            res.raise_for_status()
            body: dict[str, Any] = res.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise LLMError(f"could not reach the local LLM at {self.base_url}", retryable=True) from exc
        return body

    def _ensure_local(self, time_limit: float | None) -> None:
        """Refuse a cloud model before any data is sent. Checked once per client."""
        if self.allow_cloud or self._checked_local:
            return
        if CLOUD_NAME.search(self.model):
            raise LLMError(f"'{self.model}' is an Ollama cloud model: external models are off", retryable=False)
        details = self.show(time_limit)
        if details.get("remote_host") or details.get("remote_model"):
            raise LLMError(f"'{self.model}' is an Ollama cloud model: external models are off", retryable=False)
        self._checked_local = True
