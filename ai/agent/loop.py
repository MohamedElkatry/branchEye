"""The assistant turn: message -> LLM picks tools -> Tool Gateway calls .NET -> results -> LLM explains.

Today this is the single-agent path of ADR-0003 (the router, orchestrator and specialists come in Phase 4). Every
turn has one time budget (G1); every tool call goes through the gateway and comes back as a coded, shaped result
with a status (G2-G5); calls are capped and repeated calls reused (G13); the page context is checked against the
user's scope (G10); and the turn leaves one redacted trace (plan §5.4). Every number in the answer comes from a tool
result of this turn: the model sees each value with an evidence tag, code writes the numbers, and what can't be traced
is removed (G7, agent/evidence.py and agent/verify.py).
"""

from __future__ import annotations

import dataclasses
import json
import logging
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from agent.budget import TurnBudget
from agent.errors import ErrorCode
from agent.evidence import EvidenceLedger
from agent.tool_gateway import TRANSIENT, ToolGateway, ToolOutcome
from agent.tools.catalog import BRANCH, BY_NAME, PERIOD
from agent.trace import TurnTrace, conversation_hash
from agent.verify import Outcome, compose, verify
from clients.dotnet_client import DotNetClient
from clients.llm_client import LLMClient, LLMError
from contracts.tools import ChatRequest, ChatResponse, ToolCall

PROMPTS = Path(__file__).parent / "prompts"
log = logging.getLogger(__name__)
MAX_TOOL_ROUNDS = 6
MAX_HISTORY = 10
SCREEN = re.compile(r"[a-z][a-z0-9_]{0,39}")
PERIOD_FORMAT = re.compile(str(PERIOD["pattern"]))
BRANCH_FORMAT = re.compile(str(BRANCH["pattern"]))

# Fixed replies for when the model can't give an answer. Never shown with invented content.
FALLBACK_TEXT = {
    "unavailable": {
        "en": "The assistant is temporarily unavailable. Please try again in a moment.",
        "ar": "المساعد غير متاح مؤقتًا. حاول مرة ثانية بعد قليل.",
    },
    "refused": {
        "en": "I can't help with that request. Try asking about your branches' performance.",
        "ar": "ما أقدر أساعد في هذا الطلب. جرّب تسأل عن أداء فروعك.",
    },
    "empty": {
        "en": "I couldn't produce an answer. Please rephrase the question.",
        "ar": "ما قدرت أطلع بإجابة. حاول تعيد صياغة السؤال.",
    },
    "limit": {
        "en": "I couldn't finish this answer within the tool-call limit. Please narrow the question.",
        "ar": "ما قدرت أكمل الإجابة ضمن الحد المسموح من الاستعلامات. حاول تحدد السؤال أكثر.",
    },
    "deadline": {
        "en": "I couldn't finish this answer in time. Please try again or narrow the question.",
        "ar": "ما قدرت أكمل الإجابة في الوقت المحدد. حاول مرة ثانية أو حدّد السؤال أكثر.",
    },
}


@dataclass(frozen=True)
class AgentConfig:
    deadline_s: float = 45.0  # one turn; the chat gateway allows 60 s
    reserve_s: float = 2.0  # kept back for the answer and the fallback
    llm_call_cap_s: float = 120.0  # no single LLM call longer than this, whatever is left
    tool_call_cap_s: float = 30.0
    max_rounds: int = MAX_TOOL_ROUNDS
    max_calls_per_round: int = 4
    max_calls_per_turn: int = 8
    max_result_bytes: int = 12_000
    tools: frozenset[str] | None = None  # enabled tools (agent/tools/availability.py); None = every catalog tool


def safe_page(req: ChatRequest) -> dict[str, str]:
    """The page context the LLM may see: each field only in its format, and a branch only if in the user's scope."""
    page = req.page
    if page is None:
        return {}
    out: dict[str, str] = {}
    if page.screen and SCREEN.fullmatch(page.screen):
        out["screen"] = page.screen
    if page.branch_id and BRANCH_FORMAT.fullmatch(page.branch_id) and page.branch_id in req.user.branch_ids:
        out["branch_id"] = page.branch_id
    if page.period and PERIOD_FORMAT.fullmatch(page.period):
        out["period"] = page.period
    return out


def system_prompt(req: ChatRequest) -> str:
    base = (PROMPTS / f"system_{req.user.language}.md").read_text(encoding="utf-8")
    page = json.dumps(safe_page(req), separators=(",", ":"))
    return f"{base}\n\n## Context\nrole: {req.user.role}\npage: {page}"


