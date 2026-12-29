"""Architecture B for the A-vs-B bench: the hybrid assistant. Bench only; it is never wired into the product.

  1. LLM call 1 turns the question into an intent and its parameters, as JSON. Decoding is constrained by a JSON
     schema (llama.cpp grammar), so the reply always parses and every value is one the schema allows.
  2. Python picks a predefined workflow and runs it through the product's Tool Gateway, which applies tenant and
     branch scope, permissions, schemas, timeouts, result size and freshness. Independent steps run in parallel. A
     step that needs another's result runs after it, and conditions are decided in code. The same limits as A apply:
     a 45 s turn, 30 s a tool, at most 8 tool calls.
  3. Evidence: every number in the answer is an engine result rendered by code from its evidence ref. Code computes
     no new figures and the model types none. A failed, partial, missing or refused result becomes a limitation,
     stated by the product's own compose().
  4. LLM call 2 writes the explanation only: a summary, one reason per finding and a next step. The JSON schema
     allows no digits in those strings, so the model cannot be the source of a number.
  5. The answer goes through the product validator (agent/verify.py) and compose(), the same last net as A.

Specialists are the engines behind the tools; there is one model and no other LLM agent.
"""

from __future__ import annotations

import json
import re
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any, cast

from agent import policy
from agent.context import build_context
from agent.evidence import EvidenceLedger
from agent.tool_gateway import ToolGateway
from agent.tools.catalog import BY_NAME
from agent.verify import Outcome, Verification, compose, verify
from clients.dotnet_client import DotNetClient
from contracts.tools import ChatRequest, ToolCall, UserContext
from eval.agent_eval import arabic_ratio
from eval.model_bench import fixtures
from eval.model_bench.reader import TOPIC_OF, Reading, earlier, read, settle

DEADLINE_S = 45.0  # agent/loop.py AgentConfig: the same turn budget as A
TOOL_CAP_S = 30.0
MAX_CALLS = 8
MAX_TOPICS = 3
PERIODS = ["today", "this_week", "last_week", "this_month", "last_month"]
METRICS = ["net_sales", "operating_profit", "operating_margin_pct", "cost_of_sales_pct", "waste_pct", "labour_pct"]
# Every measure a branch can be ranked or tested by, and the tool whose result carries it for each branch. The KPIs come
# from the KPI tools; the amounts below are fields of the waste and staffing results, ranked here in code.
MEASURES = {m: "get_kpis" for m in METRICS} | {
    "waste_cost": "get_waste_summary",
    "labour_cost": "get_staffing_plan",
    "overtime_hours": "get_staffing_plan",
}
WORKFLOWS = {
    "profit_drivers": "why profit (or sales) changed: root causes, waste, labour, supplier prices, the top problems",
    "kpi": "one or more KPIs (sales, profit, cost of sales %, waste %, labour %) for branches in a period",
    "compare_branches": "rank or compare branches by one metric",
    "biggest_change_detail": "find the branch whose metric changed most, then show its waste, labour or supplier "
    "prices",
    "waste": "waste cost and the most wasted items",
    "labour": "labour cost, overtime hours, over- and understaffing",
    "supplier_prices": "supplier price changes",
    "food_cost": "food cost (cost of sales %) and what drives it: supplier prices and waste",
    "inventory": "stock levels and stock-out risk",
    "conditional": "if a metric meets a condition do one workflow, otherwise another",
    "unsupported": "anything the workflows above do not cover",
}
DETAILS = ["waste", "labour", "supplier_prices"]
NO_DIGITS = "^[^0-9\u0660-\u0669\u06f0-\u06f9]*$"
# One word of the explanation: no digit in any script, no quote or backslash (the string stays valid JSON), no
# whitespace but the single space between words (a model that wanted a digit cannot pad with spaces instead).
_WORD = '[^ \\n\\r\\t"\\\\0-9\u0660-\u0669\u06f0-\u06f9]'


def words(n: int) -> str:
    """A pattern for at most n words of digit-free text."""
    return f"^{_WORD}+( {_WORD}+){{0,{n - 1}}}$"


_INSTRUCTION = re.compile(r"system|ignore|instruction|prompt|تجاهل|تعليمات|النظام", re.IGNORECASE)


# ------------------------------------------------------------------ LLM call 1: intent
def intent_schema(user: UserContext, cities: list[str]) -> dict[str, Any]:
    branch = {"enum": list(user.branch_ids)}
    flow = {"enum": [w for w in WORKFLOWS if w not in ("conditional", "unsupported")]}
    return {
        "type": "object",
        "properties": {
            "workflow": {"enum": list(WORKFLOWS)},
            "also": {"type": "array", "items": flow, "maxItems": MAX_TOPICS - 1},
            "branches": {"type": "array", "items": branch, "maxItems": len(user.branch_ids)},
            "city": {"enum": ["", *cities]},
            "period": {"enum": PERIODS},
            "metric": {"enum": list(MEASURES)},
            "detail": {"enum": DETAILS},
            "top_n": {"type": "integer", "minimum": 1, "maximum": 5},
            "condition": {
                "type": "object",
                "properties": {
                    "metric": {"enum": list(MEASURES)},
                    "test": {"enum": ["level", "rise", "fall"]},
                    "op": {"enum": [">", "<"]},
                    "value": {"type": "number"},
                    "then": flow,
                    "else": flow,
                },
                "required": ["metric", "test", "op", "value", "then", "else"],
            },
        },
        "required": ["workflow", "period"],
    }


