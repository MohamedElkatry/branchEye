"""Tool Gateway: the only door between the LLM and the backend.

For every tool call it:
  1. checks the tool exists and the user's permissions allow it,
  2. drops undeclared arguments and validates the rest against the tool's JSON schema
     (types, enums, ranges, formats, nested objects),
  3. forces tenant and branch scope from the TRUSTED user context (never from the LLM's arguments),
  4. calls the .NET endpoint with the user's own token (.NET checks permissions again),
  5. returns the result as data. Text inside results is data, never instructions.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Any

from jsonschema import Draft202012Validator

from agent.tools.catalog import BY_NAME, TOOLS
from clients.dotnet_client import DotNetClient, DotNetError
from contracts.tools import ToolCall, ToolResult, ToolSpec, UserContext


# Set only from the trusted UserContext. Never declare these in a tool schema.
RESERVED_ARGS = frozenset({"tenant_id", "tenant", "branch_ids", "user_id", "user_token"})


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


class ToolGateway:
    def __init__(self, client: DotNetClient, user: UserContext):
        self.client = client
        self.user = user

    def available_tools(self) -> list[ToolSpec]:
        """Only the tools this user's role may call are shown to the LLM."""
        return [t for t in TOOLS if t.permission in self.user.permissions]

    def _deny(self, call: ToolCall, why: str) -> ToolResult:
        return ToolResult(call_id=call.id, name=call.name, ok=False, error=why)

    def execute(self, call: ToolCall) -> ToolResult:
        spec = BY_NAME.get(call.name)
        if spec is None:
            return self._deny(call, f"unknown tool {call.name}")
        if spec.permission not in self.user.permissions:
            return self._deny(call, "permission denied")
        if not self.user.branch_ids:
            # An empty scope must never become "no filter" (= every branch) on the .NET side.
            return self._deny(call, "this user has no branches in scope")
        if not isinstance(call.arguments, dict):
            return self._deny(call, "arguments must be an object")
        declared = set(spec.input_schema.get("properties", {})) - RESERVED_ARGS
        # Only declared arguments reach .NET: the LLM cannot add filters such as tenant or branch_ids.
        args: dict[str, Any] = {k: v for k, v in call.arguments.items() if k in declared}
        for k, prop in spec.input_schema.get("properties", {}).items():  # declared defaults are always sent
            if k in declared and k not in args and "default" in prop:
                args[k] = prop["default"]
        missing = [k for k in spec.input_schema.get("required", []) if k not in args]
        if missing:
            return self._deny(call, f"missing arguments: {missing}")
        error = _schema_error(spec.name, args)
        if error:
            return self._deny(call, error)
        # branch scope comes from the trusted context
        branch = args.get("branch_id")
        if branch is not None and branch not in self.user.branch_ids:
            return self._deny(call, f"branch {branch} is outside this user's scope")
        if branch is None:  # every tool, even ones without a branch_id argument (e.g. branch ranking)
            args["branch_ids"] = ",".join(self.user.branch_ids)
        try:
            data = self.client.call_tool(
                spec.method, spec.endpoint, args, self.user.user_token, tenant_id=self.user.tenant_id
            )
        except DotNetError as exc:
            return self._deny(call, str(exc))
        return ToolResult(call_id=call.id, name=call.name, ok=True, data=data)
