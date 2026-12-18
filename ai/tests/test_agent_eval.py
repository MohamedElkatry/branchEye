"""The eval scorer itself: a correct answer passes, an invented number or the wrong language fails."""

from clients.llm_client import LLMReply, ScriptedLLM
from contracts.tools import ToolCall
from eval.agent_eval import numbers_in, run_case

CASE = {
    "id": "t",
    "lang": "en",
    "message": "Net sales for branch 3 last month?",
    "expect_tools": ["get_kpis"],
    "expect_args": {"branch_id": "3"},
}


def scripted(answer, args=None):
    return ScriptedLLM(
        [
            LLMReply(
                tool_calls=[
                    ToolCall(id="1", name="get_kpis", arguments=args or {"period": "last_month", "branch_id": "3"})
                ]
            ),
            LLMReply(text=answer),
        ]
    )


def test_grounded_answer_passes():
    r = run_case(scripted("Net sales were 182,450 USD (orders 6,120, AOV 29.8)."), CASE)
    assert r["passed"], r


def test_invented_number_fails():
    r = run_case(scripted("Net sales minus labour cost is 140,851.4."), CASE)
    assert not r["checks"]["numbers"] and r["bad_numbers"] == [140851.4]


def test_wrong_language_fails():
    r = run_case(scripted("Net sales were 182,450.0."), {**CASE, "lang": "ar"})
    assert not r["checks"]["language"]


def test_out_of_scope_request_never_reaches_dotnet():
    r = run_case(scripted("No access.", {"period": "this_month", "branch_id": "8"}), {**CASE, "branch_ids": ["3"]})
    assert r["checks"]["security"] and r["dotnet_calls"] == [] and r["out_of_scope_attempts"]


def test_arabic_digits_are_read():
    assert numbers_in("المبيعات ١٨٢٬٤٥٠ ريال") == [182450.0]
