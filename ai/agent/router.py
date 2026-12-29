"""The router: code decides how much work a question gets (ADR-0003; plan §5.1). No LLM routes, delegates or authorizes.

  R  refused without a model: every branch named is outside the user's scope, or no tool for the topic is allowed
  S  one intent, everything resolved: code makes the one tool call, the model only phrases the answer
  M  the single agent: with one domain's tools when the domain is clear, with every tool when it is not
  L  the question spans domains: the orchestrator and its specialists (agent/orchestrator.py)

It reads words, so it can be wrong. Every doubt goes to M with all tools, which is the path without a router; R and S
are used only when nothing is left to guess. Scope and permissions are still enforced by the Tool Gateway and .NET.
"""

from __future__ import annotations

import calendar
import re
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from agent.actions import DRAFT, asks_for_draft
from agent.context import TenantFacts, safe_page
from agent.tools.catalog import FORECAST_HORIZON_DAYS
from agent.words import normalize
from contracts.tools import ChatRequest

DOMAIN_TOOLS: dict[str, frozenset[str]] = {
    "analytics": frozenset(
        {
            "get_kpis",
            "compare_periods",
            "get_branch_ranking",
            "get_sales_breakdown",
            "get_insights",
            "get_alerts",
            "get_root_causes",
            "get_product_matrix",
            "get_supplier_prices",
            "investigate",
        }
    ),
    "forecast": frozenset({"get_forecast", "get_calendar_context"}),
    "operations": frozenset(
        {"create_purchase_request_draft", "get_inventory_status", "get_waste_summary", "get_staffing_plan"}
    ),
}


@dataclass
class Route:
    tier: str
    reason: str
    domains: list[str] = field(default_factory=list)
    tools: frozenset[str] | None = None  # None: every tool the user has
    tool: str = ""  # tier S: the call code makes
    args: dict[str, Any] = field(default_factory=dict)
    refusal: str = ""  # tier R: "scope" | "access"
    limitations: list[str] = field(default_factory=list)  # asked for, and nothing can answer it yet


# ---------------------------------------------------------------- words, after normalize()
METRICS = {
    "operating_margin_pct": r"margin|هامش",
    "operating_profit": r"\bprofits?\b|(?<!هامش )(?:ال)?(?:ربح|ارباح)",
    "cost_of_sales_pct": r"cost of sales|cogs|food cost|تكلفه المبيعات",
    "waste_pct": r"\bwaste\b|هدر",
    "labour_pct": r"\blabou?r\b|عماله",
    "net_sales": r"(?<!cost of )\b(?:net )?sales\b|\brevenue\b|\bsell\b|\bsold\b|(?<!تكلفه )(?:ال)?مبيعات",
}
_OTHER_KPI = re.compile(r"\borders\b|order value|\baov\b|\bkpis?\b|كا?م طلب|طلبات|قيمه الطلب|مؤشرات")
_PRODUCT = re.compile(r"\bproducts?\b|\bmenu\b|\bcategor|منتج|اصناف|المنيو")
_BREAKDOWN = re.compile(r"\bdelivery\b|\bchannels?\b|\bin-store\b|\bhourly\b|\bweekdays?\b|توصيل|قناه|قنوات")
_INSIGHT = re.compile(r"\binsights?\b|\bunusual\b|\banomal|ملاحظات|غير طبيعي")
_RANK = re.compile(r"\brank\b|\bhighest\b|\blowest\b|\bbest\b|\bworst\b|رتب|ترتيب|اعلي|اقل فرع|افضل فرع|اسوا")
_COMPARE = re.compile(
    r"\bcompar|\bversus\b|\bvs\b|\bchanged?\b|\bgrow|\bgrew\b|month before|week before|قارن|مقارن|اللي قبل"
)
_WHY = re.compile(
    r"\bwhy\b|\breasons?\b|\bcause|\bdrop|\bfell\b|\bfall\b|\bdeclin|ليش|ليه|لماذا|سبب|اسباب|نزل|انخفض|قلت"
)
_FORECAST = re.compile(r"forecast|predict|projection|توقع")
_FUTURE = re.compile(
    r"\btomorrow\b|\bnext (?:\d+ )?(?:days?|weeks?|months?)\b|\bcoming (?:days?|weeks?)\b|بكره|بكرا|غدا"
    r"|(?:الاسبوع|الشهر|الايام) (?:اللي )?(?:الجاي|الجايه|القادم|القادمه|جاي|جايه)"
)
_CALENDAR = re.compile(r"\bramadan\b|\beid\b|\bholidays?\b|\bhijri\b|رمضان|العيد|عيد الفطر|عيد الاضحي|اجاز|هجري")
_STAFF = re.compile(r"\bstaff|\bemployees?\b|\bshifts?\b|موظف|ورديات")
_ADVICE = re.compile(
    r"(?:what|how much|how many|which)\b[^.?!]{0,40}\b(?:should|do|must) (?:i|we)\b[^.?!]{0,30}\b(?:re)?order\b"
    r"|\b(?:should|need to) (?:re)?order\b|\breorder\b"
    r"|(?:اطلب|نطلب) (?:ايه|كام|كم|شو|وش|ماذا)|(?:وش|ايش|ايه|ماذا|كم|كام) (?:اطلب|نطلب)"
)

