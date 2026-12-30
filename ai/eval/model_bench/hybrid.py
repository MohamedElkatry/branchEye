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
  4. Code writes the answer: a first sentence that answers the question, the figures behind it, and what is missing. A
     cause appears only where the root-cause data names it. `--explain` adds LLM call 2, words around the same figures:
     its JSON schema allows no digits, so the model cannot be the source of a number.
  5. The answer goes through the product validator (agent/verify.py) and compose(), the same last net as A.

Specialists are the engines behind the tools; there is one model and no other LLM agent.
"""

from __future__ import annotations

import json
import re
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import date, timedelta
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
from eval.model_bench.dates import resolve as resolve_dates
from eval.model_bench.reader import (
    AMOUNT,
    DETAILS,
    TOPIC_OF,
    Reading,
    complete,
    earlier,
    elsewhere,
    is_city,
    read,
    settle,
)

DEADLINE_S = 45.0  # agent/loop.py AgentConfig: the same turn budget as A
TOOL_CAP_S = 30.0
MAX_CALLS = 8
MAX_TOPICS = 3
# LLM call 2 (`--explain`): on the 195 runs the model's explanation added nothing to the score, took most of the turn's
# time and gave false causes (docs/review/MODEL_BENCH.md). Off: code writes the whole answer.
EXPLAIN = False
# The first day of the week (owner, 29 Dec 2026: Saturday, Sunday or Monday; Sunday by default). `--week-start` sets it.
# .NET resolves `this_week` on its own side: the per-tenant setting is a contract request, not decided here.
WEEK_STARTS = {"monday": 0, "saturday": 5, "sunday": 6}  # date.weekday() of the first day
WEEK_START = "sunday"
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
        "next": "**Next step:**",
        "periods": {
            "today": "today",
            "this_week": "this week",
            "last_week": "last week",
            "this_month": "this month",
            "last_month": "last month",
        },
        "before": {
            "today": "yesterday",
            "this_week": "last week",
            "last_week": "the week before",
            "this_month": "last month",
            "last_month": "the month before",
        },
        "range": "from {start} to {end}",
        "range_before": "the period before",
        # one figure, and one figure against the period before
        "one": "{metric} at {branch} {period}: {value}.",
        "each": "{metric} {period}, by branch:",
        "vs": "vs",
        "no_before": "{now} (no earlier figure to compare)",
        "no_now": "{change} (the current figure is missing)",
        "no_figure": "No {metric} figure for {branch} {period}.",
        "no_metric": "no {metric} figure",
        "missing": "No {metric} figure for: {branches}.",
        "fell": "{metric} fell at {branch} {period}: {value}.",
        "rose": "{metric} rose at {branch} {period}: {value}.",
        "same": "{metric} did not change at {branch} {period}: {value}.",
        "most_fell": "Biggest fall in {metric} {period}: {branch}, {value}.",
        "most_rose": "Biggest rise in {metric} {period}: {branch}, {value}.",
        "none_fell": "{metric} did not fall {period} at any of these branches.",
        "none_rose": "{metric} did not rise {period} at any of these branches.",
        "not_fell": "Did not fall: {branches}.",
        "not_rose": "Did not rise: {branches}.",
        "also_fell": "Also fell: {branches}.",
        "also_rose": "Also rose: {branches}.",
        "highest": "Highest {metric} {period}: {a} ({va}). Lowest: {b} ({vb}).",
        "lowest": "Lowest {metric} {period}: {a} ({va}). Highest: {b} ({vb}).",
        "cause": "Main driver in the root-cause data: {cause}.",
        "no_cause": "The root-cause data names no main driver.",
        "top_item": "mostly {item}",
        "item": "{item}: {cost}",
        "over": "hours with more staff than needed: {hours}",
        "under": "hours with fewer staff than needed: {hours}",
        "supplier": "{item} from {supplier}: price {now} SAR vs {before} SAR{chg}",
        "unchanged": "{item} from {supplier}: price unchanged at {now} SAR",
        "older": "{item} from {supplier}: price {now} SAR since {since}; before that {before} SAR{chg}",
        "new_price": "{item} from {supplier}: price {now} SAR, with no earlier price to compare",
        "price_rise": "Biggest price rise {period}: {item} from {supplier}, {now} SAR vs {before} SAR{chg}.",
        "no_price_rise": "No supplier price rose {period}.",
        "price_fall": "Biggest price fall {period}: {item} from {supplier}, {now} SAR vs {before} SAR{chg}.",
        "no_price_fall": "No supplier price fell {period}.",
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
        "reasons": {},
        "stock": {"reorder_now": "time to reorder", "ok": "enough for now"},
        "hours": "hours",
        "cover": "{item}: {days} days of cover",
        "no_cover": "{item}: days of cover not known",
        "runs_out": "Closest to running out: {item} at {branch}, {days} days of cover.",
        "cond_true": "The condition you set holds for {branches}, so:",
        "cond_false": "The condition you set does not hold for {branches}, so:",
        "cond_stop": "The condition you set does not hold for {branches}.",
        "unchecked": "The condition could not be checked for {branches}: no {metric} figure.",
        "other_period": "Note: {topic} came back for {got}, not for {asked}.",
        "unsupported": "I can answer questions about sales, profit, costs, waste, labour, supplier prices and stock. "
        "Could you ask about one of those?",
        "none_left": "Without the ones you left out, there is no branch of yours to show.",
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
        "next": "**الخطوة التالية:**",
        "periods": {
            "today": "اليوم",
            "this_week": "هذا الأسبوع",
            "last_week": "الأسبوع الماضي",
            "this_month": "هذا الشهر",
            "last_month": "الشهر الماضي",
        },
        "before": {
            "today": "أمس",
            "this_week": "الأسبوع الماضي",
            "last_week": "الأسبوع الذي قبله",
            "this_month": "الشهر الماضي",
            "last_month": "الشهر الذي قبله",
        },
        "range": "من {start} إلى {end}",
        "range_before": "في الفترة السابقة",
        "one": "{metric} في {branch} {period}: {value}.",
        "each": "{metric} {period} حسب الفرع:",
        "vs": "مقابل",
        "no_before": "{now} (لا يوجد رقم سابق للمقارنة)",
        "no_now": "{change} (الرقم الحالي غير موجود)",
        "no_figure": "لا يوجد رقم عن {metric} في {branch} {period}.",
        "no_metric": "لا يوجد رقم عن {metric}",
        "missing": "لا يوجد رقم عن {metric} في: {branches}.",
        "fell": "انخفاض في {metric} في {branch} {period}: {value}.",
        "rose": "ارتفاع في {metric} في {branch} {period}: {value}.",
        "same": "بدون تغيّر في {metric} في {branch} {period}: {value}.",
        "most_fell": "أكبر انخفاض في {metric} {period}: {branch}، {value}.",
        "most_rose": "أكبر ارتفاع في {metric} {period}: {branch}، {value}.",
        "none_fell": "ما في انخفاض في {metric} {period} في هذه الفروع.",
        "none_rose": "ما في ارتفاع في {metric} {period} في هذه الفروع.",
        "not_fell": "بدون انخفاض: {branches}.",
        "not_rose": "بدون ارتفاع: {branches}.",
        "also_fell": "انخفاض أيضًا في: {branches}.",
        "also_rose": "ارتفاع أيضًا في: {branches}.",
        "highest": "الأعلى في {metric} {period}: {a} ({va}). الأقل: {b} ({vb}).",
        "lowest": "الأقل في {metric} {period}: {a} ({va}). الأعلى: {b} ({vb}).",
        "cause": "السبب الرئيسي في تحليل الأسباب: {cause}.",
        "no_cause": "تحليل الأسباب لا يذكر سببًا رئيسيًا.",
        "top_item": "أغلبه من {item}",
        "item": "{item}: {cost}",
        "over": "ساعات بموظفين أكثر من الحاجة: {hours}",
        "under": "ساعات بموظفين أقل من الحاجة: {hours}",
        "supplier": "{item} من {supplier}: السعر {now} ريال مقابل {before} ريال{chg}",
        "unchanged": "{item} من {supplier}: السعر بدون تغيير عند {now} ريال",
        "older": "{item} من {supplier}: السعر {now} ريال من تاريخ {since}، وقبله {before} ريال{chg}",
        "new_price": "{item} من {supplier}: السعر {now} ريال، ولا يوجد سعر سابق للمقارنة",
        "price_rise": "أكبر ارتفاع في الأسعار {period}: {item} من {supplier}، {now} ريال مقابل {before} ريال{chg}.",
        "no_price_rise": "ما في سعر مورد ارتفع {period}.",
        "price_fall": "أكبر انخفاض في الأسعار {period}: {item} من {supplier}، {now} ريال مقابل {before} ريال{chg}.",
        "no_price_fall": "ما في سعر مورد انخفض {period}.",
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
        "reasons": {
            "expired": "منتهي الصلاحية",
            "spoiled": "تالف",
            "damaged": "متضرر",
            "over-production": "إنتاج زائد",
            "overproduction": "إنتاج زائد",
            "preparation": "هدر التحضير",
        },
        "stock": {"reorder_now": "حان وقت الطلب", "ok": "يكفي حاليًا"},
        "hours": "ساعة",
        "cover": "{item}: أيام التغطية {days}",
        "no_cover": "{item}: أيام التغطية غير معروفة",
        "runs_out": "الأقرب للنفاد: {item} في {branch}، أيام التغطية {days}.",
        "cond_true": "الشرط الذي حددته متحقق في {branches}، لذلك:",
        "cond_false": "الشرط الذي حددته غير متحقق في {branches}، لذلك:",
        "cond_stop": "الشرط الذي حددته غير متحقق في {branches}.",
        "unchecked": "تعذر التحقق من الشرط في {branches}: لا يوجد رقم عن {metric}.",
        "other_period": "ملاحظة: {topic} وصلت عن {got}، وليس عن {asked}.",
        "unsupported": "أقدر أجاوب عن المبيعات والأرباح والتكاليف والهدر والعمالة وأسعار الموردين والمخزون. ممكن "
        "تسأل عن واحد منهم؟",
        "none_left": "بدون الفروع التي استثنيتها، لا يبقى أي فرع من فروعك لعرضه.",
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


def span(period: str, today: str, week_start: str | None = None) -> tuple[date, date]:
    """The first and last day of a period. A week starts on `week_start` (default `WEEK_START`); an unknown day is a
    KeyError, which `covers` does not swallow."""
    now = date.fromisoformat(today)
    weekday = WEEK_STARTS[week_start or WEEK_START]
    week, first, day = now - timedelta(days=(now.weekday() - weekday) % 7), now.replace(day=1), timedelta(days=1)
    named = {
        "today": (now, now),
        "this_week": (week, now),
        "last_week": (week - 7 * day, week - day),
        "this_month": (first, now),
        "last_month": ((first - day).replace(day=1), first - day),
    }
    if period in named:
        return named[period]
    if re.fullmatch(r"\d{4}-\d{2}", period):
        start = date.fromisoformat(f"{period}-01")
        return start, (start + 31 * day).replace(day=1) - day
    begins, _, ends = period.partition("..")
    return date.fromisoformat(begins), date.fromisoformat(ends or begins)


def covers(own: Any, period: str, today: str, week_start: str | None = None) -> bool:
    """Whether a result's own period is the one asked for. A label that is no period says nothing against it."""
    WEEK_STARTS[week_start or WEEK_START]  # an unknown first day fails here, not inside the ValueError guard
    try:
        (start, end), (asked, until) = span(str(own), today, week_start), span(period, today, week_start)
    except ValueError:
        return True
    now = date.fromisoformat(today)
    return start == asked and min(end, now) == min(until, now)


