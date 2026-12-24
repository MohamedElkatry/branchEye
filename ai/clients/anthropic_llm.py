"""Anthropic (Claude) adapter for the provider-agnostic `LLMClient` interface.

The agent loop speaks a neutral message format:
  {"role": "user", "content": str}
  {"role": "assistant", "content": str, "tool_calls": [...], "provider_content": [...]}
  {"role": "tool", "tool_call_id": str, "content": str, "is_error": bool}
This module converts it to the Messages API and back. Nothing outside this file imports `anthropic`.

Notes for the Claude 5.x models:
  - Assistant turns are replayed with their original content blocks (`provider_content`), because
    thinking blocks must go back unchanged during a tool loop.
  - Forced tool choice is rejected by these models, so `tool_choice` stays `auto`.
  - Tools use `strict: true`. Strict mode does not accept numeric/length/pattern rules, so those are
    removed from the schema sent to the API and listed in the description instead. The Tool Gateway
    still enforces the full schema before anything reaches .NET.
"""

from __future__ import annotations

import copy
import json
import logging
from typing import Any

import anthropic

from clients.llm_client import LLMError, LLMReply
from contracts.tools import ToolCall, ToolSpec

log = logging.getLogger(__name__)

DEFAULT_MODEL = "claude-sonnet-5-5"
FALLBACK_BETA = "server-side-fallback-2026-07-01"
# Keywords strict tool schemas do not accept. They stay enforced by the Tool Gateway.
_STRIP = (
    "minimum",
    "maximum",
    "exclusiveMinimum",
    "exclusiveMaximum",
    "multipleOf",
    "minLength",
    "maxLength",
    "pattern",
    "minItems",
    "maxItems",
    "uniqueItems",
)
# Block types we replay. Anything else (e.g. a future server-side type) is not sent back.
_REPLAY = {"text", "thinking", "redacted_thinking", "tool_use", "fallback"}


def strict_schema(schema: dict[str, Any]) -> dict[str, Any]:
    """Copy of `schema` that strict tool use accepts: unsupported rules move into the description."""

    def walk(node: Any) -> Any:
        if isinstance(node, list):
            return [walk(n) for n in node]
        if not isinstance(node, dict):
            return node
        out = {k: walk(v) for k, v in node.items() if k not in _STRIP}
        rules = [f"{k}={node[k]}" for k in _STRIP if k in node and k != "pattern"]
        if "pattern" in node:
            rules.append(f"must match {node['pattern']}")
        if rules:
            out["description"] = (f"{node.get('description', '')} ({'; '.join(rules)})").strip()
        if out.get("type") == "object" or "properties" in out:
            out["additionalProperties"] = False
        return out

    out: dict[str, Any] = walk(copy.deepcopy(schema))
    return out


def to_api_tools(tools: list[ToolSpec]) -> list[dict[str, Any]]:
    return [
        {"name": t.name, "description": t.description, "input_schema": strict_schema(t.input_schema), "strict": True}
        for t in tools
    ]