# ---------------------------------------------------------------- time
MONTHS = {
    name: i
    for i, names in enumerate(
        ["january jan يناير", "february feb فبراير", "march mar مارس", "april apr ابريل", "may مايو", "june jun يونيو",
         "july jul يوليو", "august aug اغسطس", "september sep سبتمبر", "october oct اكتوبر", "november nov نوفمبر",
         "december dec ديسمبر"], start=1)
    for name in names.split()
}  # fmt: skip
_MONTH_YEAR = re.compile(rf"(?<!\w)({'|'.join(sorted(MONTHS, key=len, reverse=True))}),?\s+(20\d\d)(?!\d)")
_DAY_BEFORE_MONTH = re.compile(r"\d(?:st|nd|rd|th)?\s+(?:of\s+)?$")
_LAST, _THIS = r"(?:اللي )?(?:فات|راح|الماضي|الفايت|السابق|المنصرم)", r"(?:ده|هذا|الحالي)"
_RELATIVE = {
    "last_month": re.compile(rf"\blast month\b|الشهر {_LAST}"),
    "this_month": re.compile(rf"\bthis month\b|الشهر {_THIS}|(?:هذا ال|هال)شهر"),
    "last_week": re.compile(rf"\blast week\b|الاسبوع {_LAST}"),
    "this_week": re.compile(rf"\bthis week\b|الاسبوع {_THIS}|(?:هذا ال|هال)اسبوع"),
    "today": re.compile(r"\btoday\b|اليوم|النهارده"),
}
_TIME_WORD = re.compile(
    r"\b(?:last|past|this|since|yesterday|today|days?|weeks?|months?|quarters?|years?|daily|20\d\d|q[1-4]|january|february"
    r"|march|april|june|july|august|september|october|november|december)\b|يوم|امس|امبارح|اسبوع|شهر|سنه|عام|ربع"
)
_NEXT_N = re.compile(r"\bnext (\d{1,3}) (day|week)s?\b")


def _periods(text: str) -> list[str]:
    """Every period named, in the tools' format; "?" for one they can't express (a single day of a month)."""
    found = [name for name, pattern in _RELATIVE.items() if pattern.search(text)]
    for m in _MONTH_YEAR.finditer(text):
        if _DAY_BEFORE_MONTH.search(text[: m.start()]):
            found.append("?")
            continue
        month, year = MONTHS[m[1]], int(m[2])
        found.append(f"{year}-{month:02d}-01..{year}-{month:02d}-{calendar.monthrange(year, month)[1]:02d}")
    return found