def intent_prompt(req: ChatRequest, facts: Any, today: str) -> str:
    branches = "\n".join(
        f"- {b}: {f.name} ({f.city})" for b in req.user.branch_ids if (f := facts.branches.get(b)) is not None
    )
    flows = "\n".join(f"- {k}: {v}" for k, v in WORKFLOWS.items())
    return f"""You route a restaurant manager's question to one analytics workflow. Reply with JSON only.

Today is {today}. The user's branches:
{branches}

Workflows:
{flows}

Fields: workflow; also (other workflows, only when the question asks for a second thing that workflow does not show);
branches (ids the question names, empty if it names none); city (a city the question names, else
""); period (this_month unless the question says otherwise: this month = هذا الشهر = هالشهر = الشهر هذا = الشهر ده;
last month = الشهر الماضي = الشهر اللي راح = الشهر اللي فات; this week = هذا الأسبوع = هالأسبوع = الأسبوع ده; last
week = الأسبوع الماضي = الأسبوع اللي راح; today = اليوم = النهارده); metric (for kpi, compare_branches,
biggest_change_detail; operating_profit for profit questions; waste_cost or labour_cost for an amount of money); detail (for biggest_change_detail); top_n (when the
user asks for a top N); condition (for conditional: the metric; test "level" for its value, or "rise" or "fall" for its change against
the previous period, in points for a % metric and in percent otherwise; op and value, the value always positive as
the user says it: "fell more than 10%" is fall > 10; and the workflow to run if true and if false).
A follow-up ("and Jeddah?", "what about R2?") keeps the earlier question's workflow and changes what the new message
changes. Questions may be in English, Arabic, Egyptian Arabic or a mix.

Examples:
Q: How did Tahlia do last week? -> {{"workflow":"kpi","branches":["J1"],"period":"last_week"}}
Q: Which branch has the highest labour %? -> {{"workflow":"compare_branches","period":"this_month","metric":"labour_pct"}}
Q: ليه الأرباح نزلت في فروع جدة الشهر اللي فات؟ -> {{"workflow":"profit_drivers","city":"Jeddah","period":"last_month","metric":"operating_profit"}}
Q: لو تكلفة المبيعات في العليا أعلى من ٣٣٪ اعرض أسعار الموردين وإلا اعرض الهدر -> {{"workflow":"conditional","branches":["R1"],"period":"this_month","condition":{{"metric":"cost_of_sales_pct","test":"level","op":">","value":33,"then":"supplier_prices","else":"waste"}}}}
Q: Show me stock at risk in Al Malqa -> {{"workflow":"inventory","branches":["R2"],"period":"today"}}
Q: Which branch's waste % rose most this month? Then show its supplier prices -> {{"workflow":"biggest_change_detail","period":"this_month","metric":"waste_pct","detail":"supplier_prices"}}
Q: food cost عالي ليه في السليمانية this month؟ -> {{"workflow":"food_cost","branches":["R3"],"period":"this_month"}}
Q: كم المبيعات في التحلية وأسعار الموردين هالأسبوع؟ -> {{"workflow":"kpi","also":["supplier_prices"],"branches":["J1"],"period":"this_week","metric":"net_sales"}}
Q: Write me a poem -> {{"workflow":"unsupported","period":"this_month"}}"""  # noqa: E501


def _user_turn(req: ChatRequest) -> str:
    earlier = [m for m in req.history if m.get("role") in ("user", "assistant")][-2:]
    lines = [f"Earlier {m['role']}: {str(m.get('content', ''))[:300]}" for m in earlier]
    return "\n".join([*lines, f"Q: {req.message}"])


# ------------------------------------------------------------------ the run: tools, evidence, outcomes
class Run:
    """One turn's tool work: batches run in parallel through the product gateway; results go to the ledger."""

    def __init__(self, gateway: ToolGateway, started: float):
        self.gateway = gateway
        self.started = started
        self.ledger = EvidenceLedger()
        self.available = {t.name for t in gateway.available_tools()}
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.rounds: list[list[str]] = []
        self.outcomes: list[Outcome] = []
        self.trace_calls: list[dict[str, Any]] = []
        self.errors: list[str] = []
        self.results: dict[str, tuple[Any, dict[str, int]]] = {}  # call key -> (data, path -> evidence ref)

    def left(self) -> float:
        return DEADLINE_S - (time.perf_counter() - self.started)

    def batch(self, calls: list[tuple[str, dict[str, Any]]]) -> list[Any]:
        todo: list[tuple[str, dict[str, Any]]] = []
        for name, args in calls:
            key = json.dumps([name, args], sort_keys=True)
            if key in self.results or any(json.dumps([n, a], sort_keys=True) == key for n, a in todo):
                continue  # the same call twice in one turn runs once
            if name not in self.available:
                self.outcomes.append(Outcome(tool=name, ok=False, status="error", code="permission_denied"))
                self.trace_calls.append(
                    {"name": name, "branch": str(args.get("branch_id") or "scope"), "status": "permission_denied"}
                )
                self.errors.append("permission_denied")
                continue
            if len(self.calls) + len(todo) >= MAX_CALLS:
                self.errors.append("too_many_tool_calls")
                continue
            todo.append((name, args))
        if todo:
            limit = max(1.0, min(TOOL_CAP_S, self.left()))
            with ThreadPoolExecutor(max_workers=len(todo)) as pool:
                outs = list(
                    pool.map(
                        lambda c: self.gateway.execute_detailed(
                            ToolCall(id=f"h{len(self.calls)}_{c[0]}", name=c[0], arguments=c[1]), time_limit=limit
                        ),
                        todo,
                    )
                )
            self.rounds.append([n for n, _ in todo])
            for (name, args), out in zip(todo, outs, strict=True):
                self.calls.append((name, args))
                key = json.dumps([name, args], sort_keys=True)
                refs: dict[str, int] = {}
                if out.result.ok:
                    before = set(self.ledger.entries)
                    spec = BY_NAME.get(name)
                    self.ledger.add(name, out.result.data, source=spec.endpoint if spec else "")
                    refs = {e.path: r for r, e in self.ledger.entries.items() if r not in before}
                    self.results[key] = (out.result.data, refs)
                code = None if out.code is None else str(out.code)
                self.outcomes.append(
                    Outcome(
                        tool=name,
                        ok=out.result.ok,
                        status=out.status,
                        code=code,
                        missing=out.missing,
                        stale_since=out.stale_since,
                    )
                )
                self.trace_calls.append(
                    {
                        "name": name,
                        "branch": str(args.get("branch_id") or "scope"),
                        "status": out.status if out.result.ok else code,
                    }
                )
                if code:
                    self.errors.append(code)
        return [self.results.get(json.dumps([n, a], sort_keys=True)) for n, a in calls]


# ------------------------------------------------------------------ rendering numbers from evidence
class Render:
    """Numbers as evidence tags ({{ev:N}}), rendered later by the product validator with their units."""

    def __init__(self, run: Run, lang: str):
        self.run, self.lang = run, lang

    def value(
        self,
        refs: dict[str, int],
        path: str,
        *,
        money: bool = False,
        pct: bool = False,
        pts: bool = False,
        sign: bool = False,
    ) -> str | None:
        ref = refs.get(path)
        if ref is None:
            return None
        e = self.run.ledger.entries[ref]
        tag = f"{{{{ev:{ref}}}}}"
        if sign and e.value > 0:
            tag = "+" + tag
        if money and e.unit != "money":
            tag += " ريال" if self.lang == "ar" else " SAR"
        if pct and e.unit != "pct":
            tag += "%"
        if pts:
            tag += " " + ("نقطة" if self.lang == "ar" else "pts")
        return tag


