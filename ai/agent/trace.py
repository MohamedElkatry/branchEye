"""Request-level trace of one assistant turn (plan ASSISTANT_AGENTS.md §5.4).

One JSON line per turn on the `brancheye.assistant.trace` logger: route, tier, model, tokens, latency, tool calls and
error codes. Never the user token, the message text, the raw conversation id or any tool payload.
"""

from __future__ import annotations

import hashlib
import json
import logging
import uuid
from dataclasses import asdict, dataclass, field
from typing import Any

log = logging.getLogger("brancheye.assistant.trace")


def conversation_hash(conversation_id: str) -> str:
    return hashlib.sha256(conversation_id.encode()).hexdigest()[:12]


@dataclass
class TurnTrace:
    tenant_id: str
    conversation: str  # sha256 prefix of the conversation id
    request_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    route: str = "single_agent"
    tier: str = "M"  # R/S/M/L effort tier (agent/router.py); without the router every turn is the single agent
    route_reason: str = ""
    sections: list[dict[str, Any]] = field(default_factory=list)  # tier L: each specialist's status and findings
    model: str = ""
    profile: str = ""  # the registry profile (config/models.yaml)
    llm_calls: list[dict[str, Any]] = field(default_factory=list)
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    error_codes: list[str] = field(default_factory=list)
    numbers_rendered: int = 0  # written by code from the model's evidence tags
    numbers_retyped: int = 0  # typed by the model, matched a field, rewritten from it
    numbers_removed: int = 0  # no source: their sentences were removed (from specialists' findings too)
    segments_removed: int = 0
    snapshot_id: str = ""  # the snapshot the turn's branch facts came from
    calendar_version: str = ""  # the Calendar Context Service's version this turn read
    outcome: str = ""
    refusal: str = ""  # why the turn refused (agent/policy.py REASONS); the audit line keeps it
    total_ms: int = 0

    def add_error(self, code: str) -> None:
        value = str(code)  # ErrorCode is a StrEnum: keep the plain string
        if value not in self.error_codes:
            self.error_codes.append(value)

    def emit(self) -> None:
        log.info("assistant_turn %s", json.dumps(asdict(self), ensure_ascii=False, sort_keys=True))