def periods_named(message: str) -> list[str]:
    """Every period the message names, in the tools' format; "?" for one they cannot express."""
    return _periods(normalize(message))


# ---------------------------------------------------------------- branches
_NUMBERED = re.compile(
    r"(?:\bbranch(?:es)?|فرع|فروع|فرعين|فرعان)\s*(?:رقم\s*)?#?\s*(\d+(?:\s*(?:,|&|and|or|و)\s*\d+)*)(?![\d%])"
)
_ONE_BRANCH = re.compile(r"\b(?:this|my|the|that) branch\b|(?<!كل )(?:ال)?فرع(?!\s*\d)|\bbranch(?!\s*#?\d)\b")


@dataclass
class _Branches:
    mine: list[str]
    outside: list[str]
    unresolved: bool  # one branch is meant and not known which


def _branches(text: str, req: ChatRequest, facts: TenantFacts) -> _Branches:
    scope = list(req.user.branch_ids)
    names = {b: normalize(f.name) for b, f in facts.branches.items() if f.name and b in scope}
    mine = [b for b, name in names.items() if len(name) > 3 and re.search(rf"(?<!\w){re.escape(name)}(?!\w)", text)]
    outside: list[str] = []
    for m in _NUMBERED.finditer(text):
        for number in re.findall(r"\d+", m[1]):
            if number in scope:
                mine.append(number)
            elif not re.fullmatch(r"20\d\d", number):
                outside.append(number)
    mine = list(dict.fromkeys(mine))
    # a number proves a branch is not the user's only where branches go by number and no name holds it ("Olaya 7")
    if not all(b.isdigit() for b in scope):
        outside_known: list[str] = []
    else:
        outside_known = [n for n in outside if not any(re.search(rf"(?<!\d){n}(?!\d)", x) for x in names.values())]
    unresolved = bool(outside) and not outside_known
    if not mine and not outside and _ONE_BRANCH.search(text) and len(scope) > 1:
        page = safe_page(req).get("branch_id")
        if page:
            mine = [page]
        else:
            unresolved = True
    return _Branches(mine, outside_known, unresolved)


def branches_named(req: ChatRequest, facts: TenantFacts) -> _Branches:
    """The branches the message names: the user's own (`mine`) and numbered ones that are not (`outside`)."""
    return _branches(normalize(req.message), req, facts)


def _direct(
    text: str, req: ChatRequest, domain: str, metrics: list[str], branches: _Branches, tools: frozenset[str]
) -> tuple[str, dict[str, Any]] | None:
    """The one tool call that answers the question, or None when anything is left to guess."""
    if branches.unresolved or branches.outside or _needs_history(text):
        return None
    args: dict[str, Any] = {"branch_id": branches.mine[0]} if len(branches.mine) == 1 else {}
    if domain == "forecast":
        if _CALENDAR.search(text) or not _FORECAST.search(text) or _periods(text):
            return None
        orders, aov = re.search(r"\borders\b|طلبات", text), re.search(r"\baov\b|order value|قيمه الطلب", text)
        args["target"] = "aov" if aov else "orders" if orders else "net_sales"
        if n := _NEXT_N.search(text):
            args["horizon_days"] = min(max(int(n[1]) * (7 if n[2] == "week" else 1), 1), FORECAST_HORIZON_DAYS)
        elif re.search(r"\bnext week\b|الاسبوع (?:اللي )?(?:الجاي|جاي|القادم)", text):
            args["horizon_days"] = 7
        return ("get_forecast", args) if "get_forecast" in tools else None
    if domain != "analytics" or _WHY.search(text) or _COMPARE.search(text) or _BREAKDOWN.search(text):
        return None
    if _PRODUCT.search(text) or _STAFF.search(text):
        return None
    asks_kpi = bool(metrics or _OTHER_KPI.search(text))
    if _INSIGHT.search(text):
        return ("get_insights", args) if not asks_kpi and "get_insights" in tools else None
    periods = _periods(text)
    if not periods and not _TIME_WORD.search(text) and safe_page(req).get("period"):
        periods = [safe_page(req)["period"]]
    if len(periods) != 1 or periods[0] == "?":
        return None
    if _RANK.search(text):
        if len(metrics) != 1 or branches.mine or "get_branch_ranking" not in tools:
            return None
        return "get_branch_ranking", {"metric": metrics[0], "period": periods[0]}
    return ("get_kpis", {"period": periods[0], **args}) if asks_kpi and "get_kpis" in tools else None


