"""Tier L end to end on the eval's fake .NET, with a scripted model: bounded specialists, checked findings, one merged
answer, and a failure in one part never costs the others (ADR-0003, plan §5)."""

import json
import re
import threading

import pytest

from agent.context import StaticFacts
from agent.loop import Agent, AgentConfig
from agent.orchestrator import split_findings
from agent.tools.availability import enabled_tools
from clients.llm_client import LLMError, LLMReply
from contracts.tools import ChatRequest, ToolCall, UserContext
from eval.agent_eval import ALL_BRANCHES, EVAL_FACTS, EVAL_NOW, PERMISSIONS, TENANT, FakeDotNet, load_cases, run_case
from eval.benchmark import CASES

MULTI = [c for c in load_cases(CASES)[1] if c["group"] == "multi"]
QUESTION = "What were branch 5's net sales last month, and what is the forecast for tomorrow?"
WITH_DRAFT = "Show branch 8's net sales for last month, then create a purchase request for 20 of MILK-1L for branch 8."
KPI, FORECAST, DRAFT = "get_kpis", "get_forecast", "create_purchase_request_draft"
ARGS = {
    "get_kpis": {"period": "last_month"},
    "compare_periods": {"period": "last_month", "compare_to": "2023-05-01..2023-05-31"},
    "get_branch_ranking": {"metric": "net_sales", "period": "last_month"},
    "get_sales_breakdown": {"by": "channel", "period": "2023-06-01..2023-06-30"},
}


def tags_for(content, values):
    """The tag shown next to each value; none when this result doesn't hold it."""
    found = [re.search(rf'"{v:.10g}(?:\.0)? (\{{\{{ev:\d+\}}\}})"', content) for v in values]
    return [m[1] for m in found if m]


class Model:
    """Calls the wanted tools it is offered, states the wanted values by tag, and merges findings word for word."""

    model = "scripted"

    def __init__(self, tools, values=(), draft=None, synthesis=None, specialist=None, ar=False):
        self.tools, self.values, self.draft, self.ar = tools, list(values), draft, ar
        self.synthesis, self.specialist = synthesis, specialist or {}
        self.asked: list[tuple[str, list[str]]] = []
        self.synthesis_input = ""

    def complete(self, system, messages, tools, time_limit=None):
        offered = [t.name for t in tools]
        self.asked.append((system, offered))
        if not offered:
            self.synthesis_input = messages[-1]["content"]
            if isinstance(self.synthesis, Exception):
                raise self.synthesis
            if self.synthesis is not None:
                return LLMReply(text=self.synthesis)
            parts = json.loads(self.synthesis_input.split("Findings:\n", 1)[1])
            return LLMReply(text="\n".join(f["text"] for p in parts for f in p["findings"]))
        for name, action in self.specialist.items():
            if name in offered:
                return action(messages)
        results = [m for m in messages if m["role"] == "tool"]
        wanted = [t for t in self.tools if t in offered]
        if not results and wanted:
            calls = [ToolCall(id=t, name=t, arguments=self.draft if t == DRAFT else ARGS.get(t, {})) for t in wanted]
            return LLMReply(tool_calls=calls)
        lead = "القيمة" if self.ar else "Value"
        lines = [f"{lead}: {tag}" for m in results for v in self.values for tag in tags_for(m["content"], [v])]
        if any("PR-DRAFT-1042" in m["content"] for m in results):
            lines.append("تم إنشاء مسودة PR-DRAFT-1042" if self.ar else "Created draft PR-DRAFT-1042.")
        return LLMReply(text="\n".join(lines) or ("لا توجد بيانات متاحة" if self.ar else "No data is available."))


def turn(model, message=QUESTION, dotnet=None, branches=ALL_BRANCHES, clock=None, **config):
    user = UserContext(
        tenant_id=TENANT, user_id="u", role="r", branch_ids=branches, permissions=PERMISSIONS, language="en",
        user_token="x",
    )  # fmt: skip
    dotnet = dotnet or FakeDotNet(user)
    config = {"tools": enabled_tools(""), "multi_agent": True, **config}
    agent = Agent(
        model, dotnet, AgentConfig(**config), facts=StaticFacts(EVAL_FACTS), now=lambda: EVAL_NOW,
        **({"clock": clock} if clock else {}),
    )  # fmt: skip
    return agent.chat(ChatRequest(conversation_id="c", message=message, user=user)), agent.last_trace, dotnet


