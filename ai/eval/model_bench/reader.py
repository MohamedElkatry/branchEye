# ruff: noqa: E501  (word lists read better on one line)
"""What the words of a question state plainly: the measure, the city, the period, a condition. The Hybrid's model fills a
form (hybrid.py); where the words are clear they decide, and where they are not the model's reading stands. Every
difference between the two is kept in the turn's trace.

Why: on the 195 bench runs the model read "sales" as profit and left the city out, while the words were plain."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from agent.router import METRICS, periods_named
from agent.words import normalize

# Patterns read normalize()d text. The first pattern that matches takes its words: "food cost" is not "cost" again below.
_MEASURES: list[tuple[str, str]] = [
    (
        "waste_pct",
        r"\bwaste (?:cost )?(?:%|pct\b|percent(?:age)?\b|share\b|ratio\b|rate\b)|(?:نسبه|معدل) (?:تكلفه )?(?:ال)?هدر",
    ),
    (
        "labour_pct",
        r"\blabou?r (?:cost )?(?:%|pct\b|percent(?:age)?\b|share\b|ratio\b|rate\b)|(?:نسبه|معدل) (?:تكلفه )?(?:ال)?عماله",
    ),
    ("waste_cost", r"\bwaste costs?\b|\bcosts? of (?:the |our |my )?waste\b|(?:تكلفه|كلفه|قيمه|خساره) (?:ال)?هدر"),
    ("labour_cost", r"\b(?:labou?r|staff|staffing|payroll) (?:costs?|bill)\b|(?:تكلفه|كلفه) (?:ال)?(?:عماله|موظفين)"),
    ("overtime_hours", r"\bover ?time\b|اوفر ?تايم|(?:عمل|ساعات|وقت|دوام) (?:ال)?اضافيه?"),
    ("cost_of_sales_pct", METRICS["cost_of_sales_pct"] + r"|(?:تكلفه|كلفه) (?:ال)?(?:اكل|طعام|مبيعات)|فود كوست"),
    ("operating_margin_pct", r"\b(?:profit |operating )?margins?\b|هامش(?: (?:ال)?(?:ربح|ارباح))?"),
    ("operating_profit", METRICS["operating_profit"]),
    ("net_sales", METRICS["net_sales"] + r"|(?:ال)?ايراد(?:ات)?"),
    ("waste_pct", r"\bwast(?:e|ed|age|ing)\b|هدر"),
    ("labour_pct", METRICS["labour_pct"]),
]
_BARE = 2  # the last two: the topic's bare word, read as the share when branches are ranked by it
# What a measure is about, and the topics that are not measures
TOPIC_OF = {
    "net_sales": "sales", "operating_profit": "profit", "operating_margin_pct": "margin", "cost_of_sales_pct": "food_cost",
    "waste_pct": "waste", "waste_cost": "waste", "labour_pct": "labour", "labour_cost": "labour", "overtime_hours": "labour",
}  # fmt: skip
_TOPICS = {
    "labour": r"\bstaff(?:ing)?\b|\bshifts?\b|موظف|ورديات|شفتات",
    "supplier_prices": r"\bsuppliers?\b|\bvendors?\b|مورد",
    "inventory": r"\bstock\b|\binventory\b|\brun(?:s|ning)? out\b|\bstock-?outs?\b|مخزون|نواقص",
}
_CITIES = {  # the English name a branch record carries -> the Arabic one a question uses
    "riyadh": "رياض", "jeddah": "جده", "makkah": "مكه", "mecca": "مكه", "madinah": "مدينه المنوره", "medina": "مدينه المنوره",
    "dammam": "دمام", "khobar": "خبر", "al khobar": "خبر", "dhahran": "ظهران", "jubail": "جبيل", "taif": "طائف", "tabuk": "تبوك",
    "abha": "ابها", "khamis mushait": "خميس مشيط", "buraidah": "بريده", "hail": "حائل", "yanbu": "ينبع", "najran": "نجران",
    "jazan": "جازان", "al ahsa": "احساء", "hofuf": "هفوف",
}  # fmt: skip
_EXCEPT = r"(?:\b(?:except|excluding|besides|other than|apart from|but not|not counting)\b(?: for)?|(?<!\w)(?:(?:ما ?)?عدا|باستثناء|بدون|غير|الا)(?!\w))"
_FILLER = r"(?:\s+(?:in|the|my|our|all|branch(?:es)?|في|فرع|فروع|فرعي|فروعي|مدينه|حق))*\s+"
_GROUP = re.compile(
    r"\bbranches\b|\bwhich\b|فروع|(?<!\w)(?:اي|وش|ايش|انهي) فرع"
)  # the city's branches, not one of them
_CONDITION = re.compile(
    r"\b(?:if|unless|in case|provided|as long as)\b|(?<!\w)[وف]?(?:اذا|لو(?! سمحت)|في حال|بشرط|ان كان(?:ت)?)(?!\w)"
)
_CONNECTIVE = re.compile(
    r"\W*(?:(?:and|so|then|also|ok|okay|what about|how about|same)\b"
    r"|(?:طيب|طب|تمام|اوكي|ماذا عن|وش عن|ايش عن|كمان|نفس)(?!\w)|و(?:ال|في|ب|ل|عن|ماذا|كم|كيف|هل|قارن|فرع|فروع|جده|مكه))"
)


@dataclass
class Reading:
    measures: list[str] = field(default_factory=list)  # as in hybrid.MEASURES, in the order of the question
    bare: set[str] = field(default_factory=set)  # measures named by their topic alone: "waste", not "waste %"
    topics: list[str] = field(default_factory=list)  # values of TOPIC_OF and keys of _TOPICS, in the same order
    period: str | None = None  # the one period named, in the tools' format
    cities: list[str] = field(default_factory=list)
    left_out: list[str] = field(default_factory=list)  # "all branches except Jeddah"
    group: bool = False  # the city's branches as a group: "my Riyadh branches", «أي فرع بالرياض»
    condition: bool = False
    leans: bool = False  # it leans on the question before it: "and Jeddah?"


def _city_pattern(city: str) -> str:
    english, arabic = re.escape(normalize(city)), _CITIES.get(normalize(city))
    if not arabic:
        return rf"(?<!\w){english}(?!\w)"
    return rf"(?<!\w)(?:{english}|[وف]?(?:لل|[بك]?ال|[بلك])?{arabic})(?!\w)"


def read(message: str, cities: list[str]) -> Reading:
    """What the words of one message state."""
    text = normalize(message)
    found: list[tuple[int, str]] = []
    rest, plain = text, set[str]()
    for n, (name, pattern) in enumerate(_MEASURES):
        for m in re.finditer(pattern, rest):
            if n >= len(_MEASURES) - _BARE and name not in {found_name for _, found_name in found}:
                plain.add(name)
            found.append((m.start(), name))
            rest = rest[: m.start()] + "\x00" * (m.end() - m.start()) + rest[m.end() :]
    topics = [(at, TOPIC_OF[name]) for at, name in found]
    topics += [(m.start(), name) for name, pattern in _TOPICS.items() for m in re.finditer(pattern, text)]
    periods = list(dict.fromkeys(periods_named(message)))
    out = Reading(
        measures=list(dict.fromkeys(name for _, name in sorted(found))),
        bare=plain,
        topics=list(dict.fromkeys(name for _, name in sorted(topics))),
        period=periods[0] if len(periods) == 1 and periods[0] != "?" else None,
        group=bool(_GROUP.search(text)),
        condition=bool(_CONDITION.search(text)),
        leans=bool(_CONNECTIVE.match(text)) or len(text.split()) <= 4,
    )
    for city in cities:
        named = _city_pattern(city)
        if re.search(_EXCEPT + _FILLER + named, text):
            out.left_out.append(city)
        elif re.search(named, text):
            out.cities.append(city)
    return out


def earlier(history: list[dict[str, Any]], cities: list[str]) -> Reading:
    """The reading of the user's previous question, itself completed by the ones it leans on."""
    before = Reading()
    for message in (str(m.get("content", "")) for m in history if m.get("role") == "user"):
        now = read(message, cities)
        if now.leans:
            now.measures, now.period = now.measures or before.measures, now.period or before.period
        before = now
    return before