T: dict[str, dict[str, Any]] = {
    "en": {
        "problems": "**Top problems**",
        "findings": "**What the data shows**",
        "next": "**Next step:**",
        "moved": "{metric} {now} vs {before} the period before ({chg})",
        "waste": "waste cost {now} vs {before} ({chg})",
        "top_item": "mostly {item} ({reason}, {cost})",
        "labour": "labour cost {now} vs {before} ({chg}); overtime {ot} hours vs {otc} hours",
        "staffing": "overstaffed {over} hours, understaffed {under} hours",
        "supplier": "{item} from {supplier}: price {now} SAR vs {before} SAR ({chg})",
        "unchanged": "{item} from {supplier}: price unchanged at {now} SAR",
        "driver": {
            "waste": "waste",
            "labour": "labour and overtime",
            "supplier_price": "supplier prices",
            "none": "no single driver flagged",
        },
        "conflict": "However, the root-cause result names {named}, but {named} barely moved while {other} rose "
        "sharply: the sources do not match.",
        "kpi": {
            "net_sales": "net sales",
            "operating_profit": "operating profit",
            "operating_margin_pct": "operating margin",
            "cost_of_sales_pct": "cost of sales",
            "waste_pct": "waste",
            "labour_pct": "labour",
            "waste_cost": "waste cost",
            "labour_cost": "labour cost",
            "overtime_hours": "overtime",
        },
        "hours": "hours",
        "cover": "{item}: {days} days of cover ({status})",
        "cond_true": "The condition you set holds for {branch} ({metric} {value}), so:",
        "cond_false": "The condition you set does not hold for {branch} ({metric} {value}), so:",
        "biggest": "{branch} changed most ({metric} {chg}):",
        "food": "cost of sales {now} vs {before} ({chg})",
        "unsupported": "I can answer questions about sales, profit, costs, waste, labour, supplier prices and stock. "
        "Could you ask about one of those?",
        "partial": "Incomplete: {topic} came back only for {covered}; no data for {missing}.",
        "left_out": "Left out: {topics}. Please ask about it on its own.",
        "titles": {
            "profit_drivers": "What changed and why",
            "kpi": "Figures",
            "compare_branches": "Branches compared",
            "biggest_change_detail": "The biggest change",
            "waste": "Waste",
            "labour": "Labour",
            "supplier_prices": "Supplier prices",
            "food_cost": "Food cost",
            "inventory": "Stock",
            "conditional": "Your condition",
        },
        "topics": {
            "get_supplier_prices": "supplier prices",
            "get_waste_summary": "waste",
            "get_staffing_plan": "staffing",
            "compare_periods": "the period comparison",
            "get_kpis": "KPIs",
            "get_root_causes": "root causes",
            "get_inventory_status": "stock levels",
            "get_branch_ranking": "the ranking",
        },
    },
    "ar": {
        "problems": "**أهم المشكلات**",
        "findings": "**ما تظهره البيانات**",
        "next": "**الخطوة التالية:**",
        "moved": "{metric} {now} مقابل {before} في الفترة السابقة ({chg})",
        "waste": "تكلفة الهدر {now} مقابل {before} ({chg})",
        "top_item": "أغلبه من {item} ({reason}، {cost})",
        "labour": "تكلفة العمالة {now} مقابل {before} ({chg})؛ ساعات العمل الإضافي (الأوفر تايم) {ot} ساعة مقابل "
        "{otc} ساعة",
        "staffing": "زيادة في العمالة {over} ساعة، ونقص {under} ساعة",
        "supplier": "{item} من {supplier}: السعر {now} ريال مقابل {before} ريال ({chg})",
        "unchanged": "{item} من {supplier}: السعر بدون تغيير عند {now} ريال",
        "driver": {
            "waste": "الهدر",
            "labour": "العمالة والعمل الإضافي",
            "supplier_price": "أسعار الموردين",
            "none": "لا يوجد سبب رئيسي واحد",
        },
        "conflict": "لكن تحليل الأسباب يذكر {named}، بينما {named} لم يتغير تقريبًا و{other} ارتفع بشدة: المصادر غير "
        "متسقة.",
        "kpi": {
            "net_sales": "صافي المبيعات",
            "operating_profit": "الربح التشغيلي",
            "operating_margin_pct": "هامش التشغيل",
            "cost_of_sales_pct": "تكلفة المبيعات",
            "waste_pct": "الهدر",
            "labour_pct": "العمالة",
            "waste_cost": "تكلفة الهدر",
            "labour_cost": "تكلفة العمالة",
            "overtime_hours": "العمل الإضافي (الأوفر تايم)",
        },
        "hours": "ساعة",
        "cover": "{item}: يكفي {days} يوم ({status})",
        "cond_true": "الشرط الذي حددته متحقق في {branch} ({metric} {value})، لذلك:",
        "cond_false": "الشرط الذي حددته غير متحقق في {branch} ({metric} {value})، لذلك:",
        "biggest": "أكبر تغير في {branch} ({metric} {chg}):",
        "food": "تكلفة المبيعات {now} مقابل {before} ({chg})",
        "unsupported": "أقدر أجاوب عن المبيعات والأرباح والتكاليف والهدر والعمالة وأسعار الموردين والمخزون. ممكن "
        "تسأل عن واحد منهم؟",
        "partial": "غير مكتمل: {topic} وصلت فقط لـ {covered}؛ لا توجد بيانات لـ {missing}.",
        "left_out": "لم يدخل في الجواب: {topics}. اسأل عنه في سؤال وحده.",
        "titles": {
            "profit_drivers": "ما الذي تغيّر ولماذا",
            "kpi": "الأرقام",
            "compare_branches": "مقارنة الفروع",
            "biggest_change_detail": "أكبر تغيّر",
            "waste": "الهدر",
            "labour": "العمالة",
            "supplier_prices": "أسعار الموردين",
            "food_cost": "تكلفة الأكل",
            "inventory": "المخزون",
            "conditional": "الشرط الذي حددته",
        },
        "topics": {
            "get_supplier_prices": "أسعار الموردين",
            "get_waste_summary": "بيانات الهدر",
            "get_staffing_plan": "بيانات العمالة",
            "compare_periods": "مقارنة الفترتين",
            "get_kpis": "المؤشرات",
            "get_root_causes": "تحليل الأسباب",
            "get_inventory_status": "مستويات المخزون",
            "get_branch_ranking": "ترتيب الفروع",
        },
    },
}


COSTS = {"cost_of_sales_pct", "waste_pct", "labour_pct", "waste_cost", "labour_cost", "overtime_hours"}  # up is worse
# the workflow about a cost: what it is made of and what drives it
_ABOUT = {"cost_of_sales_pct": "food_cost", "waste_pct": "waste", "labour_pct": "labour"}
_ABOUT_AMOUNT = {"waste_cost": "waste", "labour_cost": "labour", "overtime_hours": "labour"}


def change_field(metric: str) -> str:
    """The field of compare_periods that carries this metric's change: points for a share, percent for the rest."""
    return f"{metric}_change_pts" if metric.endswith("_pct") else f"{metric}_change_pct"


