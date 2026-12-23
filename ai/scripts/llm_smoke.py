"""Live smoke test of the real LLM through the agent loop (costs a few cents per run).

Uses a stub .NET that returns fixed KPI data, so it checks the LLM wiring only (strict tools, tool loop,
Arabic/English answers, refusal/error handling), not real data.

  export ANTHROPIC_API_KEY=...            # or BE_LLM_API_KEY
  python -m scripts.llm_smoke
"""

from __future__ import annotations

import json
import time
from typing import Literal, cast

from agent.loop import Agent
from app.settings import Settings
from clients.dotnet_client import DotNetClient
from clients.llm_client import get_llm
from contracts.tools import ChatRequest, UserContext

KPIS = {
    "period": "this_month",
    "branch_id": "3",
    "currency": "SAR",
    "source": "dotnet:/ai/tools/kpis",
    "net_sales": 182450.0,
    "orders": 6120,
    "cost_of_sales_pct": 31.4,
    "labour_pct": 22.8,
}

QUESTIONS: list[tuple[Literal["ar", "en"], str]] = [
    ("en", "What are net sales for branch 3 this month?"),
    ("ar", "كم المبيعات الصافية لفرع 3 هالشهر؟"),
    ("ar", "وش نسبة الـ food cost في فرع 3 this month؟"),
]


class StubDotNet:
    def __init__(self):
        self.calls = []

    def call_tool(self, method, endpoint, args, user_token, tenant_id=None, timeout=None):
        self.calls.append((endpoint, args))
        return KPIS


def main() -> None:
    s = Settings()
    llm = get_llm(
        s.llm_provider or "anthropic",
        s.llm_model,
        s.llm_api_key,
        timeout=s.llm_timeout_s,
        max_retries=s.llm_max_retries,
        max_tokens=s.llm_max_tokens,
        effort=s.llm_effort,
        fallbacks=s.llm_fallbacks,
    )
    for lang, q in QUESTIONS:
        dotnet = StubDotNet()
        user = UserContext(
            tenant_id="smoke",
            user_id="u",
            role="branch_manager",
            branch_ids=["3"],
            permissions=["analytics.read"],
            language=lang,
            user_token="stub",
        )
        t0 = time.perf_counter()
        r = Agent(llm, cast(DotNetClient, dotnet)).chat(ChatRequest(conversation_id="smoke", message=q, user=user))
        print(
            json.dumps(
                {"q": q, "seconds": round(time.perf_counter() - t0, 2), "tool_calls": dotnet.calls, "answer": r.text},
                ensure_ascii=False,
                indent=2,
            )
        )


if __name__ == "__main__":
    main()
