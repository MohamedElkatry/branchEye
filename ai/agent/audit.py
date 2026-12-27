"""The audit line of one assistant turn (docs/ASSISTANT_POLICY.md §2).

One JSON line per turn on the `brancheye.assistant.audit` logger: who (tenant and user id), when, which tools on which
branch with what outcome, how the turn ended, and the reason when it refused. Never the message, the answer, a prompt,
a tool result or a sales row: those are not logged at all unless someone adds a logger on purpose.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from typing import Any

from agent.trace import TurnTrace
from contracts.tools import UserContext

log = logging.getLogger("brancheye.assistant.audit")


def audit_record(user: UserContext, trace: TurnTrace, now: datetime | None = None) -> dict[str, Any]:
    outcome = trace.outcome.removeprefix("fallback:") or "unknown"
    return {
        "at": (now or datetime.now(timezone.utc)).isoformat(timespec="seconds"),
        "request_id": trace.request_id,
        "tenant_id": user.tenant_id,
        "user_id": user.user_id,
        "role": user.role,
        "tools": [{"tool": c["name"], "branch": c.get("branch", ""), "outcome": c["status"]} for c in trace.tool_calls],
        "outcome": outcome,
        "refusal": trace.refusal or None,
        "error_codes": list(trace.error_codes),
    }


def emit(user: UserContext, trace: TurnTrace) -> None:
    log.info("assistant_audit %s", json.dumps(audit_record(user, trace), ensure_ascii=False, sort_keys=True))