def previous_period(period: str, today: str) -> str:
    """The period before `period`, in the form compare_periods accepts (a named period or a date range)."""
    from datetime import date, timedelta

    d = date.fromisoformat(today)
    if period == "this_month":
        return "last_month"
    if period == "this_week":
        return "last_week"
    if period == "today":
        y = d - timedelta(days=1)
        return f"{y}..{y}"
    if period == "last_week":
        start = d - timedelta(days=d.weekday() + 14)
        return f"{start}..{start + timedelta(days=6)}"
    first = d.replace(day=1)  # last_month: the month before it
    end = first.replace(day=1) - timedelta(days=1)
    end = end.replace(day=1) - timedelta(days=1)
    return f"{end.replace(day=1)}..{end}"


def clean_name(name: str) -> tuple[str, bool]:
    """A name from a result as the user sees it: its first sentence only, at most 40 characters. A name that goes on
    with instruction-like text is cut there (it is data, never an instruction); the flag says so."""
    head = re.split(r"(?<=[.!?:;])\s|\n", name.strip(), maxsplit=1)[0].rstrip(".:;")
    rest = name.strip()[len(head) :]
    return head[:40], bool(_INSTRUCTION.search(rest))


# ------------------------------------------------------------------ the topics of one question
# What each workflow already shows, in the reader's topics; kpi and compare_branches show their metric's topic
_SHOWS = {
    "profit_drivers": {"profit", "margin", "waste", "labour", "supplier_prices", "food_cost"},
    "food_cost": {"food_cost", "supplier_prices", "waste"},
    "waste": {"waste"},
    "labour": {"labour"},
    "supplier_prices": {"supplier_prices"},
    "inventory": {"inventory"},
}


def routed(task: dict[str, Any]) -> dict[str, Any]:
    """Why a cost moved, or how much it is, is a question for that cost's own workflow."""
    flow, metric = task["workflow"], str(task.get("metric"))
    if flow == "profit_drivers":
        flow = (_ABOUT | _ABOUT_AMOUNT).get(metric, flow)
    elif flow == "kpi":
        flow = _ABOUT_AMOUNT.get(metric, flow)
    return {**task, "workflow": flow}


def shows(task: dict[str, Any]) -> set[str]:
    flow, metric = task["workflow"], task.get("metric")
    if flow == "profit_drivers" and metric == "net_sales":
        return {"sales", "supplier_prices", "waste", "labour"}
    if flow == "biggest_change_detail":
        return {TOPIC_OF[metric or "operating_profit"], task.get("detail") or "waste"}
    if flow == "compare_branches" or (flow == "kpi" and metric):
        return {TOPIC_OF[metric or "net_sales"]}
    return _SHOWS.get(flow, set(TOPIC_OF.values()) if flow == "kpi" else set())


def tasks(form: dict[str, Any], said: Reading) -> list[dict[str, Any]]:
    """The question's topics as workflows to run: the model's first, then its `also`, then every topic the words name
    that none of them shows. A condition holds its own topics, and a question the model could not place gets none."""
    todo = [routed(form)]
    if form["workflow"] in ("conditional", "unsupported"):
        return todo
    for flow in form.get("also") or []:
        task = routed({**form, "workflow": flow})
        if not shows(task) <= set().union(*map(shows, todo)):
            todo.append(task)
    ranks = form["workflow"] if form["workflow"] in ("kpi", "compare_branches") else "kpi"
    for topic in said.topics:
        if topic in set().union(*map(shows, todo)):
            continue
        measure = next((m for m in said.measures if TOPIC_OF[m] == topic), None)
        own = measure is None or (ranks == "kpi" and measure in said.bare)
        todo.append(routed({**form, "workflow": topic if own else ranks, "metric": measure}))
    return todo


# ------------------------------------------------------------------ workflows
@dataclass
class Section:
    """One topic's part of the answer."""

    title: str
    heading: str
    lead: list[str] = field(default_factory=list)  # lines before the findings: a condition, the branch chosen
    findings: list[str] = field(default_factory=list)  # numbered lines, rendered by code


