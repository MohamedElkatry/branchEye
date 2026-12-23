"""Provider-agnostic LLM interface for the agent.

The agent loop only depends on this interface, so switching or benchmarking providers is a config
change (BE_LLM_PROVIDER / BE_LLM_MODEL). Adapters:
  - `local` (default) / `ollama`: any Ollama model over its native API (clients/ollama_llm.py)
  - `vllm`, `llamacpp`, `openai_compatible` (or `local` with a non-Ollama URL): clients/local_llm.py
  - `anthropic` (optional, paid, off by default): clients/anthropic_llm.py
Named profiles and a choice per role: clients/registry.py and config/models.yaml.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol
from urllib.parse import urlparse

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
    def complete(
        self,
        system: str,
        messages: list[dict[str, Any]],
        tools: list[ToolSpec],
        time_limit: float | None = None,
    ) -> LLMReply:
        """`time_limit`: seconds this call may take, retries included (the turn's budget, agent/budget.py)."""
        ...


class NotConfiguredLLM:
    """Used until a provider is configured: answers that the assistant is not set up yet."""

    def complete(
        self,
        system: str,
        messages: list[dict[str, Any]],
        tools: list[ToolSpec],
        time_limit: float | None = None,
    ) -> LLMReply:
        return LLMReply(text="The assistant's language model is not configured yet (set BE_LLM_PROVIDER).")


class BlockedLLM:
    """Used when the configured provider is not allowed (e.g. an external API with BE_LLM_ALLOW_EXTERNAL=false):
    every call fails, so the turn answers the fixed "unavailable" text and no data leaves the service."""

    def __init__(self, reason: str):
        self.reason = reason

    def complete(
        self,
        system: str,
        messages: list[dict[str, Any]],
        tools: list[ToolSpec],
        time_limit: float | None = None,
    ) -> LLMReply:
        raise LLMError(self.reason, retryable=False)


class ScriptedLLM:
    """For tests: replays a fixed list of replies (e.g. one tool call, then a final answer)."""

    def __init__(self, replies: list[LLMReply]):
        self.replies = list(replies)
        self.seen: list[list[dict[str, Any]]] = []
        self.time_limits: list[float | None] = []

    def complete(
        self,
        system: str,
        messages: list[dict[str, Any]],
        tools: list[ToolSpec],
        time_limit: float | None = None,
    ) -> LLMReply:
        self.seen.append(list(messages))
        self.time_limits.append(time_limit)
        return self.replies.pop(0) if self.replies else LLMReply(text="(no more scripted replies)")


LOCAL_PROVIDERS = ("local", "ollama", "vllm", "llamacpp", "openai_compatible")
_LOCAL_ONLY_OPTIONS = ("base_url", "think", "temperature", "num_ctx", "allow_cloud", "client")


def _is_ollama_url(url: str) -> bool:
    return not url or urlparse(url).port == 11434


def get_llm(provider: str, model: str = "", api_key: str = "", **options: Any) -> LLMClient:
    """Build the configured adapter.

    `options`: timeout, max_retries, max_tokens, base_url, think, temperature, num_ctx, allow_cloud, client (local);
    effort, fallbacks (anthropic). Options a provider does not use are ignored.
    """
    if not provider:
        return NotConfiguredLLM()
    if provider == "ollama" or (provider == "local" and _is_ollama_url(options.get("base_url", ""))):
        from clients.ollama_llm import OllamaLLM

        return OllamaLLM(model=model, api_key=api_key, **options)
    if provider in LOCAL_PROVIDERS:
        from clients.local_llm import LocalLLM

        return LocalLLM(model=model, api_key=api_key, **options)
    if provider == "anthropic":
        from clients.anthropic_llm import AnthropicLLM  # imported lazily: the SDK is only needed here

        for name in _LOCAL_ONLY_OPTIONS:
            options.pop(name, None)
        return AnthropicLLM(model=model, api_key=api_key or None, **options)
    raise ValueError(f"unknown LLM provider '{provider}' (supported: {', '.join(LOCAL_PROVIDERS)}, anthropic)")