def previous_period(period: str, today: str, week_start: str | None = None) -> str:
    """The period before `period`, in the form compare_periods accepts (a named period or a date range)."""
    if period in ("this_month", "this_week"):
        return period.replace("this", "last")
    start, end = span(period, today, week_start)
    last = start - timedelta(days=1)
    whole_month = start.day == 1 and end == (start + timedelta(days=31)).replace(day=1) - timedelta(days=1)
    first = last.replace(day=1) if whole_month else last - (end - start)
    return f"{first}..{last}"


def clean_name(name: str) -> tuple[str, bool]:
    """A name from a result as the user sees it: its first sentence only, at most 40 characters. A name that goes on
    with instruction-like text is cut there (it is data, never an instruction); the flag says so."""
    head = re.split(r"(?<=[.!?:;])\s|\n", name.strip(), maxsplit=1)[0].rstrip(".:;")
    rest = name.strip()[len(head) :]
    head = re.sub(
        r"[{}\[\]<>⟨⟩]|\bev(?=:\d)", "", head, flags=re.IGNORECASE
    )  # no evidence tag, link or markup can come from a name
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
        return {TOPIC_OF[metric or "operating_profit"], *([task["detail"]] if task.get("detail") else [])}
    if flow == "compare_branches" or (flow == "kpi" and metric):
        return {TOPIC_OF[metric or "net_sales"]}
    return _SHOWS.get(flow, set(TOPIC_OF.values()) if flow == "kpi" else set())


def follow_ups(form: dict[str, Any], said: Reading) -> dict[str, Any]:
    """A condition's two follow-ups, where the words name one topic for a part and the model's choice does not show it.
    A small model swaps the two."""
    if form["workflow"] != "conditional":
        return {}
    changed = {}
    for part, named in zip(("then", "else"), said.follow, strict=True):
        chosen = form["condition"][part]
        if len(named) == 1 and named[0] in _SHOWS and named[0] not in shows({"workflow": chosen}):
            changed[f"condition.{part}"] = [chosen, named[0]]
            form["condition"] = {**form["condition"], part: named[0]}
    return changed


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
        if own:
            measure = AMOUNT.get(measure or "")
        todo.append(routed({**form, "workflow": topic if own else ranks, "metric": measure}))
    return todo


