"""Contracts for the assistant agent: trusted user context, tool specs, tool calls and results."""

from __future__ import annotations

from typing import Any, Literal

from contracts.common import Contract


class UserContext(Contract):
    """Built by .NET from the JWT. Never taken from the prompt or from LLM arguments."""

    tenant_id: str
    user_id: str
    role: str
    branch_ids: list[str]  # branches this user may see
    permissions: list[str]
    language: Literal["ar", "en"] = "ar"
    user_token: str  # forwarded to .NET so .NET re-checks every tool call


class PageContext(Contract):
    """What the user is looking at, so 'why is this down?' can be resolved."""

    screen: str | None = None
    branch_id: str | None = None
    period: str | None = None


class ToolSpec(Contract):
    name: str
    description: str
    input_schema: dict[str, Any]
    endpoint: str  # .NET endpoint the gateway calls
    method: Literal["GET", "POST"] = "GET"
    permission: str
    kind: Literal["read", "draft"] = "read"


class ToolCall(Contract):
    id: str
    name: str
    arguments: dict[str, Any]


class ToolResult(Contract):
    call_id: str
    name: str
    ok: bool
    data: Any = None
    error: str | None = None


class ChatRequest(Contract):
    conversation_id: str
    message: str
    user: UserContext
    page: PageContext | None = None
    history: list[dict[str, Any]] = []


class ChatResponse(Contract):
    conversation_id: str
    text: str
    tool_calls: list[ToolCall] = []
    evidence_refs: list[str] = []
    suggestions: list[str] = []