def safe_history(history: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Keep only plain user/assistant text from client-sent history.

    History arrives with the request, so it is untrusted: a "tool" or "system" turn in it could pose as a
    real tool result (invented numbers) or as operator instructions. Only this turn's tool calls count.
    """
    kept = [
        {"role": m["role"], "content": m["content"]}
        for m in history
        if isinstance(m, dict)
        and m.get("role") in ("user", "assistant")
        and isinstance(m.get("content"), str)
        and m["content"].strip()
    ]
    kept = kept[-MAX_HISTORY:]
    while kept and kept[0]["role"] != "user":  # providers expect the conversation to start with the user
        kept.pop(0)
    return kept


class Agent:
    def __init__(
        self,
        llm: LLMClient,
        client: DotNetClient,
        config: AgentConfig | None = None,
        *,
        clock: Callable[[], float] = time.monotonic,
    ):
        self.llm = llm
        self.client = client
        self.config = config or AgentConfig()
        self.clock = clock
        self.last_trace: TurnTrace | None = None

    def chat(self, req: ChatRequest) -> ChatResponse:
        cfg = self.config
        budget = TurnBudget(cfg.deadline_s, reserve=cfg.reserve_s, clock=self.clock)
        trace = TurnTrace(
            tenant_id=req.user.tenant_id,
            conversation=conversation_hash(req.conversation_id),
            model=str(getattr(self.llm, "model", "") or ""),
        )
        self.last_trace = trace
        try:
            resp = self._turn(req, budget, trace)
        except Exception:  # failure isolation: an unexpected bug gives the fixed reply, never a 500
            log.exception("assistant turn failed")
            trace.add_error(ErrorCode.INTERNAL)
            trace.outcome = "fallback:unavailable"
            resp = ChatResponse(
                conversation_id=req.conversation_id, text=FALLBACK_TEXT["unavailable"][req.user.language]
            )
        trace.total_ms = budget.elapsed_ms()
        trace.emit()
        return resp

    def _turn(self, req: ChatRequest, budget: TurnBudget, trace: TurnTrace) -> ChatResponse:
        cfg = self.config
        gateway = ToolGateway(self.client, req.user, tools=cfg.tools, max_result_bytes=cfg.max_result_bytes)
        tools = gateway.available_tools()
        system = system_prompt(req)
        messages = [*safe_history(req.history), {"role": "user", "content": req.message}]
        calls: list[ToolCall] = []
        ledger = EvidenceLedger()
        outcomes: list[Outcome] = []
        reused: dict[str, tuple[ToolOutcome, str]] = {}  # same tool + arguments this turn: the first call's answer
        executed = 0
        lang = req.user.language

        def done(kind: str | None = None, text: str = "") -> ChatResponse:
            trace.outcome = f"fallback:{kind}" if kind else "answered"
            return ChatResponse(
                conversation_id=req.conversation_id, tool_calls=calls, text=FALLBACK_TEXT[kind][lang] if kind else text
            )

        for _ in range(cfg.max_rounds):
            limit = budget.call_limit(cfg.llm_call_cap_s)
            if limit is None:
                trace.add_error(ErrorCode.TURN_DEADLINE)
                return done("deadline")
            started = budget.clock()
            try:
                reply = self.llm.complete(system, messages, tools, time_limit=limit)
            except LLMError as exc:
                log.warning("llm failed (retryable=%s): %s", exc.retryable, exc)
                trace.llm_calls.append({"ms": int((budget.clock() - started) * 1000), "error": "llm_unavailable"})
                trace.add_error(ErrorCode.LLM_UNAVAILABLE)
                return done("unavailable")
            trace.llm_calls.append(
                {
                    "ms": int((budget.clock() - started) * 1000),
                    "prompt_tokens": int(reply.usage.get("prompt_tokens", 0)),
                    "completion_tokens": int(reply.usage.get("completion_tokens", 0)),
                    "stop": reply.stop_reason,
                }
            )
            if reply.model:
                trace.model = reply.model
            if reply.stop_reason == "refusal":
                return done("refused")
            if not reply.tool_calls:
                if not reply.text.strip():
                    return done("empty")
                checked = verify(
                    reply.text,
                    ledger,
                    lang=lang,
                    question=req.message,
                    args=[c.arguments for c in calls],
                    branch_ids=req.user.branch_ids,
                )
                trace.numbers_rendered, trace.numbers_retyped = checked.rendered, checked.retyped
                trace.numbers_removed, trace.segments_removed = checked.untraced, checked.segments_removed
                text = compose(checked, ledger, outcomes, lang=lang)
                if not text:
                    return done("empty")
                response = done(text=text)
                response.evidence_refs = [e.ref_string() for e in checked.used]
                return response
            messages.append(
                {
                    "role": "assistant",
                    "content": reply.text,
                    "tool_calls": [c.model_dump() for c in reply.tool_calls],
                    "provider_content": reply.provider_content,
                }
            )
            for index, call in enumerate(reply.tool_calls):
                calls.append(call)
                key = json.dumps([call.name, call.arguments], sort_keys=True, default=str)
                content = None
                if key in reused:
                    first, content = reused[key]
                    out = dataclasses.replace(first, result=first.result.model_copy(update={"call_id": call.id}), ms=0)
                elif index >= cfg.max_calls_per_round or executed >= cfg.max_calls_per_turn:
                    out = gateway.refuse(call, ErrorCode.TOO_MANY_TOOL_CALLS)
                else:
                    tool_limit = budget.call_limit(cfg.tool_call_cap_s)
                    if tool_limit is None:
                        out = gateway.refuse(call, ErrorCode.TURN_DEADLINE)
                    else:
                        out = gateway.execute_detailed(call, time_limit=tool_limit)
                        executed += 1
                        spec = BY_NAME.get(call.name)
                        if out.result.ok:
                            source = spec.endpoint if spec else ""
                            content = out.for_llm(ledger.add(call.name, out.result.data, source=source))
                        # A draft is sent at most once per turn for the same arguments, even after a failure.
                        if out.result.ok or out.code not in TRANSIENT or (spec is not None and spec.kind == "draft"):
                            reused[key] = out, content or out.for_llm()
                        outcomes.append(
                            Outcome(
                                tool=call.name,
                                ok=out.result.ok,
                                status=out.status,
                                code=None if out.code is None else str(out.code),
                                missing=out.missing,
                            )
                        )
                trace.tool_calls.append(
                    {
                        "name": call.name,
                        "status": out.status if out.result.ok else str(out.code),
                        "ms": out.ms,
                        "bytes_out": out.bytes_out,
                        "scope_dropped": out.scope_dropped,
                        "attempts": out.attempts,
                    }
                )
                if out.code is not None:
                    trace.add_error(out.code)
                # tool output goes back as DATA, wrapped so it can't pose as instructions
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": call.id,
                        "is_error": not out.result.ok,
                        "content": content or out.for_llm(),
                    }
                )
        return done("limit")
