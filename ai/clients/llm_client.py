"""Provider-agnostic LLM interface for the agent.

The agent loop only depends on this interface, so switching or benchmarking providers is a config
change (BE_LLM_PROVIDER / BE_LLM_MODEL). Adapters:
  - `local` (default): self-hosted open-weight model (Qwen) over Ollama / llama.cpp / vLLM (clients/local_llm.py)
  - `anthropic` (optional, paid, off by default): clients/anthropic_llm.py
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol

from contracts.tools import ToolCall, ToolSpec


class LLMError(RuntimeError):
    """The provider failed (credentials, rate limit, timeout, outage). The message is safe to log."""

    def __init__(self, message: str, retryable: bool = False):
        super().__init__(message)
        self.retryable = retryable


@dataclass
class LLMReply:
    text: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    usage: dict[str, int] = field(default_factory=dict)
    stop_reason: str = ""  # end_turn | tool_use | max_tokens | refusal | ...
    model: str = ""  # the model that actually answered
    # The provider's own assistant content, replayed unchanged next round (e.g. thinking blocks).
    provider_content: list[dict[str, Any]] | None = None


class LLMClient(Protocol):
    def complete(self, system: str, messages: list[dict[str, Any]], tools: list[ToolSpec]) -> LLMReply: ...


class NotConfiguredLLM:
    """Used until a provider is configured: answers that the assistant is not set up yet."""

    def complete(self, system: str, messages: list[dict[str, Any]], tools: list[ToolSpec]) -> LLMReply:
        return LLMReply(text="The assistant's language model is not configured yet (set BE_LLM_PROVIDER).")


class ScriptedLLM:
    """For tests: replays a fixed list of replies (e.g. one tool call, then a final answer)."""

    def __init__(self, replies: list[LLMReply]):
        self.replies = list(replies)
        self.seen: list[list[dict[str, Any]]] = []

    def complete(self, system: str, messages: list[dict[str, Any]], tools: list[ToolSpec]) -> LLMReply:
        self.seen.append(list(messages))
        return self.replies.pop(0) if self.replies else LLMReply(text="(no more scripted replies)")


LOCAL_PROVIDERS = ("local", "ollama", "vllm", "llamacpp")


def get_llm(provider: str, model: str = "", api_key: str = "", **options: Any) -> LLMClient:
    """Build the configured adapter.

    `options`: timeout, max_retries, max_tokens, base_url, think (local); effort, fallbacks (anthropic).
    Options a provider does not use are ignored.
    """
    if not provider:
        return NotConfiguredLLM()
    if provider in LOCAL_PROVIDERS:
        from clients.local_llm import LocalLLM

        return LocalLLM(model=model, api_key=api_key, **options)
    if provider == "anthropic":
        from clients.anthropic_llm import AnthropicLLM  # imported lazily: the SDK is only needed here

        options.pop("base_url", None)
        options.pop("think", None)
        return AnthropicLLM(model=model, api_key=api_key or None, **options)
    raise ValueError(f"unknown LLM provider '{provider}' (supported: {', '.join(LOCAL_PROVIDERS)}, anthropic)")
