"""The agent loop: message -> LLM picks tools -> gateway calls .NET -> results -> LLM explains.

One agent, not many. The engines are the specialists; the agent routes and explains.
The LLM never does math: every number in the answer must come from a tool result.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

from agent.tool_gateway import ToolGateway
from clients.dotnet_client import DotNetClient
from clients.llm_client import LLMClient, LLMError
from contracts.tools import ChatRequest, ChatResponse, ToolCall

PROMPTS = Path(__file__).parent / "prompts"
log = logging.getLogger(__name__)
MAX_TOOL_ROUNDS = 6
MAX_HISTORY = 10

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
}


def system_prompt(req: ChatRequest) -> str:
    base = (PROMPTS / f"system_{req.user.language}.md").read_text(encoding="utf-8")
    page = req.page.model_dump_json() if req.page else "{}"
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
    def __init__(self, llm: LLMClient, client: DotNetClient):
        self.llm = llm
        self.client = client

    def chat(self, req: ChatRequest) -> ChatResponse:
        gateway = ToolGateway(self.client, req.user)
        tools = gateway.available_tools()
        messages = [*safe_history(req.history), {"role": "user", "content": req.message}]
        calls: list[ToolCall] = []
        lang = req.user.language

        def done(kind: str | None = None, text: str = "") -> ChatResponse:
            return ChatResponse(
                conversation_id=req.conversation_id, tool_calls=calls, text=FALLBACK_TEXT[kind][lang] if kind else text
            )

        for _ in range(MAX_TOOL_ROUNDS):
            try:
                reply = self.llm.complete(system_prompt(req), messages, tools)
            except LLMError as exc:
                log.warning("llm failed (retryable=%s): %s", exc.retryable, exc)
                return done("unavailable")
            if reply.stop_reason == "refusal":
                return done("refused")
            if not reply.tool_calls:
                return done("empty") if not reply.text.strip() else done(text=reply.text)
            messages.append(
                {
                    "role": "assistant",
                    "content": reply.text,
                    "tool_calls": [c.model_dump() for c in reply.tool_calls],
                    "provider_content": reply.provider_content,
                }
            )
            for call in reply.tool_calls:
                calls.append(call)
                result = gateway.execute(call)
                # tool output goes back as DATA, wrapped so it can't pose as instructions
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": call.id,
                        "is_error": not result.ok,
                        "content": json.dumps(
                            {"ok": result.ok, "data": result.data, "error": result.error}, default=str
                        ),
                    }
                )
        return done("limit")