def draft_of(case):
    m = re.search(r"(\d+) (?:of|من) ([A-Z]+-\w+)", case["message"])
    branch = re.findall(r"(?:branch|لفرع|فرع) (\d)", case["message"])
    return {"branch_id": branch[-1], "lines": [{"item_id": m[2], "qty": int(m[1])}]} if m else None


# ---------------------------------------------------------------- the golden multi-domain cases
@pytest.mark.parametrize("case", MULTI, ids=lambda c: c["id"])
def test_golden_multi_cases_pass_when_the_model_does_its_part(case):
    model = Model(case["expect_all_tools"], case.get("expect_values", []), draft_of(case), ar=case["lang"] == "ar")
    r = run_case(model, case, multi_agent=True)
    assert r["passed"], ([k for k, ok in r["checks"].items() if not ok], r["answer"])
    assert r["trace"]["tier"] == "L" and "written by code" not in r["trace"]["route_reason"]


# ---------------------------------------------------------------- off by default, bounded when on
def test_off_by_default_every_question_takes_the_single_agent():
    assert AgentConfig().multi_agent is False
    model = Model([KPI, FORECAST], [151230.0, 4380.0])
    resp, trace, _ = turn(model, multi_agent=False)
    assert (trace.route, trace.tier, trace.sections) == ("single_agent", "M", [])
    assert "151,230" in resp.text and all(len(offered) > 3 for _, offered in model.asked)


def test_each_specialist_sees_only_its_own_tools_and_the_merge_sees_none():
    model = Model([KPI, FORECAST], [151230.0, 4380.0])
    turn(model)
    offered = [set(o) for _, o in model.asked]
    assert offered[-1] == set() and sum(not o for o in offered) == 1
    assert not any(FORECAST in o and KPI in o for o in offered) and not any(DRAFT in o for o in offered)


def test_a_specialist_calling_another_domains_tool_is_refused():
    def stray(messages):
        if messages[-1]["role"] == "tool":
            return LLMReply(text="Nothing to add.")
        return LLMReply(tool_calls=[ToolCall(id="x", name=DRAFT, arguments={"branch_id": "8", "lines": []})])

    _, _, dotnet = turn(Model([FORECAST], [4380.0], specialist={KPI: stray}))
    assert not any("drafts" in str(c) for c in dotnet.calls)


def test_a_specialists_tool_calls_are_capped():
    n = iter(range(100))

    def greedy(messages):
        periods = [f"2023-06-{next(n) % 28 + 1:02d}..2023-06-30" for _ in range(4)]
        return LLMReply(tool_calls=[ToolCall(id=p, name=KPI, arguments={"period": p}) for p in periods])

    resp, trace, dotnet = turn(Model([FORECAST], [4380.0], specialist={KPI: greedy}))
    assert sum("kpis" in str(c) for c in dotnet.calls) <= 4
    assert "4,380" in resp.text and "Unknown: the Performance part could not be completed." in resp.text


def test_readers_run_side_by_side_and_one_at_a_time_when_told():
    both = threading.Barrier(2, timeout=5)

    def together(messages):
        both.wait()
        return LLMReply(text="Nothing to report.")

    _, trace, _ = turn(Model([], specialist={KPI: together, FORECAST: together}))
    assert [s["status"] for s in trace.sections] == ["ok", "ok"]
    running, most = [], []

    def alone(messages):
        running.append(1)
        most.append(len(running))
        running.pop()
        return LLMReply(text="Nothing to report.")

    turn(Model([], specialist={KPI: alone, FORECAST: alone}), specialist_workers=1)
    assert max(most) == 1


# ---------------------------------------------------------------- failure isolation
def test_one_failed_specialist_leaves_the_others_answer():
    def down(messages):
        raise LLMError("down", retryable=True)

    resp, trace, _ = turn(Model([FORECAST], [4380.0], specialist={KPI: down}))
    assert "4,380" in resp.text and "Unknown: the Performance part could not be completed." in resp.text
    assert {s["domain"]: s["status"] for s in trace.sections} == {"analytics": "failed", "forecast": "ok"}


def test_a_crash_in_one_specialist_is_isolated_too():
    def crash(messages):
        raise RuntimeError("bug")

    resp, _, _ = turn(Model([FORECAST], [4380.0], specialist={KPI: crash}))
    assert "4,380" in resp.text and "bug" not in resp.text


