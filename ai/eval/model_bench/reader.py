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
AMOUNT = {"waste_pct": "waste_cost", "labour_pct": "labour_cost"}  # "how is waste?" asks about the cost and its items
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
DETAILS = ["waste", "labour", "supplier_prices"]  # what can be shown for the branch whose measure moved most
_CITIES = {  # the English name a branch record carries -> the Arabic one a question uses
    "riyadh": "رياض", "jeddah": "جده", "makkah": "مكه", "mecca": "مكه", "madinah": "مدينه المنوره", "medina": "مدينه المنوره",
    "dammam": "دمام", "khobar": "خبر", "al khobar": "خبر", "dhahran": "ظهران", "jubail": "جبيل", "taif": "طائف", "tabuk": "تبوك",
    "abha": "ابها", "khamis mushait": "خميس مشيط", "buraidah": "بريده", "hail": "حائل", "yanbu": "ينبع", "najran": "نجران",
    "jazan": "جازان", "al ahsa": "احساء", "hofuf": "هفوف",
}  # fmt: skip
_EXCEPT = r"(?:\b(?:except|excluding|besides|other than|apart from|but not|not counting)\b(?: for)?|(?<!\w)(?:(?:ما ?)?عدا|باستثناء|بدون|غير|الا)(?!\w))"
_ENDS = {  # the end of a ranking; best and worst depend on the measure
    "high": r"\b(?:highest|(?<!at )most|top|biggest|largest|maximum)\b|(?<!\w)(?:ال)?(?:اعلي|اكثر|اكبر)(?!\w| من)",
    "low": r"\b(?:lowest|(?<!at )least|smallest|fewest|minimum|bottom)\b|(?<!\w)(?:ال)?(?:اقل|ادني|اصغر)(?!\w| من)",
    "best": r"\b(?:best|strongest)\b|(?<!\w)(?:ال)?(?:افضل|احسن|اقوي)(?!\w)",
    "worst": r"\b(?:worst|weakest)\b|(?<!\w)(?:ال)?(?:اسوا|اضعف|اردا)(?!\w)",
}
_MOVES = {  # the direction of the change a question is about
    "fall": r"\b(?:fell|fall(?:s|en|ing)?|drop(?:s|ped|ping)?|declin(?:e|ed|es|ing)|decreas(?:e|ed|es|ing)|down|low(?:er)?|lost|shrank|shrunk)\b"
    r"|نزل|نازل|انخفض|انخفاض|منخفض|هبط|هبوط|تراجع|(?<!\w)[وف]?(?:قل|قلت|طاح|طاحت|نقص|نقصت)(?!\w)",
    "rise": r"\b(?:rose|ris(?:e|es|en|ing)|increas(?:e|ed|es|ing)|gr[eo]w(?:s|n|ing|th)?|up|high(?:er)?|jump(?:s|ed)?|improv(?:e|ed|es|ing)|climb(?:s|ed)?)\b"
    r"|زاد|ازداد|زياده|ارتفع|ارتفاع|مرتفع|(?<!\w)[وف]?(?:طلع|طلعت|صعد|صعدت|عالي|عاليه|غلي|غليت|تحسن|تحسنت)(?!\w)",
}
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
    end: str | None = None  # the end of a ranking it asks for: a key of _ENDS
    move: str | None = None  # the change it asks about: fall or rise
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
    ends = [name for name, pattern in _ENDS.items() if re.search(pattern, text)]
    turns = [name for name, pattern in _MOVES.items() if re.search(pattern, text)]
    out = Reading(
        measures=list(dict.fromkeys(name for _, name in sorted(found))),
        bare=plain,
        topics=list(dict.fromkeys(name for _, name in sorted(topics))),
        period=periods[0] if len(periods) == 1 and periods[0] != "?" else None,
        group=bool(_GROUP.search(text)),
        condition=bool(_CONDITION.search(text)),
        end=ends[0] if len(ends) == 1 else None,
        move=turns[0] if len(turns) == 1 else None,
        leans=bool(_CONNECTIVE.match(text)) or len(text.split()) <= 4,
    )
    for city in cities:
        named = _city_pattern(city)
        if re.search(_EXCEPT + _FILLER + named, text):
            out.left_out.append(city)
        elif re.search(named, text):
            out.cities.append(city)
    return out


def complete(said: Reading, before: Reading) -> Reading:
    """A question that leans on the one before it takes from it what it does not say itself."""
    if not said.leans:
        return said
    if not said.measures:
        said.measures, said.bare = before.measures, before.bare
    said.period, said.end, said.move = said.period or before.period, said.end or before.end, said.move or before.move
    return said


def earlier(history: list[dict[str, Any]], cities: list[str]) -> Reading:
    """The reading of the user's previous question, itself completed by the ones it leans on."""
    before = Reading()
    for message in (str(m.get("content", "")) for m in history if m.get("role") == "user"):
        before = complete(read(message, cities), before)
    return before


def settle(
    intent: dict[str, Any], said: Reading, before: Reading, city_of: dict[str, str]
) -> tuple[dict[str, Any], dict[str, Any]]:
    """The model's form with the words' reading over it, and what that changed: field -> [the model's, the words']. `said`
    is complete()d; `before` is the reading of the user's previous question. `city_of`: the user's branches."""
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
    measures = said.measures
    if len(measures) == 1:
        if form.get("workflow") == "conditional" and form.get("condition"):
            if form["condition"].get("metric") != measures[0]:
                changed["condition.metric"] = [form["condition"].get("metric"), measures[0]]
                form["condition"] = {**form["condition"], "metric": measures[0]}
        else:
            put("metric", measures[0])
    if form.get("workflow") in ("kpi", "profit_drivers", "waste", "labour") and form.get("metric") in said.bare:
        put("workflow", TOPIC_OF[form["metric"]])  # the cost, its change and what is behind it, not one percentage
        put("metric", AMOUNT[form["metric"]])
    if form.get("workflow") == "biggest_change_detail" and not form.get("detail"):
        about = [t for t in said.topics if t in DETAILS and t != TOPIC_OF[form.get("metric") or "operating_profit"]]
        if about:  # "... then show its waste": of the branch found, not of all of them
            put("detail", about[0])
    if said.period:
        put("period", said.period)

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