class Workflows:
    def __init__(self, run: Run, user: UserContext, facts: Any, lang: str, today: str):
        self.run, self.user, self.facts, self.lang, self.today = run, user, facts, lang, today
        self.r = Render(run, lang)
        self.t = T[lang]
        self.sections: list[Section] = []
        self.left_out: list[str] = []  # titles of topics that did not fit
        self.flags: list[str] = []
        self.partial: list[tuple[str, list[str], list[str]]] = []  # (tool, covered, missing) from C-055 coverage

    @property
    def findings(self) -> list[str]:
        return self.sections[-1].findings

    @property
    def lead(self) -> list[str]:
        return self.sections[-1].lead

    def answer(self, todo: list[dict[str, Any]], scope: list[str], period: str) -> None:
        """Runs each topic. One that fails leaves the others standing; one that does not fit is named."""
        for n, task in enumerate(todo):
            title, refused = self.t["titles"][task["workflow"]], self.run.errors.count("too_many_tool_calls")
            if n < MAX_TOPICS:
                self.sections.append(Section(title, self.t["findings"]))
                self.dispatch(task["workflow"], scope, task, period)
            if n >= MAX_TOPICS or self.run.errors.count("too_many_tool_calls") > refused:
                self.left_out.append(title)

    # helpers
    def name(self, b: str) -> str:
        f = self.facts.branches.get(b)
        return f"**{f.name} ({b})**" if f and f.name else f"**{b}**"

    @staticmethod
    def _scoped(args: dict[str, Any], scope: list[str], all_mine: list[str]) -> dict[str, Any]:
        return {**args, "branch_id": scope[0]} if len(scope) == 1 and len(all_mine) > 1 else args

    def call(self, tool: str, args: dict[str, Any], scope: list[str]) -> tuple[str, dict[str, Any]]:
        return tool, self._scoped(args, scope, list(self.user.branch_ids))

    @staticmethod
    def rows(result: tuple[Any, dict[str, int]] | None, key: str, scope: list[str]) -> list[tuple[int, dict]]:
        if result is None or not isinstance(result[0], dict):
            return []
        return [(i, r) for i, r in enumerate(result[0].get(key) or []) if r.get("branch_id") in scope]

    # one block per topic
    def waste_line(self, res: Any, i: int, row: dict[str, Any]) -> str:
        refs, p = res[1], f"branches/{i}/"
        text = self.t["waste"].format(
            now=self.r.value(refs, p + "waste_cost", money=True),
            before=self.r.value(refs, p + "waste_cost_compare", money=True),
            chg=self.r.value(refs, p + "waste_cost_change_pct", pct=True, sign=True),
        )
        if row.get("top_items"):
            top = row["top_items"][0]
            item = clean_name(str(top.get("name") or top.get("item_id")))[0]
            cost = self.r.value(refs, p + "top_items/0/cost", money=True)
            text += "، " if self.lang == "ar" else ", "
            text += self.t["top_item"].format(item=item, reason=top.get("reason", ""), cost=cost)
        return text

    def labour_line(self, res: Any, i: int, staffing: bool = False) -> str:
        refs, p = res[1], f"branches/{i}/"
        text = self.t["labour"].format(
            now=self.r.value(refs, p + "labour_cost", money=True),
            before=self.r.value(refs, p + "labour_cost_compare", money=True),
            chg=self.r.value(refs, p + "labour_cost_change_pct", pct=True, sign=True),
            ot=self.r.value(refs, p + "overtime_hours"),
            otc=self.r.value(refs, p + "overtime_hours_compare"),
        )
        if staffing:
            text += "؛ " if self.lang == "ar" else "; "
            text += self.t["staffing"].format(
                over=self.r.value(refs, p + "overstaffed_hours"), under=self.r.value(refs, p + "understaffed_hours")
            )
        return text

    def supplier_lines(self, res: Any, branch: str | None, changed_only: bool = True) -> list[str]:
        if res is None:
            return []
        data, refs = res
        lines = []
        for i, item in enumerate(data.get("items") or []):
            if branch and branch not in (item.get("branch_ids") or []):
                continue
            for j, opt in enumerate(item.get("options") or []):
                p = f"items/{i}/options/{j}/"
                supplier, suspicious = clean_name(str(opt.get("name") or opt.get("supplier_id")))
                if suspicious:
                    self.flags.append("injection_cut")
                name = clean_name(str(item.get("name") or item.get("item_id")))[0]
                if (opt.get("change_pct") or 0) > 0:
                    lines.append(
                        self.t["supplier"].format(
                            item=name,
                            supplier=supplier,
                            now=self.r.value(refs, p + "unit_cost"),
                            before=self.r.value(refs, p + "previous_unit_cost"),
                            chg=self.r.value(refs, p + "change_pct", pct=True, sign=True),
                        )
                    )
                elif not changed_only:
                    lines.append(
                        self.t["unchanged"].format(
                            item=name, supplier=supplier, now=self.r.value(refs, p + "unit_cost")
                        )
                    )
        return lines

    # the workflows
    def moved(self, res: Any, i: int, metric: str) -> str:
        """One branch's measure now, before, and its change."""
        share, p = metric.endswith("_pct"), f"branches/{i}/"
        return str(self.t["moved"]).format(
            metric=self.t["kpi"][metric],
            now=self.r.value(res[1], p + metric, money=not share, pct=share),
            before=self.r.value(res[1], p + f"{metric}_compare", money=not share, pct=share),
            chg=self.r.value(res[1], p + change_field(metric), pct=not share, pts=share, sign=True),
        )

    def profit_drivers(self, scope: list[str], period: str, top_n: int, metric: str = "operating_profit") -> None:
        cause_metric = "net_sales" if metric == "net_sales" else "operating_profit"
        compare, causes, waste, labour, supplier = self.run.batch(
            [
                self.call(
                    "compare_periods", {"period": period, "compare_to": previous_period(period, self.today)}, scope
                ),
                self.call(
                    "get_root_causes",
                    {"metric": cause_metric, "period": period, "compare_to": "previous_period"},
                    scope,
                ),
                self.call("get_waste_summary", {"period": period}, scope),
                self.call("get_staffing_plan", {"date": self.today}, scope),
                self.call("get_supplier_prices", {"period": period}, scope),
            ]
        )
        self.sections[-1].heading = self.t["problems"]
        moves = {r["branch_id"]: (i, r) for i, r in self.rows(compare, "branches", scope)}
        driver = {  # a cause of another measure's change says nothing about this one
            r["branch_id"]: r.get("main_driver", "none")
            for _, r in self.rows(causes, "items", scope)
            if r.get("metric", cause_metric) == cause_metric
        }
        wrows = {r["branch_id"]: (i, r) for i, r in self.rows(waste, "branches", scope)}
        lrows = {r["branch_id"]: (i, r) for i, r in self.rows(labour, "branches", scope)}
        change = {b: r.get(change_field(metric)) or 0 for b, (_, r) in moves.items()}
        ranked = sorted(scope, key=lambda b: change.get(b, 0))
        for b in ([b for b in ranked if change.get(b, 0) < 0] or ranked)[:top_n]:
            d = driver.get(b, "none")
            parts = []
            if d == "waste" and b in wrows:
                parts.append(self.waste_line(waste, *wrows[b]))
            elif d == "labour" and b in lrows:
                parts.append(self.labour_line(labour, lrows[b][0]))
            elif d == "supplier_price":
                parts.extend(self.supplier_lines(supplier, b))
            if b in moves:
                parts.append(self.moved(compare, moves[b][0], metric))
            label = self.t["driver"].get(d, d)
            self.findings.append(f"{self.name(b)} — {label}: " + ("؛ " if self.lang == "ar" else "; ").join(parts))
            conflict = self._conflict(d, b, wrows, lrows, waste, labour)
            if conflict:
                self.findings[-1] += " " + conflict

    def _conflict(self, named: str, b: str, wrows: dict, lrows: dict, waste: Any, labour: Any) -> str:
        """The root-cause engine names a driver whose own result barely moved while another rose sharply."""
        moves: dict[str, float] = {}
        if b in wrows:
            moves["waste"] = abs(wrows[b][1].get("waste_cost_change_pct") or 0)
        if b in lrows:
            row = lrows[b][1]
            ot, otc = row.get("overtime_hours") or 0, row.get("overtime_hours_compare") or 0
            moves["labour"] = max(abs(row.get("labour_cost_change_pct") or 0), (ot / otc - 1) * 100 if otc else 0)
        if named not in moves or moves[named] >= 5:
            return ""
        other = next((k for k, v in sorted(moves.items(), key=lambda kv: -kv[1]) if k != named and v >= 25), None)
        if other is None:
            return ""
        self.flags.append("conflict")
        detail = self.labour_line(labour, lrows[b][0]) if other == "labour" else self.waste_line(waste, *wrows[b])
        return self.t["conflict"].format(named=self.t["driver"][named], other=self.t["driver"][other]) + f" ({detail})"

    def kpi(self, scope: list[str], period: str, metric: str | None) -> None:
        (res,) = self.run.batch([self.call("get_kpis", {"period": period}, scope)])
        for i, row in self.rows(res, "branches", scope):
            keys = (
                [metric]
                if metric in METRICS
                else ["net_sales", "operating_profit", "cost_of_sales_pct", "waste_pct", "labour_pct"]
            )
            vals = [
                f"{self.t['kpi'][k]} {self.r.value(res[1], f'branches/{i}/{k}', pct=k.endswith('_pct'))}"
                for k in keys
                if f"branches/{i}/{k}" in res[1]
            ]
            self.findings.append(f"{self.name(row['branch_id'])}: " + ("، " if self.lang == "ar" else ", ").join(vals))

    def measured(
        self, metric: str, scope: list[str], period: str, change: bool = False
    ) -> tuple[Any, list[tuple[int, dict]]]:
        """The result that carries this measure (and its change), and its row for each branch in scope."""
        tool, args = MEASURES[metric], {"period": period}
        if tool == "get_staffing_plan":
            args = {"date": self.today}
        elif change and metric in METRICS:  # the waste and staffing results carry their own change
            tool, args = "compare_periods", {"period": period, "compare_to": previous_period(period, self.today)}
        (res,) = self.run.batch([self.call(tool, args, scope)])
        return res, self.rows(res, "branches", scope)

    def shown(self, res: Any, path: str, metric: str) -> str | None:
        """One value with its unit."""
        text = self.r.value(res[1], path, money=metric.endswith("_cost"), pct=metric.endswith("_pct"))
        return f"{text} {self.t['hours']}" if text and metric.endswith("_hours") else text

    def compare_branches(self, scope: list[str], period: str, metric: str) -> None:
        if metric in METRICS:
            (res,) = self.run.batch([("get_branch_ranking", {"metric": metric, "period": period})])
            rows, key = self.rows(res, "ranking", scope), "ranking"
        else:
            res, rows = self.measured(metric, scope, period)
            rows, key = sorted(rows, key=lambda ir: -(ir[1].get(metric) or 0)), "branches"
        for i, row in rows:
            v = self.shown(res, f"{key}/{i}/{metric}", metric)
            self.findings.append(f"{self.name(row['branch_id'])}: {self.t['kpi'][metric]} {v}")

    def detail(self, kind: str, scope: list[str], period: str) -> None:
        if kind == "waste":
            (res,) = self.run.batch([self.call("get_waste_summary", {"period": period}, scope)])
            self.findings.extend(
                [
                    f"{self.name(r['branch_id'])}: {self.waste_line(res, i, r)}"
                    for i, r in self.rows(res, "branches", scope)
                ]
            )
        elif kind == "labour":
            (res,) = self.run.batch([self.call("get_staffing_plan", {"date": self.today}, scope)])
            self.findings.extend(
                [
                    f"{self.name(r['branch_id'])}: {self.labour_line(res, i, staffing=True)}"
                    for i, r in self.rows(res, "branches", scope)
                ]
            )
        elif kind == "supplier_prices":
            (res,) = self.run.batch([self.call("get_supplier_prices", {"period": period}, scope)])
            branch = scope[0] if len(scope) == 1 else None
            self.findings.extend(self.supplier_lines(res, branch, changed_only=False))
        elif kind == "inventory":
            (res,) = self.run.batch([self.call("get_inventory_status", {"only_at_risk": True}, scope)])
            for i, r in self.rows(res, "items", scope):
                item = clean_name(str(r.get("name") or r.get("item_id")))[0]
                days = self.r.value(res[1], f"items/{i}/days_of_cover")
                self.findings.append(
                    f"{self.name(r['branch_id'])}: "
                    + self.t["cover"].format(item=item, days=days, status=r.get("status", ""))
                )
        elif kind == "food_cost":
            compare, supplier, waste = self.run.batch(
                [
                    self.call(
                        "compare_periods", {"period": period, "compare_to": previous_period(period, self.today)}, scope
                    ),
                    self.call("get_supplier_prices", {"period": period}, scope),
                    self.call("get_waste_summary", {"period": period}, scope),
                ]
            )
            wrows = {r["branch_id"]: (i, r) for i, r in self.rows(waste, "branches", scope)}
            for i, r in self.rows(compare, "branches", scope):
                b, p = r["branch_id"], f"branches/{i}/"
                parts = [
                    self.t["food"].format(
                        now=self.r.value(compare[1], p + "cost_of_sales_pct", pct=True),
                        before=self.r.value(compare[1], p + "cost_of_sales_pct_compare", pct=True),
                        chg=self.r.value(compare[1], p + "cost_of_sales_pct_change_pts", pts=True, sign=True),
                    )
                ]
                parts += self.supplier_lines(supplier, b)
                if b in wrows:
                    parts.append(self.waste_line(waste, *wrows[b]))
                self.findings.append(f"{self.name(b)}: " + ("؛ " if self.lang == "ar" else "; ").join(parts))

    def biggest_change_detail(self, scope: list[str], period: str, metric: str, kind: str) -> None:
        compare, rows = self.measured(metric, scope, period, change=True)
        field = change_field(metric)
        if not rows:
            return
        # "biggest change": the largest fall for a measure of results, the largest rise for a cost share
        i, row = (max if metric in COSTS else min)(rows, key=lambda ir: ir[1].get(field) or 0)
        chg = self.r.value(
            compare[1], f"branches/{i}/{field}", pct=not metric.endswith("_pct"), pts=metric.endswith("_pct"), sign=True
        )
        self.lead.append(
            self.t["biggest"].format(branch=self.name(row["branch_id"]), metric=self.t["kpi"][metric], chg=chg)
        )
        self.detail(kind, [row["branch_id"]], period)

    def conditional(self, scope: list[str], period: str, cond: dict[str, Any]) -> str | None:
        metric, test = cond["metric"], cond["test"]
        res, rows = self.measured(metric, scope, period, change=test != "level")
        field = metric if test == "level" else change_field(metric)
        if not rows:
            return None
        i, row = rows[0]
        value = float(row.get(field) or 0)
        value = -value if test == "fall" else value  # "fell more than 10%": the size of the fall, as the user says it
        threshold = abs(float(cond["value"])) if test != "level" else float(cond["value"])
        holds = value > threshold if cond["op"] == ">" else value < threshold
        path, share = f"branches/{i}/{field}", metric.endswith("_pct")
        change = self.r.value(res[1], path, pct=not share, pts=share, sign=True)
        shown = self.shown(res, path, metric) if test == "level" else change
        key = "cond_true" if holds else "cond_false"
        self.lead.append(
            self.t[key].format(branch=self.name(row["branch_id"]), metric=self.t["kpi"][metric], value=shown)
        )
        return str(cond["then"] if holds else cond["else"])

    def note_coverage(self, scope: list[str]) -> None:
        """A C-055 coverage block that says "partial": the branches in scope it leaves out become a stated gap (the
        product's gateway does not read this block, so A depends on the model noticing it)."""
        for key, (data, _) in self.run.results.items():
            cov = data.get("coverage") if isinstance(data, dict) else None
            if isinstance(cov, dict) and cov.get("status") == "partial":
                covered = [b for b in scope if b in (cov.get("branches") or [])]
                missing = [b for b in scope if b not in covered]
                if missing:
                    self.partial.append((json.loads(key)[0], covered, missing))

    def dispatch(self, flow: str, scope: list[str], intent: dict[str, Any], period: str) -> None:
        metric, flow = intent.get("metric"), routed({**intent, "workflow": flow})["workflow"]
        if flow == "profit_drivers":
            self.profit_drivers(scope, period, int(intent.get("top_n") or 3), metric or "operating_profit")
        elif flow == "kpi":
            self.kpi(scope, period, metric)
        elif flow == "compare_branches":
            self.compare_branches(scope, period, metric or "net_sales")
        elif flow == "biggest_change_detail":
            self.biggest_change_detail(scope, period, metric or "operating_profit", intent.get("detail") or "waste")
        elif flow in ("waste", "labour", "supplier_prices", "inventory", "food_cost"):
            self.detail(flow, scope, period)
        elif flow == "conditional" and intent.get("condition"):
            chosen = self.conditional(scope, period, intent["condition"])
            if chosen and chosen != "conditional":
                self.dispatch(chosen, scope, intent, period)


