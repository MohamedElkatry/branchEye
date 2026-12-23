"""Safe error codes for the assistant (plan ASSISTANT_AGENTS.md G4).

The LLM, the trace and the logs see a fixed code and a fixed sentence, never upstream text: a .NET error body can
hold stack traces, connection strings or text written to look like instructions.
"""

from __future__ import annotations

from enum import StrEnum


class ErrorCode(StrEnum):
    UNKNOWN_TOOL = "unknown_tool"
    NOT_AVAILABLE = "not_available"  # the tool has no backend yet, or .NET answered 404
    PERMISSION_DENIED = "permission_denied"  # the user's role lacks the tool's permission
    NO_SCOPE = "no_scope"  # the user has no branches
    OUT_OF_SCOPE = "out_of_scope"  # the LLM asked for a branch outside the user's scope
    INVALID_ARGUMENTS = "invalid_arguments"
    TOO_MANY_TOOL_CALLS = "too_many_tool_calls"
    TOOL_TIMEOUT = "tool_timeout"
    TOOL_UNAVAILABLE = "tool_unavailable"  # .NET unreachable
    UPSTREAM_DENIED = "upstream_denied"  # .NET answered 401/403
    UPSTREAM_ERROR = "upstream_error"  # .NET answered another error status
    UPSTREAM_REJECTED = "upstream_rejected"  # .NET understood the request and said no (4xx): nothing was done
    BAD_RESULT = "bad_result"  # .NET answered something that is not the expected JSON
    SCOPE_VIOLATION = "scope_violation"  # the result held data of another tenant or branch
    RESULT_TOO_LARGE = "result_too_large"
    TURN_DEADLINE = "turn_deadline"
    LLM_UNAVAILABLE = "llm_unavailable"
    INTERNAL = "internal_error"
    ACTION_REFUSED = "action_refused"  # not asked for by the user, or against the action policy (agent/actions.py)


MESSAGES: dict[ErrorCode, str] = {
    ErrorCode.UNKNOWN_TOOL: "unknown tool",
    ErrorCode.NOT_AVAILABLE: "this data is not available yet",
    ErrorCode.PERMISSION_DENIED: "permission denied",
    ErrorCode.NO_SCOPE: "this user has no branches in scope",
    ErrorCode.OUT_OF_SCOPE: "this branch is outside this user's scope",
    ErrorCode.INVALID_ARGUMENTS: "invalid arguments",
    ErrorCode.TOO_MANY_TOOL_CALLS: "too many tool calls in one step; ask for fewer things at once",
    ErrorCode.TOOL_TIMEOUT: "the data service did not answer in time",
    ErrorCode.TOOL_UNAVAILABLE: "the data service is unreachable",
    ErrorCode.UPSTREAM_DENIED: "the data service refused this request for this user",
    ErrorCode.UPSTREAM_ERROR: "the data service returned an error",
    ErrorCode.BAD_RESULT: "the data service returned an unreadable answer",
    ErrorCode.SCOPE_VIOLATION: "the answer held data outside this user's access and was withheld",
    ErrorCode.RESULT_TOO_LARGE: "the answer is too large; ask for a shorter period or one branch",
    ErrorCode.TURN_DEADLINE: "no time left in this turn",
    ErrorCode.LLM_UNAVAILABLE: "the language model is unavailable",
    ErrorCode.INTERNAL: "internal error",
    ErrorCode.UPSTREAM_REJECTED: "the system rejected this request; check the values asked for",
    ErrorCode.ACTION_REFUSED: "this action is not allowed",
}


def message(code: ErrorCode) -> str:
    return MESSAGES[code]
