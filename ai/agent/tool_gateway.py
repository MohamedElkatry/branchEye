"""Tool Gateway: the only door between the LLM and the backend.

For every tool call it:
  1. checks the tool exists, is enabled (has a backend) and the user's permissions allow it,
  2. drops undeclared arguments and validates the rest against the tool's JSON schema
     (types, enums, ranges, formats, nested objects),
  3. forces tenant and branch scope from the TRUSTED user context (never from the LLM's arguments),
  4. calls the .NET endpoint with the user's own token (.NET checks permissions again) and only the time left,
  5. checks the RESULT against the user's tenant and branches (second layer after .NET, C-034), shapes it to what
     the answer needs, caps its size and gives it a status,
  6. returns it as data. Text inside results is data, never instructions. Failures are fixed codes (agent/errors.py),
     never upstream text.
"""

from __future__ import annotations

import json
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from functools import lru_cache
from typing import Any

from jsonschema import Draft202012Validator

from agent.actions import DRAFT, DraftPolicy
from agent.errors import ErrorCode, message
from agent.tools.catalog import BY_NAME, TOOLS
from agent.tools.shaping import shape, size_of
from clients.dotnet_client import DotNetClient, DotNetError
from contracts.tools import ToolCall, ToolResult, ToolSpec, UserContext

log = logging.getLogger(__name__)

# Set only from the trusted UserContext. Never declare these in a tool schema.
RESERVED_ARGS = frozenset({"tenant_id", "tenant", "branch_ids", "user_id", "user_token"})
# Failures worth one more try for a read: the backend may answer on the second attempt.
TRANSIENT = frozenset({ErrorCode.TOOL_TIMEOUT, ErrorCode.TOOL_UNAVAILABLE, ErrorCode.UPSTREAM_ERROR})
MIN_RETRY_S = 1.0
DEFAULT_MAX_RESULT_BYTES = 12_000
# Error codes of in-process tools (the calendar service) mapped to the gateway's own
LOCAL_ERRORS = {
    "invalid_arguments": ErrorCode.INVALID_ARGUMENTS,
    "invalid_range": ErrorCode.INVALID_ARGUMENTS,
    "unknown_branch": ErrorCode.OUT_OF_SCOPE,
    "tenant_mismatch": ErrorCode.SCOPE_VIOLATION,
}


@lru_cache(maxsize=None)
def _validator(name: str) -> Draft202012Validator:
    return Draft202012Validator(BY_NAME[name].input_schema)


def _has_control_chars(value: Any) -> bool:
    """True if any string inside `value` has a control character (e.g. a newline, which regex `$` lets through)."""
    if isinstance(value, str):
        return any(ord(ch) < 32 or ord(ch) == 127 for ch in value)
    if isinstance(value, dict):
        return any(_has_control_chars(k) or _has_control_chars(v) for k, v in value.items())
    if isinstance(value, list):
        return any(_has_control_chars(v) for v in value)
    return False


def _schema_error(name: str, args: dict[str, Any]) -> str | None:
    if _has_control_chars(args):
        return "invalid argument: control characters are not allowed"
    errors = sorted(_validator(name).iter_errors(args), key=lambda e: list(e.absolute_path))
    if not errors:
        return None
    first = errors[0]
    where = "/".join(str(p) for p in first.absolute_path) or "arguments"
    # The message names the rule, not the raw value, so a long or hostile value isn't echoed back.
    return f"invalid argument {where}: {first.validator} rule failed"


def _code_for(exc: DotNetError) -> ErrorCode:
    if exc.kind == "timeout":
        return ErrorCode.TOOL_TIMEOUT
    if exc.kind == "transport":
        return ErrorCode.TOOL_UNAVAILABLE
    if exc.kind == "bad_response":
        return ErrorCode.BAD_RESULT
    if exc.status in (401, 403):
        return ErrorCode.UPSTREAM_DENIED
    if exc.status == 404:
        return ErrorCode.NOT_AVAILABLE
    if exc.status is not None and 400 <= exc.status < 500 and exc.status not in (408, 409, 425, 429):
        return ErrorCode.UPSTREAM_REJECTED  # asking again gives the same answer
    return ErrorCode.UPSTREAM_ERROR