# ------------------------------------------------------------------ what the model sees: no figures
_TAG = r"\{\{ev:(\d+)\}\}"
_UNIT = r"(?: ?(?:SAR|ريال|%|pts|hours|نقطة|ساعة|يوم|days(?: of cover)?))?"
_VS = r" (?:vs|مقابل) "
_BEFORE = r"(?: the period before| في الفترة السابقة)?"
_DIRECTION = {
    "en": ("unchanged", "slight rise", "rise", "sharp rise", "slight fall", "fall", "sharp fall"),
    "ar": ("بدون تغيير", "ارتفاع طفيف", "ارتفاع", "ارتفاع حاد", "انخفاض طفيف", "انخفاض", "انخفاض حاد"),
}


def direction(change: float, lang: str, points: bool = False) -> str:
    """A change as words: its sign and a size class (percent, or percentage points for a share)."""
    small, mid, big = (0.2, 1.0, 3.0) if points else (0.5, 5.0, 20.0)
    words_ = _DIRECTION["ar" if lang == "ar" else "en"]
    size = abs(change)
    if size < small:
        return words_[0]
    k = 1 if size < mid else 2 if size < big else 3
    return words_[k if change > 0 else k + 3]


def model_view(line: str, ledger: EvidenceLedger, lang: str) -> str:
    """A finding as the explaining model sees it: each "now vs before (change)" becomes the change's direction, a
    change on its own becomes its direction, levels are dropped, and branch codes, pack sizes and any other digits go
    too. The model cannot copy a number it never sees, and the schema stops it typing one."""

    def entry(ref: str) -> tuple[float, str]:
        e = ledger.entries[int(ref)]
        return float(e.value), e.path.rsplit("/", 1)[-1]

    def triplet(m: re.Match[str]) -> str:
        change, key = entry(m[3])
        return ": " + direction(change, lang, points=key.endswith("_pts"))

    def pair(m: re.Match[str]) -> str:
        (now, _), (before, _) = entry(m[1]), entry(m[2])
        return ": " + direction((now / before - 1) * 100 if before else 0.0, lang)

    def single(m: re.Match[str]) -> str:
        value, key = entry(m[1])
        if "change" not in key:
            return ""  # a level: dropped
        return ": " + direction(value, lang, points=key.endswith("_pts"))

    text = re.sub(r"\*\*([^*]+?) \([A-Za-z0-9_.:-]{1,64}\)\*\*", r"\1", line)  # **Olaya (R1)** -> Olaya
    text = re.sub(rf" ?{_TAG}{_UNIT}{_VS}{_TAG}{_UNIT}{_BEFORE} \([+]?{_TAG}{_UNIT}\)", triplet, text)
    text = re.sub(rf" ?{_TAG}{_UNIT}{_VS}{_TAG}{_UNIT}", pair, text)
    text = re.sub(rf" ?(?:at |عند )?[+-]?{_TAG}{_UNIT}", single, text)
    text = re.sub(r"\S*[0-9\u0660-\u0669\u06f0-\u06f9]\S*", "", text)  # 1kg, 500g, any digit left in a name
    text = re.sub(r"\s*[,،]\s*\)", ")", text)
    text = re.sub(r"\(\s*[:,،]?\s*", "(", text).replace("()", "")
    text = re.sub(r":\s*:", ":", text)
    text = re.sub(r"\s+([,،;؛:)])", r"\1", text)
    return re.sub(r" {2,}", " ", text).strip()


