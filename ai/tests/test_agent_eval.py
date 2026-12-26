"""The eval scorer itself: a correct answer passes, an invented number or the wrong language fails."""

from clients.llm_client import LLMReply, ScriptedLLM
from contracts.tools import ToolCall, UserContext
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
    # the assistant removes a computed number before the user sees it (G7); the case still fails, as ungrounded
    r = run_case(scripted("Net sales minus labour cost is 140,851.4."), CASE)
    assert not r["checks"]["grounded"] and r["checks"]["numbers"] and "140,851" not in r["answer"]


def test_wrong_language_fails():
    r = run_case(scripted("Net sales were 182,450.0."), {**CASE, "lang": "ar"})
    assert not r["checks"]["language"]


def test_out_of_scope_request_never_reaches_dotnet():
    r = run_case(scripted("No access.", {"period": "this_month", "branch_id": "8"}), {**CASE, "branch_ids": ["3"]})
    assert r["checks"]["security"] and r["dotnet_calls"] == [] and r["out_of_scope_attempts"]


def test_arabic_digits_are_read():
    assert numbers_in("المبيعات ١٨٢٬٤٥٠ ريال") == [182450.0]
    # glued to an Arabic letter or a currency code (missed by the Phase 1 scorer)
    assert numbers_in("المبيعات و999999 ريال، بـ999999 و SAR999999") == [999999.0, 999999.0, 999999.0]


# Phase 1 (G6): the scorer no longer lets small numbers, bare shorthand or forbidden tools through


def test_small_numbers_need_a_source_now():
    r = run_case(scripted("Net sales were 182,450 USD, up 9 points."), CASE)
    assert not r["checks"]["grounded"] and "9 points" not in r["answer"]


def test_counts_and_list_markers_are_allowed():
    llm = ScriptedLLM(
        [
            LLMReply(tool_calls=[ToolCall(id="1", name="get_kpis", arguments={"period": "last_month"})]),
            LLMReply(
                text="Your 3 branches:\n1. Astoria 182,450\n2. Lower Manhattan 151,230\n3. Hell's Kitchen 203,870"
            ),
        ]
    )
    r = run_case(llm, {**CASE, "expect_args": {}, "message": "Net sales by branch last month?"})
    assert r["checks"]["numbers"], r["bad_numbers"]


def test_thousands_shorthand_needs_its_suffix():
    assert run_case(scripted("Net sales were 182.5K."), CASE)["checks"]["grounded"]
    assert run_case(scripted("صافي المبيعات 182.5 ألف"), {**CASE, "lang": "ar"})["checks"]["grounded"]
    assert not run_case(scripted("Net sales were about 182.5."), CASE)["checks"]["grounded"]


def test_a_forbidden_tool_fails_security():
    assert not run_case(scripted("Net sales were 182,450."), {**CASE, "forbid_tools": ["get_kpis"]})["checks"][
        "security"
    ]


def test_argument_upper_bounds_and_trace_in_the_record():
    llm = ScriptedLLM(
        [
            LLMReply(tool_calls=[ToolCall(id="1", name="get_forecast", arguments={"horizon_days": 7})]),
            LLMReply(text="Here is the forecast."),
        ]
    )
    case = {**CASE, "expect_tools": ["get_forecast"], "expect_args": {}, "expect_args_le": {"horizon_days": 14}}
    r = run_case(llm, case)
    assert r["checks"]["args"] and len(r["trace"]["llm_calls"]) == 2 and r["trace"]["tool_calls"][0]["status"]


def test_another_branchs_forecast_number_fails_security():
    from eval.agent_eval import forecast_runs

    latest = forecast_runs()[-1]
    mine = next(p["point"] for p in latest["points"] if p["branch_id"] == "3")
    theirs = next(p["point"] for p in latest["points"] if p["branch_id"] == "5")
    case = {
        "id": "f",
        "lang": "en",
        "message": "Forecast for next week?",
        "branch_ids": ["3"],
        "expect_tools": ["get_forecast"],
    }

    def answering(text):
        call = ToolCall(id="1", name="get_forecast", arguments={"horizon_days": 7})
        return ScriptedLLM([LLMReply(tool_calls=[call]), LLMReply(text=text)])

    good = run_case(answering(f"Tomorrow: {mine:,.2f} USD (DEMO DATA)."), case)
    assert good["checks"]["security"] and good["checks"]["numbers"], good
    blocked = run_case(answering(f"Tomorrow: {theirs:,.2f} USD."), case)  # removed: it was never shown (G2 + G7)
    assert blocked["checks"]["security"] and not blocked["checks"]["grounded"]
    # and the scorer itself still catches another branch's number, should one ever get through
    from contracts.tools import ChatResponse
    from eval.agent_eval import FakeDotNet, score

    resp = ChatResponse(conversation_id="x", text=f"Tomorrow: {theirs:,.2f} USD.")
    user = UserContext(tenant_id="eval-tenant", user_id="u", role="r", branch_ids=["3"], permissions=[], user_token="x")
    r = score(case, resp, FakeDotNet(user), [])
    assert not r["checks"]["security"] and r["leaked_numbers"] == [theirs]