def settle(
    intent: dict[str, Any], said: Reading, before: Reading, city_of: dict[str, str]
) -> tuple[dict[str, Any], dict[str, Any]]:
    """The model's form with the words' reading over it, and what that changed: field -> [the model's, the words']. `before`
    is the reading of the user's previous question, for one that leans on it. `city_of`: the user's branches."""
    form, changed = dict(intent), dict[str, Any]()

    def put(name: str, value: Any) -> None:
        if form.get(name) != value:
            changed[name] = [form.get(name), value]
            form[name] = value

    if form.get("workflow") == "conditional" and not form.get("condition"):
        put("workflow", "unsupported")
    if form.get("workflow") == "conditional" and not said.condition and not (said.leans and before.condition):
        # a condition nobody set: its first branch is what the model took the question to ask for
        put("workflow", (form.get("condition") or {}).get("then", "unsupported"))
    measures = said.measures or (before.measures if said.leans else [])
    if len(measures) == 1:
        if form.get("workflow") == "conditional" and form.get("condition"):
            if form["condition"].get("metric") != measures[0]:
                changed["condition.metric"] = [form["condition"].get("metric"), measures[0]]
                form["condition"] = {**form["condition"], "metric": measures[0]}
        else:
            put("metric", measures[0])
    if form.get("workflow") == "kpi" and form.get("metric") in said.bare:
        put("workflow", TOPIC_OF[form["metric"]])  # the cost, its change and what is behind it, not one percentage
    if period := said.period or (before.period if said.leans else None):
        put("period", period)

    named = [b for b in form.get("branches") or [] if b in city_of]
    here = [b for b, c in city_of.items() if c in (said.cities or city_of.values()) and c not in said.left_out]
    if said.left_out:
        if not named or not set(named) <= set(
            here
        ):  # else the model left out what the words do, and maybe a branch too
            put("branches", here)
    elif said.cities:
        if not named or (said.group and set(named) < set(here)):
            put("branches", here)
    elif not named and form.get("city"):
        put("branches", [b for b, c in city_of.items() if c == form["city"]])
    return form, changed