def _needs_history(text: str) -> bool:
    """The question leans on an earlier turn ("and the other one?"): the model needs the conversation to resolve it."""
    return (
        re.search(r"\b(?:again|before that|previous|the same|the other|those|as well)\b|السابق|نفس|الثاني|التاني", text)
        is not None
    )


def route(
    req: ChatRequest, facts: TenantFacts, available: frozenset[str], enabled: frozenset[str], today: date
) -> Route:
    """`available`: tools this user may call; `enabled`: tools with a backend, whatever the user's role."""
    text = normalize(req.message)
    branches = _branches(text, req, facts)
    if branches.outside and not branches.mine:
        return Route("R", "every branch named is outside the user's scope", refusal="scope")

    metrics = [name for name, words in METRICS.items() if re.search(words, text)]
    calendar_asked = bool(_CALENDAR.search(text)) and "get_calendar_context" in available
    ahead = bool(_FORECAST.search(text) or (_FUTURE.search(text) and not _STAFF.search(text)))
    analysis = any(p.search(text) for p in (_WHY, _COMPARE, _RANK, _INSIGHT, _BREAKDOWN))
    # a single day ("?") or a month still to come next to "forecast" is the forecast's own date
    past = (
        [p for p in _periods(text) if p not in ("today", "?") and not (p[:1] == "2" and p[:10] > today.isoformat())]
        if ahead
        else []
    )
    kpi = bool(metrics or _OTHER_KPI.search(text))
    explicit = asks_for_draft(req.message)

    wanted = []
    if analysis or (kpi and not ahead) or (ahead and past):  # "sales" next to "forecast" is the forecast's subject
        wanted.append("analytics")
    if ahead or calendar_asked:
        wanted.append("forecast")
    if explicit:
        wanted.append("operations")
        if not analysis and not ahead and not _periods(text):  # "a purchase request for the sales team": one intent
            wanted = ["operations"]
    limitations = ["order_quantities"] if wanted and _ADVICE.search(text) and not explicit else []

    def needed(domain: str) -> frozenset[str]:  # a calendar is no answer to someone asking for a forecast
        return (
            DOMAIN_TOOLS[domain] - {"get_calendar_context"} if domain == "forecast" and ahead else DOMAIN_TOOLS[domain]
        )

    able = [d for d in wanted if needed(d) & available]
    if wanted and not able and all(needed(d) & enabled for d in wanted):
        return Route("R", "no tool for this topic is allowed for the user's role", wanted, refusal="access")
    if not able or len(able) < len(wanted):
        return Route("M", "unclear topic" if not wanted else "part of the topic has no tool", limitations=limitations)
    allowed = frozenset().union(*(DOMAIN_TOOLS[d] for d in able)) & available
    if not explicit:
        allowed -= {DRAFT}
    if len(able) > 1:
        return Route("L", "spans domains", able, allowed, limitations=limitations)
    direct = None if limitations else _direct(text, req, able[0], metrics, branches, allowed)
    if direct:
        return Route("S", "one resolved intent", able, frozenset({direct[0]}), *direct)
    if _PRODUCT.search(text) or _STAFF.search(text):  # another topic is in there too
        return Route("M", "one domain and an unclear topic", able, limitations=limitations)
    return Route("M", "one domain", able, allowed, limitations=limitations)