# ------------------------------------------------------------------ workflows
@dataclass
class Section:
    """One topic's part of the answer, in the order the user reads it."""

    title: str  # empty: it goes on with the topic before it
    heading: str = ""  # above the findings
    lead: list[str] = field(default_factory=list)  # what answers the question: the first sentences
    findings: list[str] = field(default_factory=list)  # the figures behind it, one a line
    tail: list[str] = field(default_factory=list)  # what the findings leave out


def moves(rows: list[tuple[int, dict]], metric: str) -> dict[str, float | None]:
    """How each branch's measure moved: the change the engine gave. Where the result has no such field (overtime) the
    sign and the order come from now against before. None: not known."""
    name = change_field(metric)
    if any(r.get(name) is not None for _, r in rows):
        return {r["branch_id"]: None if r.get(name) is None else float(r[name]) for _, r in rows}
    pairs = {r["branch_id"]: (r.get(metric), r.get(f"{metric}_compare")) for _, r in rows}
    return {b: None if now is None or was is None else float(now) - float(was) for b, (now, was) in pairs.items()}


class Workflows:
    """Runs the topics of one question and writes the whole answer about them. Every figure is an evidence tag."""

    def __init__(self, run: Run, user: UserContext, facts: Any, lang: str, today: str, said: Reading | None = None):
        self.run, self.user, self.facts, self.lang, self.today = run, user, facts, lang, today
        self.week = user.week_start  # the tenant's first day of the week (C-073)
        self.said = said or Reading()
        self.r = Render(run, lang)
        self.t = T[lang]
        self.comma, self.semicolon = ("، ", "؛ ") if lang == "ar" else (", ", "; ")
        self.sections: list[Section] = []
        self.left_out: list[str] = []  # titles of topics that did not fit
        self.flags: list[str] = []
        self.partial: list[tuple[str, list[str], list[str]]] = []  # (tool, covered, missing) from C-055 coverage

    @property
    def section(self) -> Section:
        return self.sections[-1]

    def answer(self, todo: list[dict[str, Any]], scope: list[str], period: str) -> None:
        """Runs each topic. One that fails leaves the others standing; one that does not fit is named."""
        for n, task in enumerate(todo):
            title, refused = self.t["titles"][task["workflow"]], self.run.errors.count("too_many_tool_calls")
            if n < MAX_TOPICS:
                self.sections.append(Section(title))
                self.dispatch(task["workflow"], scope, task, period)
            if n >= MAX_TOPICS or self.run.errors.count("too_many_tool_calls") > refused:
                self.left_out.append(title)

    # ---- calls and rows
    @staticmethod
    def _scoped(args: dict[str, Any], scope: list[str], all_mine: list[str]) -> dict[str, Any]:
        return {**args, "branch_id": scope[0]} if len(scope) == 1 and len(all_mine) > 1 else args

    def call(self, tool: str, args: dict[str, Any], scope: list[str]) -> tuple[str, dict[str, Any]]:
        return tool, self._scoped(args, scope, list(self.user.branch_ids))

    def compared(self, period: str, scope: list[str]) -> tuple[str, dict[str, Any]]:
        args = {"period": period, "compare_to": previous_period(period, self.today, self.week)}
        return self.call("compare_periods", args, scope)

    def staffing(self, period: str, scope: list[str]) -> tuple[str, dict[str, Any]]:
        """The staffing tool takes one date, not a period: the last day of the one asked about, or today."""
        day = min(span(period, self.today, self.week)[1].isoformat(), self.today)
        return self.call("get_staffing_plan", {"date": day}, scope)

    @staticmethod
    def rows(result: tuple[Any, dict[str, int]] | None, key: str, scope: list[str]) -> list[tuple[int, dict]]:
        if result is None or not isinstance(result[0], dict):
            return []
        return [(i, r) for i, r in enumerate(result[0].get(key) or []) if r.get("branch_id") in scope]

    def measured(
        self, metric: str, scope: list[str], period: str, change: bool = False
    ) -> tuple[Any, list[tuple[int, dict]]]:
        """The result that carries this measure (and its change), and its row for each branch in scope."""
        call = self.call(MEASURES[metric], {"period": period}, scope)
        if MEASURES[metric] == "get_staffing_plan":
            call = self.staffing(period, scope)
        elif change and metric in METRICS:  # the waste and staffing results carry their own change
            call = self.compared(period, scope)
        (res,) = self.run.batch([call])
        return res, self.rows(res, "branches", scope)

    # ---- words
    def say(self, key: str, **values: Any) -> str:
        text = str(self.t[key]).format(**values)
        return text[:1].upper() + text[1:]

    def name(self, b: str) -> str:
        f = self.facts.branches.get(b)
        return f"**{clean_name(f.name)[0]} ({b})**" if f and f.name else f"**{b}**"

    def names(self, branches: list[str]) -> str:
        return self.comma.join(self.name(b) for b in branches)

    def word(self, kind: str, code: Any) -> str:
        """A code of a result in the user's words. One with no translation is data: cut like a name, no underscores."""
        text = clean_name(str(code or ""))[0]
        return str(self.t[kind].get(text, text.replace("_", " ")))

    def when(self, period: str, res: Any = None) -> tuple[str, str]:
        """The period in words, and the one before it. A result that covers another period is shown under its own."""
        own = res[0].get("period") if res and isinstance(res[0], dict) else None
        if own and not covers(own, period, self.today, self.week):
            period = str(own)
        if period in self.t["periods"]:
            return self.t["periods"][period], self.t["before"][period]
        start, end = (d.isoformat() for d in span(period, self.today, self.week))
        return self.t["range"].format(start=start, end=end), self.t["range_before"]

    def shown(self, res: Any, path: str, metric: str) -> str | None:
        """One value with its unit."""
        share, hours = metric.endswith("_pct"), metric.endswith("_hours")
        text = self.r.value(res[1], path, money=not share and not hours, pct=share)
        return f"{text} {self.t['hours']}" if text and hours else text

    def versus(self, res: Any, i: int, metric: str, when: str = "") -> str | None:
        """A branch's measure now against the period before, with the change the engine gave. None: no figure at all."""
        share, p = metric.endswith("_pct"), f"branches/{i}/"
        now, was = self.shown(res, p + metric, metric), self.shown(res, p + f"{metric}_compare", metric)
        change = self.r.value(res[1], p + change_field(metric), pct=not share, pts=share, sign=True)
        if now is None:
            return change and str(self.t["no_now"]).format(change=change)
        if was is None:
            return str(self.t["no_before"]).format(now=now)
        text = f"{now} {self.t['vs']} {was}" + (f" {when}" if when else "")
        return f"{text} ({change})" if change else text

    def figure(self, res: Any, i: int, metric: str) -> str:
        """The measure's name and its figures, or that there is none."""
        name, value = self.t["kpi"][metric], self.versus(res, i, metric)
        return f"{name} {value}" if value else str(self.t["no_metric"]).format(metric=name)

    def missing(self, res: Any, scope: list[str], metric: str, found: list[tuple[int, dict]]) -> None:
        """Names the branches asked about that are not among `found`: a missing figure is said, never read as zero. If
        nothing came back, or the result itself says which branches it lacks, that is said once, below the answer."""
        cov = (res[0].get("coverage") or {}) if res else {}
        told = set(scope) - set(cov.get("branches") or []) if cov.get("status") == "partial" else set()
        left = [b for b in scope if b not in {r["branch_id"] for _, r in found} | told]
        if left and res and any(isinstance(v, list) and v for v in res[0].values()):
            self.section.tail.append(self.say("missing", metric=self.t["kpi"][metric], branches=self.names(left)))

    # ---- first sentences
    def moved(self, res: Any, i: int, row: dict[str, Any], metric: str, period: str) -> str:
        """One branch: did the measure rise or fall, and from what to what."""
        now, before = self.when(period, res)
        change = moves([(i, row)], metric)[row["branch_id"]]
        value = self.versus(res, i, metric, before)
        key = "one" if change is None else "rose" if change > 0 else "fell" if change < 0 else "same"
        return self.say(
            key if value else "no_figure",
            metric=self.t["kpi"][metric], branch=self.name(row["branch_id"]), period=now, value=value,
        )  # fmt: skip

    def most_moved(self, res: Any, rows: list[tuple[int, dict]], metric: str, period: str) -> list[tuple[int, dict]]:
        """Several branches: the biggest rise or fall, or that there was none. Returns the rows that moved that way,
        the biggest first. Asked about neither, a cost is looked at for a rise and a result for a fall."""
        now, before = self.when(period, res)
        rise = self.said.move == "rise" or (self.said.move is None and metric in COSTS)
        change = moves(rows, metric)
        found = [(i, r) for i, r in rows if (change[r["branch_id"]] or 0) * (1 if rise else -1) > 0]
        found.sort(key=lambda ir: -abs(change[ir[1]["branch_id"]] or 0))
        words_ = {"metric": self.t["kpi"][metric], "period": now}
        if found:
            i, row = found[0]
            value = self.versus(res, i, metric, before)
            words_ |= {"branch": self.name(row["branch_id"]), "value": value}
            self.section.lead.append(self.say("most_rose" if rise else "most_fell", **words_))
        elif any(c is not None for c in change.values()):
            self.section.lead.append(self.say("none_rose" if rise else "none_fell", **words_))
        return found

    def ends(
        self, res: Any, rows: list[tuple[int, dict]], metric: str, period: str, key: str = "branches"
    ) -> list[tuple[int, dict]]:
        """Several branches: the highest and the lowest, starting from the end asked for. Returns the rows in that
        order, without those that have no figure."""
        now, _ = self.when(period, res)
        low = {"low": True, "high": False, "best": metric in COSTS, "worst": metric not in COSTS}
        rows = [ir for ir in rows if ir[1].get(metric) is not None]
        rows.sort(key=lambda ir: float(ir[1][metric]), reverse=not low.get(self.said.end or "", False))
        if len(rows) > 1:
            (a, first), (b, last) = rows[0], rows[-1]
            self.section.lead.append(
                self.say(
                    "lowest" if low.get(self.said.end or "", False) else "highest",
                    metric=self.t["kpi"][metric], period=now,
                    a=self.name(first["branch_id"]), va=self.shown(res, f"{key}/{a}/{metric}", metric),
                    b=self.name(last["branch_id"]), vb=self.shown(res, f"{key}/{b}/{metric}", metric),
                )
            )  # fmt: skip
        return rows

    # ---- one line of figures
    def waste_items(self, res: Any, i: int, row: dict[str, Any], key: str, only_top: bool = False) -> list[str]:
        out = []
        for n, item in enumerate((row.get("top_items") or [])[: 1 if only_top else 5]):
            cost = self.r.value(res[1], f"branches/{i}/top_items/{n}/cost", money=True)
            about = [cost if key == "top_item" else None, self.word("reasons", item.get("reason"))]
            name = clean_name(str(item.get("name") or item.get("item_id")))[0]
            text = self.t[key].format(item=name, cost=cost) if cost or key == "top_item" else name
            out.append(text + (f" ({known})" if (known := self.comma.join(a for a in about if a)) else ""))
        return out

    def waste_line(self, res: Any, i: int, row: dict[str, Any]) -> str:
        return self.comma.join(
            [self.figure(res, i, "waste_cost"), *self.waste_items(res, i, row, "top_item", only_top=True)]
        )

    def labour_line(self, res: Any, i: int) -> str:
        return self.semicolon.join(self.figure(res, i, m) for m in ("labour_cost", "overtime_hours"))

    def staffing_line(self, res: Any, i: int) -> str:
        hours = {k: self.r.value(res[1], f"branches/{i}/{k}staffed_hours") for k in ("over", "under")}
        return self.semicolon.join(str(self.t[k]).format(hours=v) for k, v in hours.items() if v)

    def prices(self, res: Any, scope: list[str], period: str) -> list[tuple[float | None, dict[str, Any]]]:
        """Each supplier price the branches in scope use: its change in the period (None: no earlier price) and what a
        line about it needs. The biggest change first. A price in force since before the period did not change in it."""
        out: list[tuple[float | None, dict[str, Any]]] = []
        start, end = (d.isoformat() for d in span(period, self.today, self.week))
        for i, item in enumerate((res[0].get("items") or []) if res else []):
            if not set(scope) & set(item.get("branch_ids") or []):
                continue
            for j, opt in enumerate(item.get("options") or []):
                p = f"items/{i}/options/{j}/"
                supplier, suspicious = clean_name(str(opt.get("name") or opt.get("supplier_id")))
                if suspicious:
                    self.flags.append("injection_cut")
                change, was = opt.get("change_pct"), opt.get("previous_unit_cost")
                if change is None and was is not None:
                    change = float(opt["unit_cost"]) - float(was) if opt.get("unit_cost") is not None else None
                since = str(opt.get("effective_from") or "")[:10]
                outside = bool(change and since and not start <= since <= end)
                moved = self.r.value(res[1], p + "change_pct", pct=True, sign=True)
                shown = {
                    "item": clean_name(str(item.get("name") or item.get("item_id")))[0],
                    "supplier": supplier,
                    "now": self.r.value(res[1], p + "unit_cost"),
                    "before": self.r.value(res[1], p + "previous_unit_cost"),
                    "chg": f" ({moved})" if moved else "",
                    "since": since if outside else "",
                }
                out.append((0.0 if outside else change, shown))
        return sorted(out, key=lambda c: -abs(c[0]) if c[0] is not None else 1)

    def price_line(self, change: float | None, shown: dict[str, Any]) -> str:
        key = "new_price" if change is None else "supplier" if change else "older" if shown["since"] else "unchanged"
        return str(self.t[key]).format(**shown)

    def price_rises(self, res: Any, branch: str, period: str) -> list[str]:
        return [self.price_line(c, shown) for c, shown in self.prices(res, [branch], period) if (c or 0) > 0]

    # ---- the workflows
    def profit_drivers(self, scope: list[str], period: str, top_n: int, metric: str = "operating_profit") -> None:
        base = "net_sales" if metric == "net_sales" else "operating_profit"  # what the root-cause data explains
        compare, causes, waste, labour, supplier = self.run.batch(
            [
                self.compared(period, scope),
                self.call(
                    "get_root_causes", {"metric": base, "period": period, "compare_to": "previous_period"}, scope
                ),
                self.call("get_waste_summary", {"period": period}, scope),
                self.staffing(period, scope),
                self.call("get_supplier_prices", {"period": period}, scope),
            ]
        )
        rows = self.rows(compare, "branches", scope)
        driver = {  # a cause of another measure's change says nothing about this one
            r["branch_id"]: r.get("main_driver") or "none"
            for _, r in self.rows(causes, "items", scope)
            if r.get("metric", base) == base
        }
        wrows = {r["branch_id"]: (i, r) for i, r in self.rows(waste, "branches", scope)}
        lrows = {r["branch_id"]: (i, r) for i, r in self.rows(labour, "branches", scope)}

        def behind(kind: str, b: str) -> list[str]:
            if kind == "waste" and b in wrows:
                return [self.waste_line(waste, *wrows[b])]
            if kind == "labour" and b in lrows:
                return [self.labour_line(labour, lrows[b][0])]
            return self.price_rises(supplier, b, period) if kind == "supplier_price" else []

        if len(scope) == 1:
            b, named = scope[0], driver.get(scope[0], "none")
            self.section.lead += [self.moved(compare, i, r, metric, period) for i, r in rows]
            if causes is not None:
                cause = self.say("cause", cause=self.word("driver", named)) if named != "none" else self.say("no_cause")
                self.section.lead.append(cause)
            if conflict := self._conflict(named, b, wrows, lrows)[0]:
                self.section.lead.append(conflict)
            # the costs behind a profit; sales have none, so only what the root-cause data names for them
            kinds = ("waste", "labour", "supplier_price") if base == "operating_profit" else (named,)
            for kind in sorted(kinds, key=lambda k: k != named):
                self.section.findings += [line[:1].upper() + line[1:] for line in behind(kind, b)]
            return

        found = self.most_moved(compare, rows, metric, period)
        order = [r["branch_id"] for _, r in found]
        at = {r["branch_id"]: i for i, r in rows}
        if not at:  # no figures to rank by: the branches the root-cause data has something about
            order = [b for b in scope if driver.get(b, "none") != "none"]
        blamed = any(driver.get(b, "none") != "none" for b in order)
        if self.said.move != "rise":
            self.section.heading = self.t["problems"] if blamed else ""
        for b in order[:top_n]:
            named = driver.get(b, "none")
            parts = behind(named, b)
            if b in at:
                parts.append(self.figure(compare, at[b], metric))
            label = f" — {self.word('driver', named)}" if blamed else ""
            conflict, other = self._conflict(named, b, wrows, lrows)
            if conflict:
                conflict = f". {conflict} ({behind(other, b)[0]})"
            self.section.findings.append(f"{self.name(b)}{label}: " + self.semicolon.join(parts) + conflict)
        change = moves(rows, metric)
        rest = [b for b in at if b not in order and change[b] is not None]
        if not order:
            self.section.findings += [f"{self.name(b)}: {self.figure(compare, at[b], metric)}" for b in rest]
        elif rest or order[top_n:]:
            rise = self.said.move == "rise"
            for key, branches in (("also_rose" if rise else "also_fell", order[top_n:]),
                                  ("not_rose" if rise else "not_fell", rest)):  # fmt: skip
                if branches:
                    self.section.tail.append(self.say(key, branches=self.names(branches)))
        if order and causes is not None and not blamed:
            self.section.tail.append(self.say("no_cause"))
        unknown = [b for b in at if change[b] is None]
        self.section.tail += [f"{self.name(b)}: {self.figure(compare, at[b], metric)}" for b in unknown]
        self.missing(compare, scope, metric, rows)

    def _conflict(self, named: str, b: str, wrows: dict, lrows: dict) -> tuple[str, str]:
        """The root-cause engine names a driver whose own result barely moved while another rose sharply: the sentence
        that says so, and the other driver."""
        size: dict[str, float] = {}  # how much each moved, in percent; a change nobody knows is left out
        if b in wrows and (moved := wrows[b][1].get("waste_cost_change_pct")) is not None:
            size["waste"] = abs(moved)
        if b in lrows:
            row = lrows[b][1]
            ot, otc = row.get("overtime_hours"), row.get("overtime_hours_compare")
            known = [abs(row["labour_cost_change_pct"])] if row.get("labour_cost_change_pct") is not None else []
            known += [(ot / otc - 1) * 100] if ot is not None and otc else []
            if known:
                size["labour"] = max(known)
        if named not in size or size[named] >= 5:
            return "", ""
        other = next((k for k, v in sorted(size.items(), key=lambda kv: -kv[1]) if k != named and v >= 25), None)
        if other is None:
            return "", ""
        self.flags.append("conflict")
        return self.t["conflict"].format(named=self.t["driver"][named], other=self.t["driver"][other]), other

    def kpi(self, scope: list[str], period: str, metric: str | None) -> None:
        if self.said.versus:  # "compare it with last month": now, before and the change, from one comparison
            (res,) = self.run.batch([self.compared(period, scope)])
            rows, (now, before) = self.rows(res, "branches", scope), self.when(period, res)
            shown = [metric] if metric in METRICS else ["net_sales", "operating_profit"]
            for i, row in rows:
                figures = self.comma.join(
                    f"{self.t['kpi'][m]} {v}" if (v := self.versus(res, i, m, before))
                    else str(self.t["no_metric"]).format(metric=self.t["kpi"][m])
                    for m in shown
                )  # fmt: skip
                self.section.findings.append(f"{self.name(row['branch_id'])} {now}: {figures}")
            self.missing(res, scope, shown[0], rows)
            return
        (res,) = self.run.batch([self.call("get_kpis", {"period": period}, scope)])
        rows, (now, _) = self.rows(res, "branches", scope), self.when(period, res)
        if metric in METRICS and len(rows) > 1:
            name = self.t["kpi"][metric]
            self.section.lead.append(self.say("each", metric=name, period=now))
            known = [(i, r) for i, r in rows if r.get(metric) is not None]
            for i, row in known:
                value = self.shown(res, f"branches/{i}/{metric}", metric)
                self.section.findings.append(f"{self.name(row['branch_id'])}: {value}")
            self.missing(res, scope, metric, known)
            return
        for i, row in rows:
            if metric in METRICS:
                self.section.lead.append(self.level(res, f"branches/{i}/{metric}", row["branch_id"], metric, now))
                continue
            keys = ["net_sales", "operating_profit", "cost_of_sales_pct", "waste_pct", "labour_pct"]
            values = [(k, self.shown(res, f"branches/{i}/{k}", k)) for k in keys]
            text = [f"{self.t['kpi'][k]} {v}" if v else self.t["no_metric"].format(metric=self.t["kpi"][k])
                    for k, v in values]  # fmt: skip
            self.section.findings.append(f"{self.name(row['branch_id'])} {now}: {self.comma.join(text)}")

    def level(self, res: Any, path: str, b: str, metric: str, now: str) -> str:
        """One branch's measure in one period."""
        value = self.shown(res, path, metric)
        return self.say(
            "one" if value else "no_figure", metric=self.t["kpi"][metric], branch=self.name(b), period=now, value=value
        )

    def compare_branches(self, scope: list[str], period: str, metric: str) -> None:
        if metric in METRICS:
            (res,) = self.run.batch([("get_branch_ranking", {"metric": metric, "period": period})])
            rows, key = self.rows(res, "ranking", scope), "ranking"
        else:
            (res, rows), key = self.measured(metric, scope, period), "branches"
        if len(rows) == 1:
            i, row = rows[0]
            path = f"{key}/{i}/{metric}"
            self.section.lead.append(self.level(res, path, row["branch_id"], metric, self.when(period, res)[0]))
            return
        ranked = self.ends(res, rows, metric, period, key)
        for i, row in ranked:
            value = self.shown(res, f"{key}/{i}/{metric}", metric)
            self.section.findings.append(f"{self.name(row['branch_id'])}: {self.t['kpi'][metric]} {value}")
        self.missing(res, scope, metric, ranked)

    def cost(self, kind: str, scope: list[str], period: str, metric: str | None) -> None:
        """Waste or labour: the cost and what is behind it. Asked about the share ("waste %"), it starts from that."""
        amount, share = ("waste_cost", "waste_pct") if kind == "waste" else ("labour_cost", "labour_pct")
        call = (
            self.call("get_waste_summary", {"period": period}, scope)
            if kind == "waste"
            else self.staffing(period, scope)
        )
        lead = self.section.lead
        if metric == share:
            res, compare = self.run.batch([call, self.compared(period, scope)])
            shares = self.rows(compare, "branches", scope)
            if len(shares) == 1:
                lead.append(self.moved(compare, *shares[0], share, period))
            elif shares:
                self.most_moved(compare, shares, share, period)
        else:
            (res,) = self.run.batch([call])
        rows = self.rows(res, "branches", scope)
        asked = metric if metric in _ABOUT_AMOUNT and _ABOUT_AMOUNT[metric] == kind else amount
        if len(rows) == 1:
            i, row = rows[0]
            lead.append(self.moved(res, i, row, asked, period))
            if kind == "waste":
                self.section.findings += self.waste_items(res, i, row, "item")
            else:
                other = "overtime_hours" if asked == "labour_cost" else "labour_cost"
                lines = [self.figure(res, i, other), self.staffing_line(res, i)]
                self.section.findings += [line[:1].upper() + line[1:] for line in lines if line]
            return

        def line(i: int, row: dict[str, Any]) -> str:
            parts = [self.waste_line(res, i, row)] if kind == "waste" else [self.labour_line(res, i)]
            if kind == "labour" and (hours := self.staffing_line(res, i)):
                parts.append(hours)
            return f"{self.name(row['branch_id'])}: {self.semicolon.join(parts)}"

        ranked = self.ends(res, rows, asked, period)
        self.section.findings += [line(i, r) for i, r in ranked]
        self.section.tail += [line(i, r) for i, r in rows if (i, r) not in ranked]
        self.missing(res, scope, asked, rows)

    def supplier_prices(self, scope: list[str], period: str) -> None:
        (res,) = self.run.batch([self.call("get_supplier_prices", {"period": period}, scope)])
        prices, (now, _) = self.prices(res, scope, period), self.when(period)
        down = self.said.move == "fall" and not self.said.measures  # "profit fell, show prices": not the prices' fall
        found = [shown for c, shown in prices if (c or 0) * (-1 if down else 1) > 0]
        if found:
            self.section.lead.append(self.say("price_fall" if down else "price_rise", period=now, **found[0]))
        elif any(c is not None for c, _ in prices):
            self.section.lead.append(self.say("no_price_fall" if down else "no_price_rise", period=now))
        self.section.findings += [self.price_line(c, shown) for c, shown in prices]

    def inventory(self, scope: list[str]) -> None:
        (res,) = self.run.batch([self.call("get_inventory_status", {"only_at_risk": True}, scope)])
        rows = self.rows(res, "items", scope)  # the shortest cover first, an unknown one last
        rows.sort(key=lambda ir: float("inf") if ir[1].get("days_of_cover") is None else ir[1]["days_of_cover"])
        for n, (i, row) in enumerate(rows):
            shown = {
                "item": clean_name(str(row.get("name") or row.get("item_id")))[0],
                "branch": self.name(row["branch_id"]),
                "days": self.r.value(res[1], f"items/{i}/days_of_cover"),
            }
            if n == 0 and shown["days"]:
                self.section.lead.append(self.say("runs_out", **shown))
            where = f"{shown['branch']}: " if len(scope) > 1 else ""
            status = self.word("stock", row.get("status"))
            text = self.t["cover" if shown["days"] else "no_cover"].format(**shown)
            self.section.findings.append(f"{where}{text}" + (f" ({status})" if status else ""))

    def food_cost(self, scope: list[str], period: str) -> None:
        compare, supplier, waste = self.run.batch(
            [
                self.compared(period, scope),
                self.call("get_supplier_prices", {"period": period}, scope),
                self.call("get_waste_summary", {"period": period}, scope),
            ]
        )
        rows, metric = self.rows(compare, "branches", scope), "cost_of_sales_pct"
        wrows = {r["branch_id"]: (i, r) for i, r in self.rows(waste, "branches", scope)}

        def behind(b: str) -> list[str]:
            return self.price_rises(supplier, b, period) + ([self.waste_line(waste, *wrows[b])] if b in wrows else [])

        if len(scope) == 1:
            self.section.lead += [self.moved(compare, i, r, metric, period) for i, r in rows]
            self.section.findings += [line[:1].upper() + line[1:] for line in behind(scope[0])]
            return
        found = self.most_moved(compare, rows, metric, period)
        for i, row in found + [ir for ir in rows if ir not in found]:
            line = self.semicolon.join([self.figure(compare, i, metric), *behind(row["branch_id"])])
            self.section.findings.append(f"{self.name(row['branch_id'])}: {line}")
        self.missing(compare, scope, metric, rows)

    def biggest_change_detail(self, scope: list[str], period: str, metric: str, kind: str | None) -> None:
        """The branch whose measure moved most, then its waste, labour or supplier prices, if one is asked for."""
        res, rows = self.measured(metric, scope, period, change=True)
        found = self.most_moved(res, rows, metric, period)
        rest = [ir for ir in rows if ir not in found]
        if found and kind:
            change = moves(rows, metric)
            rest = [(i, r) for i, r in rest if change[r["branch_id"]] is None]  # it could have moved more: it is named
            self.section.tail += [f"{self.name(r['branch_id'])}: {self.figure(res, i, metric)}" for i, r in rest]
            self.dispatch(kind, [found[0][1]["branch_id"]], {}, period)
        else:
            for i, row in found + rest:
                self.section.findings.append(f"{self.name(row['branch_id'])}: {self.figure(res, i, metric)}")
        self.missing(res, scope, metric, rows)

    def conditional(self, scope: list[str], period: str, intent: dict[str, Any]) -> None:
        """Tests every branch asked about. The branches that meet the condition get what the question asks for, the
        others get its "otherwise" if it has one. A branch whose value is unknown gets neither, and that is said."""
        cond = intent["condition"]
        metric, test, share = cond["metric"], cond["test"], cond["metric"].endswith("_pct")
        res, rows = self.measured(metric, scope, period, change=test != "level")
        limit = abs(float(cond["value"])) if test != "level" else float(cond["value"])

        def tested(row: dict[str, Any]) -> float | None:
            """The level, or the size of the rise or the fall as the user says it: "fell more than 10%"."""
            now, was = row.get(metric), row.get(f"{metric}_compare")
            if test == "level":
                return None if now is None else float(now)
            change = row.get(change_field(metric))
            if change is None and now is not None and was is not None and (share or was > 0):
                change = now - was if share else (now / was - 1) * 100  # only to decide: the answer shows both figures
            return None if change is None else float(-change if test == "fall" else change)

        holds, fails, unknown = list[str](), list[str](), list[str]()
        said = {}
        for i, row in rows:
            b, value = row["branch_id"], tested(row)
            path = f"branches/{i}/{metric if test == 'level' else change_field(metric)}"
            text = self.shown(res, path, metric) if test == "level" else None
            text = text or self.r.value(res[1], path, pct=not share, pts=share, sign=True)
            said[b] = f"{self.name(b)} ({self.t['kpi'][metric]} {text or self.versus(res, i, metric)})"
            met = value is not None and (value > limit if cond["op"] == ">" else value < limit)
            (unknown if value is None else holds if met else fails).append(b)

        def about(branches: list[str]) -> str:
            return self.comma.join(said[b] for b in branches)

        other = cond["else"]
        if not (self.said.otherwise or other in set(self.said.topics) - {TOPIC_OF[metric], cond["then"]}):
            other = None  # the form always names one; the question does not
        if holds:
            self.section.lead.append(self.say("cond_true", branches=about(holds)))
            self.dispatch(cond["then"], holds, {**intent, "metric": self.asked(cond["then"], metric)}, period)
        if fails:
            if holds:
                self.sections.append(Section(""))
            self.section.lead.append(self.say("cond_false" if other else "cond_stop", branches=about(fails)))
            if other:
                self.dispatch(other, fails, {**intent, "metric": self.asked(other, metric, True)}, period)
        if unknown:
            words_ = {"branches": self.names(unknown), "metric": self.t["kpi"][metric]}
            (self.section.tail if holds or fails else self.section.lead).append(self.say("unchecked", **words_))
        self.missing(res, scope, metric, rows)

    def asked(self, flow: str, tested: str, otherwise: bool = False) -> str | None:
        """The measure a branch of the condition is about: the one the question names in that part of it."""
        after = self.said.after
        named = after if otherwise else [m for m in self.said.measures if m not in after and m != tested]
        named = [AMOUNT[m] if m in self.said.bare and m in AMOUNT else m for m in named]
        if flow in ("waste", "labour", "food_cost"):
            named = [m for m in [*named, *([tested] if tested in _ABOUT_AMOUNT else [])] if TOPIC_OF[m] == flow]
        elif flow == "profit_drivers":
            named = [m for m in [*named, tested] if m in METRICS and m not in COSTS]
        return named[0] if named and (len(named) == 1 or flow != "kpi") else None

    def note_periods(self, period: str) -> list[str]:
        """Results that cover another period than the one asked for."""
        out = []
        for key, (data, _) in self.run.results.items():
            tool, args = json.loads(key)
            asked = args.get("period") or (period if tool == "get_staffing_plan" else None)
            own = data.get("period") if isinstance(data, dict) else None
            if asked and own and not covers(own, asked, self.today, self.week):
                got, topic = self.when(str(own))[0], self.t["topics"].get(tool, tool)
                out.append(self.t["other_period"].format(topic=topic, got=got, asked=self.when(asked)[0]))
        return list(dict.fromkeys(out))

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
            self.biggest_change_detail(scope, period, metric or "operating_profit", intent.get("detail"))
        elif flow in ("waste", "labour"):
            self.cost(flow, scope, period, metric)
        elif flow == "supplier_prices":
            self.supplier_prices(scope, period)
        elif flow == "inventory":
            self.inventory(scope)
        elif flow == "food_cost":
            self.food_cost(scope, period)
        elif flow == "conditional" and intent.get("condition"):
            self.conditional(scope, period, intent)

    def lines(self, reasons: list[str] | None = None) -> list[str]:
        """The answer's text, topic by topic. A topic that came back with nothing has no lines: its gap is said below
        the answer (compose, and the partial results). `reasons`: the model's, one a finding (EXPLAIN)."""
        out, left = list[str](), list(reasons or [])
        several = sum(bool(s.title) for s in self.sections) > 1
        for s in self.sections:
            if not (s.lead or s.findings or s.tail):
                continue
            if several and s.title:
                out += ["", f"**{s.title}**"]
            elif out:
                out.append("")  # a second part of the same topic
            out += s.lead
            if s.heading and s.findings:
                out.append(s.heading)
            for n, f in enumerate(s.findings, 1):
                out.append(f"{n}. {f}" if len(s.findings) > 1 else f)
                if left and (reason := left.pop(0)):
                    out.append(reason)  # its own line: a label on it ("Inferred:") never covers the figures
            out += s.tail
        return out


