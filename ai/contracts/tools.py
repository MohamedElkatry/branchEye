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
    # the tenant's first day of the week (C-073, pending .NET confirmation);
    # .NET resolves this_week and last_week with it
    week_start: Literal["saturday", "sunday", "monday"] = "sunday"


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


class EvidenceItem(Contract):
    """One number in the answer and where it came from (matches `evidence_refs`)."""

    value: float
    unit: str = ""  # money | pct | ...
    currency: str | None = None
    branch_id: str | None = None
    period: str | None = None
    as_of: str | None = None
    tool: str
    source: str = ""


class ProposedAction(Contract):
    """Something created for the user to confirm in the app. Nothing here has been submitted."""

    type: Literal["purchase_request_draft"] = "purchase_request_draft"
    id: str = ""  # empty when `state` is uncertain
    state: Literal["created", "uncertain"] = "created"


class ChatResponseDetails(ChatResponse):
    """ChatResponse plus the fields proposed in C-031. Sent only with BE_ASSISTANT_RESPONSE_DETAILS (off)."""

    status: Literal["ok", "partial", "refused", "unavailable"] = "ok"
    error_code: str | None = None
    evidence: list[EvidenceItem] = []
    proposed_actions: list[ProposedAction] = []
    model: str = ""  # profile and model id


class ChatProgress(Contract):
    """One `progress` event of POST /internal/chat/stream (C-036, proposed): what is being done, never any data."""

    stage: Literal["reading", "tool", "thinking", "merging", "checking"]
    part: str | None = None  # analytics | forecast | operations, when several work on one question
    tool: str | None = None