def to_api_messages(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Neutral messages -> Messages API messages. Consecutive tool results go into ONE user message."""
    out: list[dict[str, Any]] = []
    for m in messages:
        role = m.get("role")
        if role == "tool":
            block = {"type": "tool_result", "tool_use_id": m["tool_call_id"], "content": str(m.get("content", ""))}
            if m.get("is_error"):
                block["is_error"] = True
            if (
                out
                and out[-1]["role"] == "user"
                and isinstance(out[-1]["content"], list)
                and all(b.get("type") == "tool_result" for b in out[-1]["content"])
            ):
                out[-1]["content"].append(block)
            else:
                out.append({"role": "user", "content": [block]})
        elif role == "assistant":
            if m.get("provider_content"):
                out.append({"role": "assistant", "content": m["provider_content"]})
                continue
            blocks: list[dict[str, Any]] = []
            if m.get("content"):
                blocks.append({"type": "text", "text": m["content"]})
            for c in m.get("tool_calls") or []:
                blocks.append({"type": "tool_use", "id": c["id"], "name": c["name"], "input": c["arguments"]})
            if blocks:
                out.append({"role": "assistant", "content": blocks})
        elif role == "user":
            out.append({"role": "user", "content": m["content"]})
        # any other role is ignored: the loop never produces one, and history is filtered upstream
    return out


def replay_blocks(blocks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Blocks to send back next round.

    After a mid-output fallback, thinking / tool_use blocks before the LAST fallback block belong to the
    model that declined: drop them, keep the fallback block where it was, keep everything after it.
    """
    blocks = [b for b in blocks if b.get("type") in _REPLAY]
    last_fb = max((i for i, b in enumerate(blocks) if b["type"] == "fallback"), default=-1)
    return [
        b
        for i, b in enumerate(blocks)
        if i >= last_fb or b["type"] not in ("thinking", "redacted_thinking", "tool_use")
    ]


def parse_reply(response: Any) -> LLMReply:
    raw = [b.model_dump(mode="json", exclude_none=True, by_alias=True) for b in response.content]
    blocks = replay_blocks(raw)
    text = "".join(b.get("text", "") for b in blocks if b["type"] == "text").strip()
    calls = [
        ToolCall(id=b["id"], name=b["name"], arguments=b.get("input") or {}) for b in blocks if b["type"] == "tool_use"
    ]
    usage = getattr(response, "usage", None)
    usage_d = {k: v for k, v in (usage.model_dump() if usage is not None else {}).items() if isinstance(v, int)}
    stop = getattr(response, "stop_reason", None) or ""
    if stop == "refusal":
        return LLMReply(text="", stop_reason="refusal", usage=usage_d, model=getattr(response, "model", ""))
    if stop == "max_tokens" and calls:
        # A tool call cut off by the token limit may have incomplete arguments: do not run it.
        raise LLMError("the model's reply was cut off while calling a tool", retryable=True)
    return LLMReply(
        text=text,
        tool_calls=calls,
        provider_content=blocks,
        stop_reason=stop,
        usage=usage_d,
        model=getattr(response, "model", ""),
    )


class AnthropicLLM:
    def __init__(
        self,
        model: str = DEFAULT_MODEL,
        api_key: str | None = None,
        *,
        timeout: float = 60.0,
        max_retries: int = 2,
        max_tokens: int = 16000,
        effort: str = "medium",
        fallbacks: bool = True,
        client: Any = None,
    ):
        # api_key=None lets the SDK find credentials itself (ANTHROPIC_API_KEY, or a stored profile).
        self.client = client or anthropic.Anthropic(api_key=api_key or None, timeout=timeout, max_retries=max_retries)
        self.model = model or DEFAULT_MODEL
        self.max_tokens = max_tokens
        self.effort = effort
        self.fallbacks = fallbacks

    def complete(
        self,
        system: str,
        messages: list[dict[str, Any]],
        tools: list[ToolSpec],
        time_limit: float | None = None,
    ) -> LLMReply:
        params: dict[str, Any] = {
            "model": self.model,
            "max_tokens": self.max_tokens,
            # The system prompt is stable per language, so it caches; the page context comes after it.
            "system": [{"type": "text", "text": system}],
            "messages": to_api_messages(messages),
            "output_config": {"effort": self.effort},
        }
        if tools:
            params["tools"] = to_api_tools(tools)
            params["tool_choice"] = {"type": "auto"}
        if self.fallbacks:
            params["betas"] = [FALLBACK_BETA]
            params["fallbacks"] = "default"  # on a safety decline, the API retries on a suitable model
        client = self.client
        if time_limit is not None and hasattr(client, "with_options"):
            # The SDK's own retries would multiply the wait: within a turn's budget, one attempt of at most time_limit.
            client = client.with_options(timeout=time_limit, max_retries=0)
        try:
            response = client.beta.messages.create(**params)
        except anthropic.AuthenticationError as exc:
            raise LLMError("LLM credentials were rejected", retryable=False) from exc
        except anthropic.PermissionDeniedError as exc:
            raise LLMError("LLM credentials lack permission for this model", retryable=False) from exc
        except anthropic.BadRequestError as exc:
            log.error("LLM rejected the request (%s)", type(exc).__name__)  # not its text: it can echo the prompt
            raise LLMError("the LLM rejected the request", retryable=False) from exc
        except anthropic.RateLimitError as exc:
            raise LLMError("the LLM is rate limited, try again shortly", retryable=True) from exc
        except anthropic.APITimeoutError as exc:
            raise LLMError("the LLM timed out", retryable=True) from exc
        except anthropic.APIStatusError as exc:
            raise LLMError(f"the LLM returned an error ({exc.status_code})", retryable=exc.status_code >= 500) from exc
        except anthropic.APIConnectionError as exc:
            raise LLMError("could not reach the LLM", retryable=True) from exc
        except anthropic.AnthropicError as exc:  # e.g. credential resolution errors
            raise LLMError(f"LLM client error: {type(exc).__name__}", retryable=False) from exc
        except TypeError as exc:
            # The SDK raises TypeError when no credentials are configured at all.
            if "authentication" not in str(exc).lower():
                raise
            raise LLMError(
                "no LLM credentials configured (set ANTHROPIC_API_KEY or BE_LLM_API_KEY)", retryable=False
            ) from exc
        reply = parse_reply(response)
        log.info("llm model=%s stop=%s usage=%s", reply.model, reply.stop_reason, json.dumps(reply.usage))
        return reply