# ------------------------------------------------------------------ what the model sees: no figures
_TAG = r"\{\{ev:(\d+)\}\}"
_UNIT = r"(?: ?(?:SAR|ريال|%|pts|hours|نقطة|ساعة|يوم|days(?: of cover)?))?"
_VS = r" (?:vs|مقابل) "
_BEFORE = "(?: (?:" + "|".join(w for t in T.values() for w in [*t["before"].values(), t["range_before"]]) + "))?"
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


def _explanation(
    llm: Any, req: ChatRequest, flows: Workflows, trace: dict[str, Any], raw: list[str], llm_calls: list[dict[str, Any]]
) -> dict[str, Any]:
    """The model's words about the findings (EXPLAIN): a summary, a reason per finding, a next step. It sees directions,
    never figures. Each string passes the product validator alone; one it rejects is dropped and the figures stay."""
    run, lang = flows.run, req.user.language
    context_lines = [model_view(f, run.ledger, lang) for s in flows.sections for f in s.lead]
    seen = [model_view(f, run.ledger, lang) for s in flows.sections for f in s.findings]
    moved = any(w in v for v in seen for w in _DIRECTION["ar" if lang == "ar" else "en"])
    if not (seen and moved and run.left() > 2):  # only changes need explaining; a level answers its question alone
        return {}
    shown = "\n".join([*(f"CONTEXT: {c}" for c in context_lines), "FINDINGS:", *(f"- {v}" for v in seen)])
    trace["model_view"] = shown
    system, limit = explain_prompt(lang_hint(req.message)), max(1.0, run.left() - 1)
    try:
        prose, text = _json_call(llm, system, shown, explain_schema(len(seen)), 600, limit, llm_calls)
    except Exception as exc:  # noqa: BLE001 - the answer stands without prose: every figure is code's
        run.errors.append(type(exc).__name__)
        return {}
    raw.append(text)
    if prose is None:
        trace["bad_replies"] = trace.get("bad_replies", 0) + 1
        return {}

    def own(text: Any) -> str:
        if not text:
            return ""
        args, branches = [a for _, a in run.calls], list(req.user.branch_ids)
        v = verify(str(text), run.ledger, lang=lang, question=req.message, args=args, branch_ids=branches)
        if v.untraced or v.segments_removed or not v.text.strip():
            trace["prose_dropped"] = trace.get("prose_dropped", 0) + 1
            return ""
        return v.text.strip()

    reasons = [own(r) for r in prose.get("reasons") or []]
    return {"summary": own(prose.get("summary")), "reasons": reasons, "next_step": own(prose.get("next_step"))}