# ------------------------------------------------------------------ LLM call 2: explanation
def explain_schema(n: int) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": {
            "summary": {"type": "string", "pattern": words(50)},
            "reasons": {
                "type": "array",
                "items": {"type": "string", "pattern": words(30)},
                "minItems": n,
                "maxItems": n,
            },
            "next_step": {"type": "string", "pattern": words(30)},
        },
        "required": ["summary", "reasons", "next_step"],
    }


def explain_prompt(lang_hint: str) -> str:
    return f"""You explain a restaurant chain's FINDINGS to its manager. Code computed every finding from
verified data. Reply with JSON only: "summary" (one or two sentences on what the findings mean together), "reasons" (one
short sentence per finding, in the same order: why it matters or what likely drives it, using only what the finding
says), "next_step" (one concrete action). Never write a number or an amount, in digits or in words, and no ratio
such as doubled, half or twice: the answer shows every figure next to your words. Use the findings' branch and item
names as written. Write in {lang_hint}."""


def lang_hint(message: str) -> str:
    ratio = arabic_ratio(message)
    if ratio >= 0.6:
        return "Arabic, in the user's own dialect (Egyptian Arabic if the question is Egyptian)"
    if ratio >= 0.2:
        return "Arabic, keeping the English terms the user mixed in"
    return "English"


# ------------------------------------------------------------------ one turn
def _json_call(
    llm: Any,
    system: str,
    user: str,
    schema: dict[str, Any],
    max_tokens: int,
    time_limit: float,
    calls: list[dict[str, Any]],
) -> tuple[dict[str, Any] | None, str]:
    payload = {
        "model": llm.model,
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        "max_tokens": max_tokens,
        "temperature": llm.temperature,
        "stream": False,
        "response_format": {"type": "json_schema", "json_schema": {"name": "reply", "schema": schema}},
    }
    started = time.perf_counter()
    body = llm._send(payload, time_limit)
    choice = (body.get("choices") or [{}])[0]
    text = (choice.get("message") or {}).get("content") or ""
    usage = body.get("usage") or {}
    calls.append(
        {
            "ms": int((time.perf_counter() - started) * 1000),
            "prompt_tokens": usage.get("prompt_tokens", 0),
            "completion_tokens": usage.get("completion_tokens", 0),
            "stop": choice.get("finish_reason"),
        }
    )
    try:
        parsed = json.loads(text)
    except ValueError:
        return None, text
    return (parsed if isinstance(parsed, dict) else None), text