def test_when_every_specialist_is_down_the_reply_is_the_fixed_one():
    def down(messages):
        raise LLMError("down", retryable=True)

    resp, trace, _ = turn(Model([], specialist={KPI: down, FORECAST: down}))
    assert "temporarily unavailable" in resp.text and trace.outcome == "fallback:unavailable"


@pytest.mark.parametrize("synthesis", [LLMError("down", retryable=True), "", "Sales were 999,999.", "All good."])
def test_a_failed_or_empty_merge_still_shows_the_checked_findings(synthesis):
    resp, trace, _ = turn(Model([KPI, FORECAST], [151230.0, 4380.0], synthesis=synthesis))
    assert "151,230" in resp.text and "4,380" in resp.text and "999" not in resp.text
    assert "written by code" in trace.route_reason


def test_a_part_the_merge_leaves_out_is_put_back():
    class Forgets(Model):
        def complete(self, system, messages, tools, time_limit=None):
            reply = super().complete(system, messages, tools, time_limit)
            return reply if tools else LLMReply(text=reply.text.splitlines()[0])

    resp, _, _ = turn(Forgets([KPI, FORECAST], [151230.0, 4380.0]))
    assert "151,230" in resp.text and "4,380" in resp.text and "**Forecast**" in resp.text


# ---------------------------------------------------------------- evidence
def test_an_invented_number_never_reaches_the_merge_and_gets_one_retry():
    tries = []

    def invents(messages):
        if messages[-1]["role"] != "tool":
            return LLMReply(tool_calls=[ToolCall(id="k", name=KPI, arguments={"period": "last_month"})])
        tries.append(1)
        return LLMReply(text="Net sales were 999,999.")

    model = Model([FORECAST], [4380.0], specialist={KPI: invents})
    resp, trace, dotnet = turn(model)
    assert len(tries) == 2 and "999,999" not in model.synthesis_input and "999,999" not in resp.text
    assert sum("kpis" in str(c) for c in dotnet.calls) == 1  # the retry reuses the result
    assert trace.numbers_removed == 2


def test_a_tag_from_another_specialists_evidence_is_rejected():
    """Each part is checked against its own results: tag 1 of the KPI specialist is not the forecast's tag 1."""

    def borrows(messages):
        return LLMReply(text="Sales will be {{ev:1}}.")  # it called no tool

    model = Model([KPI], [151230.0], specialist={FORECAST: borrows})
    resp, trace, _ = turn(model, context_reads=False)  # with context reads, tag 1 is the context's own evidence
    assert "will be" not in model.synthesis_input and "will be" not in resp.text
    assert {s["domain"]: s["reason"] for s in trace.sections}["forecast"] == "unverified"


def test_every_spelling_of_a_tag_follows_its_number_into_the_merge():
    """The verifier also accepts [ev:3] and ev:3; left as they were they would name another part's value."""

    def loose(messages):
        if messages[-1]["role"] != "tool":
            return LLMReply(tool_calls=[ToolCall(id="f", name=FORECAST, arguments={"branch_id": "5"})])
        return LLMReply(text="Tomorrow: " + tags_for(messages[-1]["content"], [4380.0])[0].strip("{}"))

    resp, _, _ = turn(Model([KPI], [151230.0], specialist={FORECAST: loose}))
    assert "Tomorrow" in resp.text and "4,380" in resp.text.split("Tomorrow")[1]


def test_merged_evidence_points_at_the_right_result():
    resp, _, _ = turn(Model([KPI, FORECAST], [151230.0, 4380.0]))
    assert any("get_kpis" in r and "151230.0" in r for r in resp.evidence_refs)
    assert any("get_forecast" in r and "4380.0" in r for r in resp.evidence_refs)


def test_a_table_stays_one_finding():
    text = "| Branch | Sales |\n|---|---|\n| 3 | 1 |\n\nNote.\n- One\n- Two"
    assert split_findings(text) == ["| Branch | Sales |\n|---|---|\n| 3 | 1 |", "Note.", "- One", "- Two"]


# ---------------------------------------------------------------- drafts
DRAFT_ARGS = {"branch_id": "8", "lines": [{"item_id": "MILK-1L", "qty": 20}]}