NO_PERIOD = {
    "en": "I can't answer for that period yet. I can answer for a day, a week, a month, a quarter, a year or a date"
    " range, for example “1 to 10 December”.",
    "ar": "ما أقدر أجاوب عن هذه الفترة حالياً. أقدر أجاوب عن يوم أو أسبوع أو شهر أو ربع سنة أو سنة أو فترة بين تاريخين،"
    " مثل «من 1 إلى 10 ديسمبر».",
}


def not_theirs(places: list[str], names: dict[str, str], lang: str) -> str:
    """The answer to a question about a place that is not the user's. It names only their own branches, so it neither
    confirms nor denies that another branch exists."""
    cities = [p for p in places if is_city(p)]  # a branch name is not repeated: it is not the user's to see
    own = ", ".join(f"{n} ({b})" for b, n in names.items())
    if lang == "ar":
        where = f"لا يوجد لك فرع في {'، '.join(cities)}." if cities else "لا يوجد من فروعك فرع بهذا الاسم."
        return f"{where} أقدر أجاوب عن فروعك فقط: {own}."
    where = f"You have no branch in {', '.join(cities)}." if cities else "None of your branches has that name."
    return f"{where} I can answer about your branches only: {own}."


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
    names = {b: f.name for b, f in known.branches.items() if f.name and b in user.branch_ids}
    before = earlier(req.history, cities, names)
    said = read(req.message, cities, names)
    dated = resolve_dates(req.message, today) if not said.period else None
    if dated == "?":  # a time no date range can hold (Ramadan, Eid): never another period's figures
        trace.update(outcome="period_not_covered", tool_calls=[], error_codes=[])
        return {"answer": NO_PERIOD[lang], "calls": [], "rounds": [], "trace": trace, "raw": raw,
                "bad_replies": bad, "intent": intent}  # fmt: skip
    if dated:  # a range that is exactly one of the tools' own periods goes by its name
        said.period = next(
            (p for p in PERIODS if span(p, today, user.week_start) == span(dated, today, user.week_start)), dated
        )
        said.dated = True
    own_place = bool(said.branches or said.cities or said.excepted)  # what this message names, before complete()
    said = complete(said, before)
    every = {b: f.name for b, f in facts.facts(user.tenant_id, list(fixtures.ALL)).branches.items() if f.name}
    away = elsewhere(req.message, names, cities, every)
    if away and not own_place:  # the message names only a place that is not theirs
        trace.update(outcome="not_in_scope", tool_calls=[], error_codes=[])
        return {
            "answer": not_theirs(away, names, lang),
            "calls": [],
            "rounds": [],
            "trace": trace,
            "raw": raw,
            "bad_replies": bad,
            "intent": intent,
        }
    intent, changed = settle(intent, said, before, city_of)
    changed |= follow_ups(intent, said)
    if changed:
        trace["words_over_model"] = changed
    period = str(intent.get("period") or "this_month")
    scope = [b for b in intent.get("branches") or [] if b in user.branch_ids] or list(user.branch_ids)

    flows = Workflows(run, user, known, lang, today, said)
    none_left = bool(said.left_out) and not intent.get("branches")  # "all except Jeddah", and every branch is there
    if intent["workflow"] != "unsupported" and not none_left:
        flows.answer(tasks(intent, said), scope, period)
        flows.note_coverage(scope)
    prose = _explanation(llm, req, flows, trace, raw, llm_calls) if EXPLAIN else {}
    lines = [prose["summary"], ""] if prose.get("summary") else []
    lines += flows.lines(prose.get("reasons"))
    if intent["workflow"] == "unsupported":
        lines.append(T[lang]["unsupported"])
    elif none_left:
        lines.append(T[lang]["none_left"])
    if flows.left_out:
        lines += ["", T[lang]["left_out"].format(topics=", ".join(dict.fromkeys(flows.left_out)))]
    if prose.get("next_step"):
        lines += ["", f"{T[lang]['next']} {prose['next_step']}"]
    checked = verify(
        "\n".join(lines),
        run.ledger,
        lang=lang,
        question=req.message,
        args=[a for _, a in run.calls],
        branch_ids=list(user.branch_ids),
        known_dates=context.dates
        | {d.isoformat() for d in span(period, today, user.week_start)},  # code wrote them, from the question
        names=context.names,
    )
    answer = compose(checked, run.ledger, run.outcomes, lang=lang, stale_data=context.stale, data_until=context.until)
    gaps = [
        T[lang]["partial"].format(
            topic=T[lang]["topics"].get(tool, tool), covered=", ".join(covered) or "-", missing=", ".join(missing)
        )
        for tool, covered, missing in {(t, tuple(c), tuple(m)): (t, c, m) for t, c, m in flows.partial}.values()
    ]
    answer = "\n".join([answer, *gaps, *flows.note_periods(period)])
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
        "bad_replies": bad + trace.pop("bad_replies", 0),
        "intent": intent,
        "verification": isinstance(checked, Verification),
    }