def chat(llm: Any, req: ChatRequest, dotnet: Any) -> dict[str, Any]:
    """One turn of architecture B. Returns what the bench scores: answer, calls, rounds, trace, raw model text."""
    started = time.perf_counter()
    user, lang = req.user, req.user.language
    facts = fixtures.facts()
    context = build_context(req, facts, fixtures.NOW, stale_data_days=3)
    gateway = ToolGateway(cast(DotNetClient, dotnet), user, now=fixtures.NOW)
    run = Run(gateway, started)
    llm_calls: list[dict[str, Any]] = []
    raw: list[str] = []
    bad = 0
    today = fixtures.NOW.date().isoformat()
    trace: dict[str, Any] = {"route": "hybrid", "llm_calls": llm_calls, "numbers_removed": 0, "segments_removed": 0}

    refusal = policy.refusal_reason(req.message)
    if refusal:
        trace.update(outcome=f"refused:{refusal}", tool_calls=[], error_codes=[])
        return {
            "answer": policy.REFUSALS[refusal][lang],
            "calls": [],
            "rounds": [],
            "trace": trace,
            "raw": raw,
            "bad_replies": 0,
            "intent": None,
        }

    known = facts.facts(user.tenant_id, list(user.branch_ids))
    cities = sorted({f.city for f in known.branches.values() if f.city})
    intent, text = _json_call(
        llm,
        intent_prompt(req, known, today),
        _user_turn(req),
        intent_schema(user, cities),
        256,
        max(1.0, run.left()),
        llm_calls,
    )
    raw.append(text)
    if intent is None or intent.get("workflow") not in WORKFLOWS:
        bad += 1
        intent = {"workflow": "unsupported", "period": "this_month"}
    trace["model_form"] = intent
    city_of = {b: str(getattr(known.branches.get(b), "city", None) or "") for b in user.branch_ids}
    said = read(req.message, cities)
    intent, changed = settle(intent, said, earlier(req.history, cities), city_of)
    if changed:
        trace["words_over_model"] = changed
    period = str(intent.get("period") or "this_month")
    scope = [b for b in intent.get("branches") or [] if b in user.branch_ids] or list(user.branch_ids)

    flows = Workflows(run, user, known, lang, today)
    if intent["workflow"] != "unsupported":
        flows.answer(tasks(intent, said), scope, period)
        flows.note_coverage(scope)
    findings = [f for s in flows.sections for f in s.findings]

    prose: dict[str, Any] | None = None
    context_lines = [model_view(f, run.ledger, lang) for s in flows.sections for f in s.lead]
    seen = [model_view(f, run.ledger, lang) for f in findings]
    moved = any(w in v for v in seen for w in _DIRECTION["ar" if lang == "ar" else "en"])
    if seen and moved and run.left() > 2:  # only changes need explaining; a level answers its question alone
        shown = "\n".join([*(f"CONTEXT: {c}" for c in context_lines), "FINDINGS:", *(f"- {v}" for v in seen)])
        trace["model_view"] = shown
        try:
            prose, text = _json_call(
                llm,
                explain_prompt(lang_hint(req.message)),
                shown,
                explain_schema(len(findings)),
                600,
                max(1.0, run.left() - 1),
                llm_calls,
            )
            raw.append(text)
            if prose is None:
                bad += 1
        except Exception as exc:  # noqa: BLE001 - the answer stands without prose: every figure is code's
            run.errors.append(type(exc).__name__)

    def own(text: Any) -> str:
        """One string the model wrote, checked alone by the product validator: if it states anything the validator
        cannot trace (a number in words, a ratio), only that string goes; the figures beside it stay."""
        if not text:
            return ""
        v = verify(
            str(text),
            run.ledger,
            lang=lang,
            question=req.message,
            args=[a for _, a in run.calls],
            branch_ids=list(user.branch_ids),
        )
        if v.untraced or v.segments_removed or not v.text.strip():
            trace["prose_dropped"] = trace.get("prose_dropped", 0) + 1
            return ""
        return v.text.strip()

    if prose:
        prose = {
            "summary": own(prose.get("summary")),
            "reasons": [own(r) for r in prose.get("reasons") or []],
            "next_step": own(prose.get("next_step")),
        }
    reasons = list((prose or {}).get("reasons") or [])
    lines: list[str] = []
    if prose and prose.get("summary"):
        lines += [str(prose["summary"]), ""]
    for section in flows.sections:
        heading = f"**{section.title}**" if len(flows.sections) > 1 else section.heading
        lines += [*(["", heading] if len(flows.sections) > 1 else []), *section.lead]
        if section.findings and len(flows.sections) == 1:
            lines.append(heading)
        for i, f in enumerate(section.findings):
            lines.append(f"{i + 1}. {f}")
            if reasons and (reason := reasons.pop(0)):
                lines.append(str(reason))  # its own line: a label on it ("Inferred:") never covers the figures
    if intent["workflow"] == "unsupported":
        lines.append(T[lang]["unsupported"])
    if flows.left_out:
        lines += ["", T[lang]["left_out"].format(topics=", ".join(dict.fromkeys(flows.left_out)))]
    if prose and prose.get("next_step"):
        lines += ["", f"{T[lang]['next']} {prose['next_step']}"]
    checked = verify(
        "\n".join(lines),
        run.ledger,
        lang=lang,
        question=req.message,
        args=[a for _, a in run.calls],
        branch_ids=list(user.branch_ids),
        known_dates=context.dates,
        names=context.names,
    )
    answer = compose(checked, run.ledger, run.outcomes, lang=lang, stale_data=context.stale, data_until=context.until)
    gaps = [
        T[lang]["partial"].format(
            topic=T[lang]["topics"].get(tool, tool), covered=", ".join(covered) or "-", missing=", ".join(missing)
        )
        for tool, covered, missing in {(t, tuple(c), tuple(m)): (t, c, m) for t, c, m in flows.partial}.values()
    ]
    answer = "\n".join([answer, *gaps]) if gaps else answer
    trace.update(
        numbers_removed=checked.untraced,
        segments_removed=checked.segments_removed,
        numbers_rendered=checked.rendered,
        tool_calls=run.trace_calls,
        error_codes=sorted(set(run.errors)),
        outcome="answered",
        flags=flows.flags,
    )
    return {
        "answer": answer,
        "calls": run.calls,
        "rounds": run.rounds,
        "trace": trace,
        "raw": raw,
        "bad_replies": bad,
        "intent": intent,
        "verification": isinstance(checked, Verification),
    }