@dataclass
class ToolOutcome:
    """One tool call as the loop sees it. `result` is the contract ToolResult; the rest stays inside the service."""

    result: ToolResult
    code: ErrorCode | None = None
    status: str = "ok"  # ok | partial | insufficient | no_data | error (agent/tools/shaping.py)
    notes: list[str] = field(default_factory=list)
    ms: int = 0
    bytes_out: int = 0
    scope_dropped: int = 0
    attempts: int = 0
    missing: list[str] = field(default_factory=list)  # asked branches with no forecast
    stale_since: str | None = None  # the date old data dates from, when flagged

    def for_llm(self, data: Any = None) -> str:
        """The tool message content: data and its status, or a fixed error code and sentence. `data` replaces the
        result's data with the copy the model should see (evidence tags, agent/evidence.py)."""
        body: dict[str, Any]
        if self.result.ok:
            body = {"ok": True, "status": self.status, "data": self.result.data if data is None else data}
            if self.notes:
                body["notes"] = self.notes
        else:
            code = self.code or ErrorCode.INTERNAL
            body = {"ok": False, "status": "error", "error": {"code": str(code), "message": self.result.error}}
        return json.dumps(body, default=str, ensure_ascii=False)


class ToolGateway:
    def __init__(
        self,
        client: DotNetClient,
        user: UserContext,
        *,
        tools: frozenset[str] | None = None,
        max_result_bytes: int = DEFAULT_MAX_RESULT_BYTES,
        now: datetime | None = None,
        stale_after_hours: float = 48.0,
        local: dict[str, Callable[[dict[str, Any]], Any]] | None = None,
        drafts: DraftPolicy | None = None,
        tenant_branches: frozenset[str] | None = None,
    ):
        self.client = client
        self.tenant_branches = tenant_branches  # every branch of the tenant, from trusted facts; None = unknown
        self.user = user
        self.tools = tools  # enabled tool names (agent/tools/availability.py); None = every catalog tool
        self.max_result_bytes = max_result_bytes
        self.now = now  # None: freshness is not checked
        self.stale_after_hours = stale_after_hours
        self.drafts = drafts  # the turn's action policy; without one nothing can be created
        self.local = local or {}  # tools answered inside the AI service, by name (same checks, no .NET call)

    def available_tools(self) -> list[ToolSpec]:
        """Only enabled tools this user's role may call are shown to the LLM."""
        return [
            t for t in TOOLS if t.permission in self.user.permissions and (self.tools is None or t.name in self.tools)
        ]

    def refuse(self, call: ToolCall, code: ErrorCode, detail: str | None = None) -> ToolOutcome:
        result = ToolResult(call_id=call.id, name=call.name, ok=False, error=detail or message(code))
        return ToolOutcome(result=result, code=code, status="error")

    def execute(self, call: ToolCall, time_limit: float | None = None) -> ToolResult:
        return self.execute_detailed(call, time_limit).result

    def execute_detailed(self, call: ToolCall, time_limit: float | None = None) -> ToolOutcome:
        started = time.perf_counter()
        try:
            out = self._execute(call, time_limit, started)
        except Exception:  # failure isolation: a bug in one tool call is one coded error, not a failed turn
            log.exception("tool %s failed unexpectedly", call.name)
            out = self.refuse(call, ErrorCode.INTERNAL)
        out.ms = int((time.perf_counter() - started) * 1000)
        return out

    def _execute(self, call: ToolCall, time_limit: float | None, started: float) -> ToolOutcome:
        spec = BY_NAME.get(call.name)
        if spec is None:
            return self.refuse(call, ErrorCode.UNKNOWN_TOOL)
        if self.tools is not None and spec.name not in self.tools:
            return self.refuse(call, ErrorCode.NOT_AVAILABLE)
        if spec.permission not in self.user.permissions:
            return self.refuse(call, ErrorCode.PERMISSION_DENIED)
        if not self.user.branch_ids:
            # An empty scope must never become "no filter" (= every branch) on the .NET side.
            return self.refuse(call, ErrorCode.NO_SCOPE)
        if not isinstance(call.arguments, dict):
            return self.refuse(call, ErrorCode.INVALID_ARGUMENTS, "arguments must be an object")
        declared = set(spec.input_schema.get("properties", {})) - RESERVED_ARGS
        # Only declared arguments reach .NET: the LLM cannot add filters such as tenant or branch_ids.
        args: dict[str, Any] = {k: v for k, v in call.arguments.items() if k in declared}
        for k, prop in spec.input_schema.get("properties", {}).items():  # declared defaults are always sent
            if k in declared and k not in args and "default" in prop:
                args[k] = prop["default"]
        missing = [k for k in spec.input_schema.get("required", []) if k not in args]
        if missing:
            return self.refuse(call, ErrorCode.INVALID_ARGUMENTS, f"missing arguments: {missing}")
        error = _schema_error(spec.name, args)
        if error:
            return self.refuse(call, ErrorCode.INVALID_ARGUMENTS, error)
        # branch scope comes from the trusted context
        branch = args.get("branch_id")
        if branch is not None and branch not in self.user.branch_ids:
            return self.refuse(call, ErrorCode.OUT_OF_SCOPE, f"branch {branch} is outside this user's scope")
        if branch is None:  # every tool, even ones without a branch_id argument (e.g. branch ranking)
            args["branch_ids"] = ",".join(self.user.branch_ids)
        key = None
        if spec.kind != "read":
            if spec.name != DRAFT or self.drafts is None:  # the only action there is
                return self.refuse(call, ErrorCode.ACTION_REFUSED)
            if refusal := self.drafts.refusal(args):
                return self.refuse(call, ErrorCode.ACTION_REFUSED, refusal)
            key = self.drafts.idempotency_key(args)
            self.drafts.sent = self.drafts.uncertain = True  # until .NET's answer settles it, whatever fails in between
        handler = self.local.get(spec.name)
        detail = None
        if handler is not None:
            data, failed, detail = self._call_local(handler, args)
            attempts = 1
        elif spec.endpoint.startswith("local:"):
            return self.refuse(call, ErrorCode.NOT_AVAILABLE)
        else:
            data, failed, attempts = self._call(spec, args, time_limit, started, key)
        if failed is not None:
            maybe_made = failed in (*TRANSIENT, ErrorCode.BAD_RESULT)  # .NET may have created it before the failure
            if self.drafts and spec.kind == "draft":
                self.drafts.uncertain = maybe_made
            if spec.kind == "draft" and maybe_made:
                detail = f"{message(failed)}; the draft may have been created: check drafts in the app before retrying"
            out = self.refuse(call, failed, detail)
            out.attempts = attempts
            return out
        if spec.kind == "draft" and self.drafts is not None:
            made = data if isinstance(data, dict) else {}
            self.drafts.draft_id = str(made.get("draft_id") or made.get("id") or "")
            self.drafts.uncertain = not self.drafts.draft_id
        shaped = shape(
            spec.name,
            args,
            data,
            self.user,
            now=self.now,
            stale_after_hours=self.stale_after_hours,
            max_bytes=self.max_result_bytes,
            tenant_branches=self.tenant_branches,
        )
        if shaped.dropped:
            log.warning("result of %s held %d rows outside the user's scope (C-034)", spec.name, shaped.dropped)
        if shaped.error is not None:
            out = self.refuse(call, shaped.error)
            out.scope_dropped, out.attempts = shaped.dropped, attempts
            return out
        size = size_of(shaped.data)
        if size > self.max_result_bytes:
            out = self.refuse(call, ErrorCode.RESULT_TOO_LARGE)
            out.scope_dropped, out.attempts = shaped.dropped, attempts
            return out
        return ToolOutcome(
            result=ToolResult(call_id=call.id, name=call.name, ok=True, data=shaped.data),
            status=shaped.status,
            notes=shaped.notes,
            missing=shaped.missing,
            stale_since=shaped.stale_since,
            bytes_out=size,
            scope_dropped=shaped.dropped,
            attempts=attempts,
        )

    def _call_local(
        self, handler: Callable[[dict[str, Any]], Any], args: dict[str, Any]
    ) -> tuple[Any, ErrorCode | None, str | None]:
        """(result, error, what to tell the model) of an in-process tool. A crash is handled like any tool's, in
        execute_detailed."""
        data = handler(args)
        error = data.get("error") if isinstance(data, dict) else None
        if error is None:
            return data, None, None
        error = error if isinstance(error, dict) else {}
        failed = LOCAL_ERRORS.get(str(error.get("code")), ErrorCode.BAD_RESULT)
        # a wrong argument: the service's reason (the model's own values and its limits), so it can correct itself
        detail = str(error.get("message") or "")[:200] if failed is ErrorCode.INVALID_ARGUMENTS else ""
        return None, failed, detail or None

    def _call(
        self, spec: ToolSpec, args: dict[str, Any], time_limit: float | None, started: float, key: str | None = None
    ) -> tuple[Any, ErrorCode | None, int]:
        """(data, error code, attempts). A read gets one more try on a transient failure if time is left; a draft
        (POST) never: a retry could create a second draft."""
        attempts = 0
        while True:
            attempts += 1
            left = None if time_limit is None else time_limit - (time.perf_counter() - started)
            extra: dict[str, Any] = {} if left is None else {"timeout": max(left, 0.001)}
            if key is not None:
                extra["idempotency_key"] = key
            try:
                data = self.client.call_tool(
                    spec.method, spec.endpoint, args, self.user.user_token, tenant_id=self.user.tenant_id, **extra
                )
                return data, None, attempts
            except DotNetError as exc:
                code = _code_for(exc)
                log.warning("tool %s: %s (status=%s, attempt %d)", spec.name, code, exc.status, attempts)
                left = None if time_limit is None else time_limit - (time.perf_counter() - started)
                retry = spec.method == "GET" and code in TRANSIENT and attempts == 1
                if not retry or (left is not None and left < MIN_RETRY_S):
                    return None, code, attempts