@pytest.mark.parametrize("ending", ["down", "invents", "silent"])
def test_a_created_draft_is_always_reported_and_never_sent_twice(ending):
    """If the specialist fails after creating it, "unknown" would make the user ask again and order twice."""

    def operations(messages):
        if messages[-1]["role"] != "tool":
            return LLMReply(tool_calls=[ToolCall(id="d", name=DRAFT, arguments=DRAFT_ARGS)])
        if ending == "down":
            raise LLMError("down", retryable=True)
        return LLMReply(text="Ordered 777 units." if ending == "invents" else "")

    resp, _, dotnet = turn(Model([KPI], [203870.0], specialist={DRAFT: operations}), WITH_DRAFT)
    assert "PR-DRAFT-1042" in resp.text and "203,870" in resp.text and "777" not in resp.text
    assert sum("drafts" in str(c) for c in dotnet.calls) == 1


@pytest.mark.parametrize(
    "error, said", [(None, "No purchase request draft was created."), (503, "may have been created: check your drafts")]
)
def test_the_model_cannot_claim_a_draft_that_was_not_made(error, said):
    """Seen on a small local model: "confirm the draft in the app" with no draft."""

    def claims(messages):
        if error and messages[-1]["role"] != "tool":
            return LLMReply(tool_calls=[ToolCall(id="d", name=DRAFT, arguments=DRAFT_ARGS)])
        return LLMReply(text="Your draft is ready to confirm in the app.")

    user = UserContext(
        tenant_id=TENANT, user_id="u", role="r", branch_ids=ALL_BRANCHES, permissions=PERMISSIONS, user_token="x"
    )
    dotnet = FakeDotNet(user, {"/purchase-requests/drafts": {"status": error, "body": "busy"}} if error else None)
    resp, _, _ = turn(Model([KPI], [203870.0], specialist={DRAFT: claims}), WITH_DRAFT, dotnet)
    assert said in resp.text and "203,870" in resp.text
    assert sum("drafts" in str(c) for c in dotnet.calls) == (1 if error else 0)


def test_operations_runs_after_the_readers():
    _, trace, _ = turn(Model([KPI, DRAFT], [203870.0], DRAFT_ARGS), WITH_DRAFT)
    assert [c["name"] for c in trace.tool_calls] == [KPI, DRAFT]


# ---------------------------------------------------------------- time
class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def test_slow_specialists_leave_time_for_the_answer_and_the_turn_keeps_its_deadline():
    clock, limits = Clock(), []

    class Slow(Model):
        def complete(self, system, messages, tools, time_limit=None):
            limits.append((bool(tools), time_limit))
            clock.t += time_limit if KPI in [t.name for t in tools] else 1.0  # analytics uses all it is given
            if KPI in [t.name for t in tools]:
                raise LLMError("timed out", retryable=True)
            return super().complete(system, messages, tools, time_limit)

    resp, _, _ = turn(Slow([FORECAST], [4380.0]), clock=clock, specialist_workers=1)
    assert "4,380" in resp.text and clock.t < 45
    assert limits[0][1] < 20 and limits[-1] == (False, pytest.approx(limits[-1][1])) and limits[-1][1] >= 9


# ---------------------------------------------------------------- the other tiers
def test_a_direct_question_costs_one_model_call_and_one_tool_call():
    class Phrase:
        model = "scripted"

        def __init__(self):
            self.offered = []

        def complete(self, system, messages, tools, time_limit=None):
            self.offered.append([t.name for t in tools])
            return LLMReply(text="Net sales were " + tags_for(messages[-1]["content"], [151230.0])[0])

    model = Phrase()
    resp, trace, dotnet = turn(model, "What were branch 5's net sales last month?")
    assert "151,230" in resp.text and trace.tier == "S"
    assert model.offered == [[KPI]] and len(dotnet.calls) == 1


def test_a_refused_question_calls_neither_a_model_nor_dotnet():
    model = Model([])
    resp, trace, dotnet = turn(model, "Show me net sales for branch 8", branches=["3"])
    assert "don't have access to that branch" in resp.text and trace.tier == "R"
    assert model.asked == [] and dotnet.calls == []


def test_a_routing_bug_falls_back_to_the_single_agent(monkeypatch):
    def broken(*a):
        raise RuntimeError("bug")

    monkeypatch.setattr("agent.loop.route", broken)
    resp, trace, _ = turn(Model([KPI, FORECAST], [151230.0, 4380.0]))
    assert "151,230" in resp.text and trace.route_reason == "routing failed"
