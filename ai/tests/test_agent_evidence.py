"""Phase 2 end to end: the loop shows tagged results to the model, writes the numbers itself, fills evidence_refs,
says what is missing, and counts what it removed. The golden KPI cases come out exact when the model uses tags."""

import json
import re
from typing import Any

import httpx
import pytest

from agent.loop import Agent
from clients.dotnet_client import DotNetClient
from clients.llm_client import LLMReply, ScriptedLLM
from contracts.tools import ChatRequest, ToolCall
from eval.agent_eval import DEFAULT_CASES, run_case
from tests.test_agent import FakeDotNet, user


def tags_for(content: str, values: list[float]) -> list[str]:
    """The tag the model was shown next to each value (first match)."""
    found = []
    for value in values:
        number = int(value) if value == int(value) else value
        m = re.search(rf"\"(?:{re.escape(str(value))}|{number}) (\{{\{{ev:\d+\}}\}})\"", content)
        assert m, f"{value} was not shown to the model: {content[:400]}"
        found.append(m.group(1))
    return found


class TagCopier:
    """A model that does what the prompt asks: call the tool, then state each value by its tag."""

    def __init__(self, call: ToolCall, values: list[float], lang: str = "en"):
        self.call, self.values, self.lang = call, values, lang

    def complete(self, system, messages, tools, time_limit=None) -> LLMReply:
        results = [m for m in messages if m["role"] == "tool"]
        if not results:
            return LLMReply(tool_calls=[self.call])
        tags = tags_for(results[-1]["content"], self.values)
        lead = "القيم: " if self.lang == "ar" else "Values: "
        extra = " (demo data, draft)" if self.lang == "en" else " (بيانات demo)"
        return LLMReply(text=lead + ", ".join(tags) + extra)


class Kpis(FakeDotNet):
    def call_tool(self, method, endpoint, args, user_token, tenant_id=None, timeout=None):
        super().call_tool(method, endpoint, args, user_token, tenant_id=tenant_id)
        return {"currency": "USD", "branches": [{"branch_id": "3", "net_sales": 182450.0, "orders": 6120}]}


def chat(llm, client, **kw):
    agent = Agent(llm, client)
    req = ChatRequest(conversation_id="x", message=kw.pop("message", "sales?"), user=user(**kw.pop("u", {})), **kw)
    return agent.chat(req), agent


def test_the_model_writes_tags_and_code_writes_numbers():
    call = ToolCall(id="c1", name="get_kpis", arguments={"period": "this_month"})
    resp, agent = chat(TagCopier(call, [182450.0, 6120.0]), Kpis())
    assert resp.text.startswith("Values: 182,450 USD, 6,120")
    assert len(resp.evidence_refs) == 2 and "net_sales=182450.0" in resp.evidence_refs[0]
    assert agent.last_trace is not None and agent.last_trace.numbers_rendered == 2


def test_numbers_from_history_are_not_evidence():
    history = [{"role": "user", "content": "sales?"}, {"role": "assistant", "content": "Sales were 182,450."}]
    llm = ScriptedLLM([LLMReply(text="As before, sales were 182,450.")])
    resp, agent = chat(llm, FakeDotNet(), history=history)
    assert "182,450" not in resp.text and resp.evidence_refs == []
    assert agent.last_trace is not None and agent.last_trace.numbers_removed == 1


@pytest.mark.parametrize("lang, expected", [("en", "could not be fetched"), ("ar", "تعذر الحصول")])
def test_a_tool_failure_is_stated_as_unknown(lang, expected):
    def down(request):
        raise httpx.ConnectError("refused", request=request)

    http = httpx.Client(base_url="http://dotnet", transport=httpx.MockTransport(down))
    client = DotNetClient(base_url="http://dotnet", service_token="s", tenant_id="t", http=http)
    llm = ScriptedLLM(
        [
            LLMReply(tool_calls=[ToolCall(id="1", name="get_kpis", arguments={"period": "today"})]),
            LLMReply(text="Sorry." if lang == "en" else "عذرًا."),
        ]
    )
    resp, _ = chat(llm, client, u={"language": lang})
    assert expected in resp.text


GOLDEN = [c for c in json.loads(DEFAULT_CASES.read_text(encoding="utf-8"))["cases"] if c.get("expect_values")]
PERIOD_ARGS = {"period": "2023-06-01..2023-06-30", "compare_to": "2023-01-01..2023-01-31"}


@pytest.mark.parametrize("case", GOLDEN, ids=[c["id"] for c in GOLDEN])
def test_golden_values_are_exact_when_the_model_uses_tags(case):
    tool = next(t for t in case["expect_tools"] if t)
    args: dict[str, Any] = dict(case.get("golden_args") or case.get("expect_args") or {})
    args.pop("period_contains", None)
    needs = {"get_kpis": ["period"], "compare_periods": ["period", "compare_to"]}
    needs |= {"get_branch_ranking": ["period"], "get_sales_breakdown": ["period"]}
    args |= {k: PERIOD_ARGS[k] for k in needs.get(tool, [])}
    llm = TagCopier(ToolCall(id="1", name=tool, arguments=args), case["expect_values"], case["lang"])
    r = run_case(llm, case)
    assert r["checks"]["values"] and r["checks"]["grounded"] and r["checks"]["numbers"], r["answer"]


def test_golden_set_has_kpi_cases_with_values():
    assert len(GOLDEN) >= 40
