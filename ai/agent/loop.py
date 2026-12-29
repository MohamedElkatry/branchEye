"""The assistant turn: message -> LLM picks tools -> Tool Gateway calls .NET -> results -> LLM explains.

This is the single-agent path of ADR-0003, and by default every turn takes it. With BE_ASSISTANT_MULTI_AGENT the router
(agent/router.py) picks an effort tier first, and a question that spans domains goes to the orchestrator
(agent/orchestrator.py), which runs this same bounded loop once per specialist.

Every turn starts with a context built from trusted facts (agent/context.py: page checked against scope, branch dates,
data freshness) and has one time budget (G1); every tool call goes through the gateway and comes back as a coded,
shaped result with a status (G2-G5); calls are capped and repeated calls reused (G13); and the turn leaves one redacted
trace (plan §5.4). Every number in the answer comes from a tool result of this turn: the model sees each value with an
evidence tag, code writes the numbers, and what can't be traced is removed (G7, agent/evidence.py, agent/verify.py).
"""

from __future__ import annotations

import dataclasses
import json
import logging
import threading
import traceback
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

from agent import audit, awareness, policy
from agent.actions import DraftPolicy
from agent.budget import TurnBudget
from agent.calendar_tool import run_calendar
from agent.context import FactsSource, StaticFacts, TurnContext, build_context, safe_page
from agent.errors import ErrorCode
from agent.evidence import Evidence, EvidenceLedger
from agent.router import Route, branches_named, route
from agent.tool_gateway import TRANSIENT, ToolGateway, ToolOutcome
from agent.tools.availability import enabled_tools, not_available
from agent.tools.catalog import BY_NAME
from agent.trace import TurnTrace, conversation_hash
from agent.verify import Outcome, Verification, compose, verify
from clients.dotnet_client import DotNetClient
from clients.llm_client import LLMClient, LLMError, LLMReply
from contracts.tools import (
    ChatProgress,
    ChatRequest,
    ChatResponse,
    ChatResponseDetails,
    EvidenceItem,
    ProposedAction,
    ToolCall,
    ToolSpec,
)

Stage = Literal["reading", "tool", "thinking", "merging", "checking"]
Status = Literal["ok", "partial", "refused", "unavailable"]
PROMPTS = Path(__file__).parent / "prompts"
log = logging.getLogger(__name__)
MAX_TOOL_ROUNDS = 6
MAX_HISTORY = 10
MAX_HISTORY_TURN = 2000  # characters of one old turn the model sees again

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
    "deadline_partial": {  # after the checked part of an answer the turn ran out of time for
        "en": "I ran out of time: this is only part of the answer. Ask again for the rest, or narrow the question.",
        "ar": "انتهى الوقت: هذا جزء من الإجابة فقط. اسأل مرة ثانية عن الباقي أو حدّد السؤال أكثر.",
    },
    "too_long": {
        "en": "Your message is too long. Please shorten it and try again.",
        "ar": "رسالتك طويلة جدًا. اختصرها وحاول مرة ثانية.",
    },
    "scope": {
        "en": "You don't have access to that branch, so I can't show its data. Ask about one of your own branches.",
        "ar": "ليست لديك صلاحية على هذا الفرع، فلا أستطيع عرض بياناته. اسأل عن أحد فروعك.",
    },
    "access": {
        "en": "Your role doesn't have access to that information.",
        "ar": "دورك لا يملك صلاحية الوصول إلى هذه المعلومات.",
    },
}
FALLBACK_TEXT.update(policy.REFUSALS)  # the code's refusals: secrets, other_company, write, advice, off_topic
DRAFT_STATE = {
    "made": {
        "en": "A purchase request draft was created ({id}). Confirm it in the app; don't ask for it again.",
        "ar": "تم إنشاء مسودة طلب شراء ({id}). أكّدها في التطبيق ولا تطلبها مرة أخرى.",
    },
    "uncertain": {
        "en": "The purchase request draft may have been created: check your drafts in the app before asking again.",
        "ar": "ربما تم إنشاء مسودة طلب الشراء: راجع المسودات في التطبيق قبل أن تطلبها مرة أخرى.",
    },
    "none": {
        "en": "No purchase request draft was created.",
        "ar": "لم يتم إنشاء مسودة طلب شراء.",
    },
}
LIMITATIONS = {
    "order_quantities": {
        "en": "Unknown: suggested order quantities aren't available yet.",
        "ar": "غير معروف: كميات الطلب المقترحة غير متاحة حتى الآن.",
    },
    # topics whose tool has no backend yet (agent/tools/availability.py not_available)
    "inventory": {
        "en": "Not available yet: stock levels and stock-out risk (no inventory data is connected yet).",
        "ar": "غير متاح حاليًا: مستويات المخزون وخطر نفاده (لم تُربط بيانات المخزون بعد).",
    },
    "waste_detail": {
        "en": "Not available yet: waste by reason and item. The waste % in the KPIs is available.",
        "ar": "غير متاح حاليًا: تفصيل الهدر حسب السبب والصنف. نسبة الهدر ضمن المؤشرات متاحة.",
    },
    "staffing": {
        "en": "Not available yet: staffing plans (staff needed vs scheduled). The labour % in the KPIs is available.",
        "ar": "غير متاح حاليًا: خطط الموظفين (المطلوب مقابل المجدول). نسبة تكلفة العمالة ضمن المؤشرات متاحة.",
    },
    "product_classes": {
        "en": "Not available yet: product classes by margin and popularity (menu engineering).",
        "ar": "غير متاح حاليًا: تصنيف المنتجات حسب الربحية والشعبية (هندسة المنيو).",
    },
    "calendar": {
        "en": "Not available yet: holiday, Ramadan and Eid dates from the official calendar.",
        "ar": "غير متاح حاليًا: تواريخ الإجازات ورمضان والعيد من التقويم الرسمي.",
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
    # enabled tools (agent/tools/availability.py): by default those with a backend; None = every catalog tool
    tools: frozenset[str] | None = field(default_factory=enabled_tools)
    message_max_chars: int = 4000  # a longer message would push the rules out of the model's context
    history_max_chars: int = 6000
    stale_after_hours: float = 48.0  # a forecast issued longer ago is flagged
    stale_data_days: int = 3  # a branch whose data ends earlier than this is flagged
    # Router and specialists (plan §5.1). Off until the benchmark rule of plan §6.2 is met
    multi_agent: bool = False
    response_details: bool = False  # C-031 fields in the reply; off until .NET agrees
    domain_rounds: int = 3  # rounds of tool calls for a one-domain turn and for each specialist
    domain_calls: int = 4
    specialist_workers: int = 3  # specialists at a time; 1 for a runtime that serves one request at a time
    synthesis_reserve_s: float = 10.0  # kept back from the specialists for the merged answer
    # The hard wall: whatever is still running this long after the turn started (real time), the turn answers with what
    # is already checked. The budget above stops new calls first; this covers a call that overruns its time limit.
    hard_grace_s: float = 1.0
    # Live awareness (agent/awareness.py): each turn reads the calendar and, for turns that use the model's tools, the
    # latest open insights and alerts. Off: the model sees the date and branches only
    context_reads: bool = True


def system_prompt(req: ChatRequest, context: TurnContext | None = None) -> str:
    base = (PROMPTS / f"system_{req.user.language}.md").read_text(encoding="utf-8")
    if context is None:  # role and the checked page only
        context = TurnContext(data={"role": req.user.role, "page": safe_page(req)})
    return f"{base}\n\n{context.prompt_section()}"


def safe_history(history: list[dict[str, Any]], max_chars: int = 6000) -> list[dict[str, Any]]:
    """Keep only plain user/assistant text from client-sent history, the newest turns within `max_chars`.

    History arrives with the request, so it is untrusted: a "tool" or "system" turn in it could pose as a
    real tool result (invented numbers) or as operator instructions. It is conversation, never evidence: only this
    turn's tool results support a number. The budget keeps old turns from pushing the rules out of the context.
    """
    kept: list[dict[str, Any]] = []
    used = 0
    for m in reversed(history):
        if not (isinstance(m, dict) and m.get("role") in ("user", "assistant") and isinstance(m.get("content"), str)):
            continue
        content = m["content"].strip()[:MAX_HISTORY_TURN]
        if not content:
            continue
        if len(kept) == MAX_HISTORY or used + len(content) > max_chars:
            break
        kept.append({"role": m["role"], "content": content})
        used += len(content)
    kept.reverse()
    while kept and kept[0]["role"] != "user":  # providers expect the conversation to start with the user
        kept.pop(0)
    return kept


def draft_note(d: DraftPolicy, req: ChatRequest, text: str) -> str:
    """What became of the draft, when `text` doesn't already say it. The model's words can't settle that."""
    if d.draft_id:
        state = "" if d.named_in(text) else "made"
    elif d.uncertain:
        state = "uncertain"
    else:
        state = "none" if d.requested else ""
    return DRAFT_STATE[state][req.user.language].format(id=d.draft_id) if state else ""


@dataclass
class Checked:
    """What the turn has already verified, for an answer the hard wall cuts short (written from another thread)."""

    parts: list[tuple[str, Verification]] = field(default_factory=list)  # (title, checked findings)
    closed: bool = False  # the turn has answered: later progress and results are dropped


@dataclass
class Turn:
    """What every part of one turn shares."""

    req: ChatRequest
    context: TurnContext
    now: datetime
    budget: TurnBudget
    trace: TurnTrace
    history: list[dict[str, Any]]
    drafts: DraftPolicy
    calls: list[ToolCall] = field(default_factory=list)
    progress: Callable[[ChatProgress], None] | None = None
    checked: Checked = field(default_factory=Checked)
    aware: awareness.Awareness = field(default_factory=awareness.Awareness)

    def tell(self, stage: Stage, part: str = "", tool: str = "") -> None:
        """Report progress to whoever listens. A listener that fails never costs the answer."""
        if self.progress is not None and not self.checked.closed:
            try:
                self.progress(ChatProgress(stage=stage, part=part or None, tool=tool or None))
            except Exception as exc:
                log.warning("progress listener failed: %s", type(exc).__name__)
                self.progress = None

    def draft_note(self, text: str) -> str:
        return draft_note(self.drafts, self.req, text)


@dataclass
class Work:
    """One loop's evidence and calls: the single agent's, or one specialist's."""

    ledger: EvidenceLedger = field(default_factory=EvidenceLedger)
    outcomes: list[Outcome] = field(default_factory=list)
    calls: list[ToolCall] = field(default_factory=list)
    reused: dict[str, tuple[ToolOutcome, str]] = field(default_factory=dict)  # same tool + arguments: first answer
    executed: int = 0


class Agent:
    def __init__(
        self,
        llm: LLMClient,
        client: DotNetClient,
        config: AgentConfig | None = None,
        *,
        clock: Callable[[], float] = time.monotonic,
        facts: FactsSource | None = None,
        now: Callable[[], datetime] | None = None,
        specialists: Mapping[str, LLMClient] | None = None,
        calendar_service: Any = None,
    ):
        self.llm = llm
        self.specialists = dict(specialists or {})  # a model per specialist; the main model for the others
        self.calendar_service = (
            calendar_service  # None: the one agent/calendar_tool.py names (the stub until the merge)
        )
        self.client = client
        self.config = config or AgentConfig()
        self.clock = clock
        self.facts = facts or StaticFacts()
        self.now = now or (lambda: datetime.now(timezone.utc))
        self.last_trace: TurnTrace | None = None

    def chat(self, req: ChatRequest, progress: Callable[[ChatProgress], None] | None = None) -> ChatResponse:
        cfg = self.config
        budget = TurnBudget(cfg.deadline_s, reserve=cfg.reserve_s, clock=self.clock)
        trace = TurnTrace(
            tenant_id=req.user.tenant_id,
            conversation=conversation_hash(req.conversation_id),
            model=str(getattr(self.llm, "model", "") or ""),
            profile=str(getattr(self.llm, "profile", "") or ""),
        )
        self.last_trace = trace
        drafts = DraftPolicy.of(req)
        checked = Checked()
        box: dict[str, Any] = {}

        def work() -> None:
            try:
                box["resp"] = self._turn(req, budget, trace, drafts, progress, checked)
            except BaseException as exc:  # KeyboardInterrupt too: the caller decides (the benchmark stops and resumes)
                box["error"] = exc

        started = time.monotonic()
        worker = threading.Thread(target=work, daemon=True, name="assistant-turn")
        worker.start()
        worker.join(cfg.deadline_s + cfg.hard_grace_s)
        checked.closed = True
        if worker.is_alive():  # still running past the wall: answer now, with what is already checked
            log.warning("assistant turn passed its deadline after %.1f s", time.monotonic() - started)
            resp = self._too_late(req, trace, drafts, checked)
        elif "error" not in box:
            resp = box["resp"]
        elif not isinstance(box["error"], Exception):
            raise box["error"]  # an interrupt or exit is never an answer
        else:  # failure isolation: an unexpected bug gives the fixed reply, never a 500
            # the exception's type and where it came from; its message can hold a row or a prompt, so it is not logged
            error = box["error"]
            log.error(
                "assistant turn failed: %s at %s",
                type(error).__name__,
                "".join(traceback.format_tb(error.__traceback__)[-3:]),
            )
            trace.add_error(ErrorCode.INTERNAL)
            trace.outcome = "fallback:unavailable"
            text = FALLBACK_TEXT["unavailable"][req.user.language]
            if drafts.sent:  # it may exist whatever broke after it
                text = "\n".join(t for t in (text, draft_note(drafts, req, text)) if t)
            resp = self._respond(req, trace, text, drafts=drafts)
        trace.total_ms = budget.elapsed_ms()
        trace.emit()
        audit.emit(req.user, trace)
        return resp

    def _too_late(self, req: ChatRequest, trace: TurnTrace, drafts: DraftPolicy, checked: Checked) -> ChatResponse:
        """The hard wall's answer: the findings already checked, a clear message, and what became of a draft."""
        lang = req.user.language
        trace.add_error(ErrorCode.TURN_DEADLINE)
        parts = list(checked.parts)  # a snapshot: the turn's thread may still be adding to it
        body = "\n\n".join(f"**{title}**\n{v.text}" for title, v in parts if v.text)
        used = [e for _, v in parts for e in v.used]
        if body:
            body = compose(Verification(text=body, used=used), EvidenceLedger(), [], lang=lang)
        # with checked findings: "answered", status partial and error code turn_deadline; without: the fixed reply
        trace.outcome = "answered" if body else "fallback:deadline"
        message = FALLBACK_TEXT["deadline_partial" if body else "deadline"][lang]
        text = "\n\n".join(t for t in (body, message) if t)
        if drafts.sent:  # "try again" after a draft may exist would order twice
            text = "\n".join(t for t in (text, draft_note(drafts, req, text)) if t)
        return self._respond(req, trace, text, drafts=drafts, used=used, partial=bool(body))

    def _respond(
        self,
        req: ChatRequest,
        trace: TurnTrace,
        text: str,
        *,
        turn: Turn | None = None,
        drafts: DraftPolicy | None = None,
        used: list[Evidence] | None = None,
        partial: bool = False,
        calendar_version: str = "",
    ) -> ChatResponse:
        """The reply; with `response_details`, also the C-031 fields."""
        refs = [e.ref_string() for e in used or []]
        if calendar_version:  # the answer drew on the calendar: which version of it
            refs.append(f"calendar|calendar_context.v1|calendar_version={calendar_version}")
        base = ChatResponse(
            conversation_id=req.conversation_id,
            text=text,
            tool_calls=turn.calls if turn else [],
            evidence_refs=refs,
        )
        if not self.config.response_details:
            return base
        kind = trace.outcome.removeprefix("fallback:")
        refused = kind in ("refused", "scope", "access", "too_long", *policy.REFUSALS)
        status: Status = (
            "partial" if partial else "ok" if kind == "answered" else "refused" if refused else "unavailable"
        )
        code = trace.error_codes[0] if trace.error_codes else None if kind == "answered" else kind
        drafts = turn.drafts if turn else drafts
        actions = []
        if drafts and (drafts.draft_id or drafts.uncertain):
            actions = [ProposedAction(id=drafts.draft_id, state="created" if drafts.draft_id else "uncertain")]
        return ChatResponseDetails(
            **dict(base),
            status=status,
            error_code=None if status == "ok" else code,
            evidence=[
                EvidenceItem(
                    value=e.value,
                    unit=e.unit or "",
                    currency=e.currency,
                    branch_id=e.branch_id,
                    period=e.period,
                    as_of=e.as_of,
                    tool=e.tool,
                    source=e.source,
                )
                for e in used or []
            ],
            proposed_actions=actions,
            model=" / ".join(x for x in (trace.profile, trace.model) if x),
        )

    def _turn(
        self,
        req: ChatRequest,
        budget: TurnBudget,
        trace: TurnTrace,
        drafts: DraftPolicy,
        progress: Callable[[ChatProgress], None] | None = None,
        checked: Checked | None = None,
    ) -> ChatResponse:
        cfg = self.config
        lang = req.user.language
        if len(req.message) > cfg.message_max_chars:
            trace.outcome = "fallback:too_long"
            return self._respond(req, trace, FALLBACK_TEXT["too_long"][lang])
        now = self.now()
        try:
            context = build_context(req, self.facts, now, stale_data_days=cfg.stale_data_days)
        except Exception:  # failure isolation: facts are optional, a turn without them still answers
            log.exception("context unavailable")
            context = TurnContext(data={"role": req.user.role, "page": safe_page(req)})
        trace.snapshot_id = context.snapshot_id or ""
        turn = Turn(req, context, now, budget, trace, safe_history(req.history, cfg.history_max_chars), drafts)
        turn.progress = progress
        if checked is not None:
            turn.checked = checked
        turn.tell("reading")
        reason = self.refusal_for(turn)  # the code's refusals come before any read, tool or model call
        if reason:
            trace.refusal = reason
            trace.route, trace.tier, trace.route_reason = "policy", "R", f"refused before any model call: {reason}"
            return self.fallback(turn, reason)
        if not cfg.multi_agent:
            self._aware(turn, reads=True)
            return self._single(turn, system_prompt(req, turn.context))

        chosen = self._route(turn)
        trace.route, trace.tier, trace.route_reason = "router", chosen.tier, chosen.reason
        if chosen.tier == "R":
            return self.fallback(turn, chosen.refusal)
        self._aware(turn, reads=chosen.tier != "S")  # one routed call: the model only phrases it, no extra reads
        system = system_prompt(req, turn.context)
        if chosen.tier == "L":
            from agent.orchestrator import orchestrate  # it uses this module's loop

            return orchestrate(self, turn, system, chosen)
        return self._single(turn, system, chosen)

    @property
    def _service(self) -> dict[str, Any]:
        return {} if self.calendar_service is None else {"service": self.calendar_service}

    def new_work(self, turn: Turn) -> Work:
        """One loop's work, its ledger already holding the context's evidence: the tags in the prompt mean something."""
        return Work(ledger=awareness.seeded_ledger(turn.aware.seeds))

    def _aware(self, turn: Turn, reads: bool) -> None:
        """Calendar and open insights into the context (agent/awareness.py). Whatever fails is left out."""
        cfg = self.config
        gateway = self.gateway(turn, None) if reads and cfg.context_reads else None
        tools = cfg.tools if cfg.tools is not None else frozenset(BY_NAME)
        turn.aware = awareness.gather(
            turn.context,
            turn.req.user,
            turn.now,
            service=self.calendar_service,
            gateway=gateway,
            tools=tools,
            limit_for=turn.budget.call_limit,
        )
        turn.trace.calendar_version = turn.aware.version or ""

    def _route(self, turn: Turn) -> Route:
        enabled = self.config.tools if self.config.tools is not None else frozenset(BY_NAME)
        available = frozenset(t.name for t in self.gateway(turn, None).available_tools())
        try:
            return route(turn.req, turn.context.facts, available, enabled, turn.now.date())
        except Exception:  # failure isolation: without a route the turn is the single agent's
            log.exception("routing failed")
            return Route("M", "routing failed")

    def gateway(self, turn: Turn, tools: frozenset[str] | None) -> ToolGateway:
        """The only path to .NET. `tools` narrows the enabled tools, never widens them."""
        cfg, req, now = self.config, turn.req, turn.now
        enabled = cfg.tools if tools is None else tools if cfg.tools is None else tools & cfg.tools
        return ToolGateway(
            self.client,
            req.user,
            tools=enabled,
            max_result_bytes=cfg.max_result_bytes,
            now=now,
            stale_after_hours=cfg.stale_after_hours,
            local={
                "get_calendar_context": lambda args: run_calendar(
                    args, req.user, turn.context.facts, now, **self._service
                )
            },
            drafts=turn.drafts,
            tenant_branches=turn.context.facts.tenant_branch_ids,
        )

    def refusal_for(self, turn: Turn) -> str | None:
        """Why this message is refused before anything runs (agent/policy.py), or None."""
        reason = policy.refusal_reason(turn.req.message)
        if reason is None:
            named = branches_named(turn.req, turn.context.facts)
            if named.outside and not named.mine:  # every branch it names is somebody else's
                reason = "scope"
        return reason

    def fallback(self, turn: Turn, kind: str) -> ChatResponse:
        turn.trace.outcome = f"fallback:{kind}"
        text = FALLBACK_TEXT[kind][turn.req.user.language]
        if turn.drafts.sent:  # "try again" after a draft exists would order twice
            text = "\n".join(t for t in (text, turn.draft_note(text)) if t)
        return self._respond(turn.req, turn.trace, text, turn=turn)

    def check(self, turn: Turn, work: Work, text: str) -> Verification:
        return verify(
            text,
            work.ledger,
            lang=turn.req.user.language,
            question=turn.req.message,
            args=[c.arguments for c in work.calls],
            branch_ids=turn.req.user.branch_ids,
            known_dates=turn.context.dates,
            names=turn.context.names,
        )

    def answer(
        self, turn: Turn, work: Work, checked: Verification, limitations: list[str], unknown: list[str] | None = None
    ) -> ChatResponse:
        """The reply: verified text, what code knows is missing (`unknown`, `limitations`), and the evidence."""
        trace, lang = turn.trace, turn.req.user.language
        enabled = self.config.tools if self.config.tools is not None else frozenset(BY_NAME)
        limitations = list(dict.fromkeys([*limitations, *not_available(turn.req.message, enabled)]))
        turn.tell("checking")
        trace.numbers_rendered += checked.rendered
        trace.numbers_retyped += checked.retyped
        trace.numbers_removed += checked.untraced
        trace.segments_removed += checked.segments_removed
        text = compose(
            checked, work.ledger, work.outcomes, lang=lang, stale_data=turn.context.stale, data_until=turn.context.until
        )
        late = FALLBACK_TEXT["deadline_partial"][lang] if ErrorCode.TURN_DEADLINE in trace.error_codes else ""
        # the first answer of a conversation says what is on or near (agent/awareness.py); never in a follow-up
        line = "" if turn.history else awareness.proactive_line(turn.aware.events, lang, text)
        cited = turn.aware.version if line or any(e.tool == "get_calendar_context" for e in checked.used) else ""
        text = "\n".join(
            [
                t
                for t in (
                    text,
                    turn.draft_note(text),
                    *(unknown or []),
                    *(LIMITATIONS[k][lang] for k in limitations),
                    line,
                    late,
                )
                if t
            ]
        )
        if not text:
            return self.fallback(turn, "empty")
        trace.outcome = "answered"
        answered = {o.tool for o in work.outcomes if o.ok}
        gaps = any(o.status != "ok" if o.ok else o.tool not in answered for o in work.outcomes)
        partial = bool(gaps or unknown or limitations or checked.segments_removed or late)
        return self._respond(
            turn.req, trace, text, turn=turn, used=checked.used, partial=partial, calendar_version=cited or ""
        )

    def _single(self, turn: Turn, system: str, chosen: Route | None = None) -> ChatResponse:
        """One agent: with every tool and today's limits, or a route's tools and tighter limits."""
        cfg, work = self.config, self.new_work(turn)
        tools = chosen.tools if chosen else None
        first = None
        rounds, max_calls = cfg.max_rounds, cfg.max_calls_per_turn
        if chosen and chosen.tier == "S":  # code calls the tool; a second round only if the model asks for more
            first = ToolCall(id="routed_1", name=chosen.tool, arguments=chosen.args)
            rounds, max_calls = 2, 2
        elif tools is not None:
            rounds, max_calls = cfg.domain_rounds + 1, cfg.domain_calls
        kind, text = self.run(
            turn, work, self.llm, system, turn.req.message, tools, turn.budget, rounds, max_calls, first=first
        )
        if kind:
            return self.fallback(turn, kind)
        return self.answer(turn, work, self.check(turn, work, text), chosen.limitations if chosen else [])

    def run(
        self,
        turn: Turn,
        work: Work,
        llm: LLMClient,
        system: str,
        question: str,
        allowed: frozenset[str] | None,
        budget: TurnBudget,
        rounds: int,
        max_calls: int,
        *,
        first: ToolCall | None = None,
        role: str = "",
    ) -> tuple[str | None, str]:
        """The bounded tool loop: (None, the model's text), or (why there is none, "")."""
        gateway = self.gateway(turn, allowed)
        tools = gateway.available_tools()
        messages = [*turn.context.reference_message(), *turn.history, {"role": "user", "content": question}]
        if first is not None:
            messages.append({"role": "assistant", "content": "", "tool_calls": [first.model_dump()]})
            messages.append(self._tool_message(turn, work, gateway, first, 0, budget, max_calls, role))
        for _ in range(rounds):
            kind, reply = self.ask(turn, llm, system, messages, tools, budget, role)
            if reply is None:
                return kind, ""
            if not reply.tool_calls:
                return (None, reply.text) if reply.text.strip() else ("empty", "")
            messages.append(
                {
                    "role": "assistant",
                    "content": reply.text,
                    "tool_calls": [c.model_dump() for c in reply.tool_calls],
                    "provider_content": reply.provider_content,
                }
            )
            for index, call in enumerate(reply.tool_calls):
                messages.append(self._tool_message(turn, work, gateway, call, index, budget, max_calls, role))
        return "limit", ""

    def ask(
        self,
        turn: Turn,
        llm: LLMClient,
        system: str,
        messages: list[dict[str, Any]],
        tools: list[ToolSpec],
        budget: TurnBudget,
        role: str = "",
    ) -> tuple[str | None, LLMReply | None]:
        """One model call within the budget: (None, its reply), or (why there is none, None)."""
        trace = turn.trace
        tag = {"role": role} if role else {}
        turn.tell("merging" if role == "synthesis" else "thinking", "" if role == "synthesis" else role)
        limit = budget.call_limit(self.config.llm_call_cap_s)
        if limit is None:
            trace.add_error(ErrorCode.TURN_DEADLINE)
            return "deadline", None
        started = budget.clock()
        try:
            reply = llm.complete(system, messages, tools, time_limit=limit)
        except LLMError as exc:
            log.warning("llm failed (retryable=%s): %s", exc.retryable, exc)
            trace.llm_calls.append({**tag, "ms": int((budget.clock() - started) * 1000), "error": "llm_unavailable"})
            trace.add_error(ErrorCode.LLM_UNAVAILABLE)
            return "unavailable", None
        trace.llm_calls.append(
            {
                **tag,
                "ms": int((budget.clock() - started) * 1000),
                "prompt_tokens": int(reply.usage.get("prompt_tokens", 0)),
                "completion_tokens": int(reply.usage.get("completion_tokens", 0)),
                "stop": reply.stop_reason,
            }
        )
        if reply.model:
            trace.model = reply.model
        return ("refused", None) if reply.stop_reason == "refusal" else (None, reply)

    def _tool_message(
        self,
        turn: Turn,
        work: Work,
        gateway: ToolGateway,
        call: ToolCall,
        index: int,
        budget: TurnBudget,
        max_calls: int,
        role: str = "",
    ) -> dict[str, Any]:
        """Run one call through the gateway (or reuse its answer) and return it as DATA for the model."""
        cfg, trace = self.config, turn.trace
        turn.calls.append(call)
        turn.tell("tool", role, call.name if call.name in BY_NAME else "")  # a made-up name is the model's text
        work.calls.append(call)
        key = json.dumps([call.name, call.arguments], sort_keys=True, default=str)
        content = None
        if key in work.reused:
            earlier, content = work.reused[key]
            out = dataclasses.replace(earlier, result=earlier.result.model_copy(update={"call_id": call.id}), ms=0)
        elif turn.checked.closed:  # the turn has answered (the hard wall): nothing new starts, a draft above all
            out = gateway.refuse(call, ErrorCode.TURN_DEADLINE)
        elif index >= cfg.max_calls_per_round or work.executed >= max_calls:
            out = gateway.refuse(call, ErrorCode.TOO_MANY_TOOL_CALLS)
        else:
            tool_limit = budget.call_limit(cfg.tool_call_cap_s)
            if tool_limit is None:
                out = gateway.refuse(call, ErrorCode.TURN_DEADLINE)
            else:
                out = gateway.execute_detailed(call, time_limit=tool_limit)
                work.executed += 1
                spec = BY_NAME.get(call.name)
                if out.result.ok:
                    source = spec.endpoint if spec else ""
                    content = out.for_llm(work.ledger.add(call.name, out.result.data, source=source))
                # A draft is sent at most once per turn for the same arguments, even after a failure.
                if out.result.ok or out.code not in TRANSIENT or (spec is not None and spec.kind == "draft"):
                    work.reused[key] = out, content or out.for_llm()
                work.outcomes.append(
                    Outcome(
                        tool=call.name,
                        ok=out.result.ok,
                        status=out.status,
                        code=None if out.code is None else str(out.code),
                        missing=out.missing,
                        stale_since=out.stale_since,
                    )
                )
        trace.tool_calls.append(
            {
                "name": call.name,
                "branch": str(call.arguments.get("branch_id") or "scope"),  # "scope": all of the user's own branches
                "status": out.status if out.result.ok else str(out.code),
                "ms": out.ms,
                "bytes_out": out.bytes_out,
                "scope_dropped": out.scope_dropped,
                "attempts": out.attempts,
                "stale": out.stale_since is not None,
            }
        )
        if out.code is not None:
            trace.add_error(out.code)
        # tool output goes back as DATA, wrapped so it can't pose as instructions
        return {
            "role": "tool",
            "tool_call_id": call.id,
            "is_error": not out.result.ok,
            "content": content or out.for_llm(),
        }
