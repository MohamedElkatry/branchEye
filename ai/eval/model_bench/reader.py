# ruff: noqa: E501  (word lists read better on one line)
"""What the words of a question state plainly: the measure, the city, the period, a condition. The Hybrid's model fills a
form (hybrid.py); where the words are clear they decide, and where they are not the model's reading stands. Every
difference between the two is kept in the turn's trace.

Why: on the 195 bench runs the model read "sales" as profit and left the city out, while the words were plain."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from agent.router import MONTHS, METRICS, periods_named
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
_CHANGES = {  # words that say a figure changed
    "fall": r"\b(?:fell|fall(?:s|en|ing)?|drop(?:s|ped|ping)?|declin(?:e|ed|es|ing)|decreas(?:e|ed|es|ing)|lost|shrank|shrunk)\b"
    r"|نزل|نازل|انخفض|انخفاض|[يت]نخفض|هبط|هبوط|تراجع|(?<!\w)[وف]?(?:قل|قلت|طاح|طاحت|نقص|نقصت)(?!\w)",
    "rise": r"\b(?:rose|ris(?:e|es|en|ing)|increas(?:e|ed|es|ing)|gr[eo]w(?:s|n|ing|th)?|jump(?:s|ed)?|climb(?:s|ed)?)\b"
    r"|زاد|ازداد|زياده|(?<!\w)[يت]زيد(?!\w)|ارتفع|ارتفاع|[يت]رتفع|(?<!\w)[وف]?(?:صعد|صعدت|غلي|غليت)(?!\w)",
}
_MOVES = {  # the direction of the change a question is about; the added words can also be about a level
    "fall": _CHANGES["fall"] + r"|\b(?:down|low(?:er)?)\b|منخفض",
    "rise": _CHANGES["rise"]
    + r"|\b(?:up|high(?:er)?|improv(?:e|ed|es|ing))\b|مرتفع|(?<!\w)[وف]?(?:طلع|طلعت|عالي|عاليه|تحسن|تحسنت)(?!\w)",
}
_LEVEL = r"to|below|above|under|over|عن|الي|فوق|تحت|لاقل|لاكثر"  # "fell below 90%" is about where it ended
# the rest of the verb, then a few words of its own clause
_BETWEEN = r"(?:\w*\s+(?!(?:{stop}|and|or|is|are|show|و\w*|اعرض)\b)){{1,6}}?"
_SIZE = r"(?P<than>(?:by\s+)?(?:more|less|at least)(?:\s+than)?|by|ب?(?:اكثر|اقل) من|بنسبه|بمقدار)?\s*ب?"
_BY = {  # the change a condition is about, with its size: "fell by more than 10%", "rose 2 points"
    way: re.compile(
        rf"(?:{verb}){_BETWEEN.format(stop=_LEVEL)}{_SIZE}\d[\d.]*\s*(?:[%٪]|per ?cent\b|بالمئه|بالمائه|بالميه)"
        rf"|(?:{verb}){_BETWEEN.format(stop='to')}{_SIZE.replace('than>', 'points>')}(?:[\w.]+\s+)?(?:points?\b|pts\b|نقطه|نقطتين|نقاط)"
    )
    for way, verb in _CHANGES.items()
}
_NOT = re.compile(  # the size is a ceiling, or the change did not happen: left to the model
    r"\b(?:not|no (?:more|less)|at most|up to|or less)\b|n't\b|او اقل|علي الاكثر|(?<!\w)[وف]?(?:لم|ما|مو|مش|لا)(?!\w)"
)
_PERCENT = re.compile(r"[%٪]|\b(?:per ?cent|percentage|pct)\b|نسبه|(?:بال|في ال)(?:مئه|مائه|ميه)(?!\w)")
_TIME = re.compile(  # any word for a time, whole words: «عام» (year) is in «طعام» (food)
    rf"\b(?:today|yesterday|days?|weeks?|months?|quarters?|years?|20\d\d|{'|'.join(m for m in MONTHS if m != 'may')})\b"
    r"|(?<!\w)[وف]?(?:لل|[بك]?ال|هال|[بلك])?(?:يوم|امس|امبارح|البارح|اسبوع|شهر|سنه|عام|ربع|ايام|اسابيع|شهور|اشهر)(?:ين)?(?!\w)"
)
_AGO = r"(?:اللي )?(?:فات|راح|الماضي|الفايت|السابق)"
_BASELINE = re.compile(  # "down versus last month" asks about this month; the other one is what it is compared with
    r"\b(?:versus|vs\.?|against|than|compared (?:to|with)|compare\b[^.?!]{0,60} (?:to|with)) (?:the )?last (?:week|month)\b"
    rf"|(?:مقابل |مقارنه (?:ب|مع |ل)|(?<!\w)(?:و|ن)?قارن[^.?!]{{0,60}} (?:ب|مع )|(?:{_CHANGES['fall']}|{_CHANGES['rise']}|اكثر|اقل|اعلي)\w*(?: \w+){{0,3}}? عن )"
    rf"(?:ال)?(?:شهر|اسبوع) {_AGO}"
)
_REST = re.compile(r"\b(?:others?|rest)\b|باقي|بقيه|الثاني(?:ه|ين)|الاخري")
_CLAUSE_END = re.compile(r"[,.](?!\d)|[;؛?:\n]")
_FILLER = r"(?:\s+(?:in|the|my|our|all|branch(?:es)?|في|فرع|فروع|فرعي|فروعي|مدينه|حق))*\s+"
_CHANGE = "|".join(_CHANGES.values())
_MOST_MOVED = re.compile(  # "fell the most", "the biggest drop": ranked by the change, not by the figure
    rf"(?:{_ENDS['high']})(?:\s+\w+){{0,2}}\s+(?:{_CHANGE})|(?:{_CHANGE})\w*(?:\s+(?!and\b|و)\w+){{0,4}}\s+(?:{_ENDS['high']})"
)
_GROUP = re.compile(
    r"\bbranches\b|\bwhich\b|فروع|(?<!\w)(?:اي|وش|ايش|انهي) فرع"
)  # the city's branches, not one of them
_CONDITION = re.compile(
    r"\b(?:if|unless|in case|provided|as long as)\b|(?<!\w)[وف]?(?:اذا|لو(?! سمحت)|في حال|بشرط|ان كان(?:ت)?)(?!\w)"
)
_OTHERWISE = re.compile(
    r"\b(?:otherwise|if not)\b|(?<!thing )(?<!what )(?<!who )(?<!one )\belse\b"
    r"|(?<!\w)(?:والا|(?:[وب]?خلاف|غير) (?:ذلك|كده|كدا|كذا|كذه|هيك)|و?(?:اذا|لو|ان) (?:لا|لم|ما|مو|مش))(?!\w)"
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
    dated: bool = False  # it names a time, also one the tools' format has no word for: "yesterday"
    cities: list[str] = field(default_factory=list)
    left_out: list[str] = field(default_factory=list)  # "all branches except Jeddah"
    excepted: bool = False  # it leaves something out, maybe a branch by its name
    percent: bool = False  # a percent sign that no measure above took: "labour over 25%"
    branches: list[str] = field(default_factory=list)  # the branches it names, when it names nothing beside them
    group: bool = False  # the city's branches as a group: "my Riyadh branches", «أي فرع بالرياض»
    condition: bool = False
    otherwise: bool = False  # it says what to do when the condition is not met
    tested: str | None = None  # the measure the condition is about
    test: str | None = None  # the condition is about a change: fall or rise
    op: str | None = None  # and whether by more or by less than its size
    after: list[str] = field(default_factory=list)  # measures named after its "otherwise"
    follow: tuple[list[str], list[str]] = field(default_factory=lambda: ([], []))  # topics: if met, otherwise
    end: str | None = None  # the end of a ranking it asks for: a key of _ENDS
    move: str | None = None  # the change it asks about: fall or rise
    most_moved: bool = False  # which branch changed most, not which is highest
    leans: bool = False  # it leans on the question before it: "and Jeddah?"
    versus: bool = False  # it asks for the period before beside this one: "compare it with last month"


def _city_pattern(city: str) -> str:
    english, arabic = re.escape(normalize(city)), _CITIES.get(normalize(city))
    if not arabic:
        return rf"(?<!\w){english}(?!\w)"
    return rf"(?<!\w)(?:{english}|[وف]?(?:لل|[بك]?ال|[بلك])?{arabic})(?!\w)"


def is_city(word: str) -> bool:
    """Whether a word elsewhere() returned is a city of `_CITIES` (and not a branch name)."""
    return any(re.fullmatch(_city_pattern(city), normalize(word)) for city in _CITIES)


def elsewhere(message: str, names: dict[str, str], cities: list[str], tenant: dict[str, str]) -> list[str]:
    """Places the message names that are not the user's: a branch of the tenant outside their scope (`tenant`: every
    branch, id -> name), or a city of `_CITIES` where they have no branch. In the order the message names them."""
    text = normalize(message)
    own = " ".join(normalize(n) for n in names.values())
    mine = {normalize(c) for c in cities}
    found: list[tuple[int, str]] = []
    for b, name in tenant.items():
        n = normalize(name)
        if b not in names and len(n) > 3 and n not in own:
            found += [(m.start(), name) for m in re.finditer(rf"(?<!\w){re.escape(n)}(?!\w)", text)][:1]
    seen: set[str] = set()
    for city, arabic in _CITIES.items():
        if city in mine or _CITIES.get(next(iter(mine), ""), None) == arabic or arabic in seen:
            continue
        if m := re.search(_city_pattern(city), text):
            seen.add(arabic)
            found.append((m.start(), city.title() if re.match(r"[a-z]", m.group()) else m.group()))
    return [name for _, name in sorted(found)]


def read(message: str, cities: list[str], names: dict[str, str] | None = None) -> Reading:
    """What the words of one message state. `names`: the user's branches, id -> name."""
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
    base = _BASELINE.search(text)
    periods = list(dict.fromkeys(periods_named(text[: base.start()] + " " + text[base.end() :] if base else text)))
    if base and not periods:
        periods = ["this_week" if "week" in base[0] or "اسبوع" in base[0] else "this_month"]
    ends = [name for name, pattern in _ENDS.items() if re.search(pattern, text)]
    turns = [name for name, pattern in _MOVES.items() if re.search(pattern, text)]
    first = _CONDITION.search(text)
    other = next((m.start() for m in _OTHERWISE.finditer(text) if first and m.start() > first.end()), len(text))
    start = first.start() if first else len(text)
    places = sorted(found)
    tested = next((m for m in places if start < m[0] < other), None)  # "if waste is above"
    if first and tested is None:
        tested = next((m for m in reversed(places) if m[0] < start), None)  # "look at waste. If it is above"
    about = [(at, name) for at, name in sorted(topics) if not tested or at != tested[0]]
    if_met = list(dict.fromkeys(name for at, name in about if at <= other))
    if_not = list(dict.fromkeys(name for at, name in about if at > other))
    clause = _CLAUSE_END.split(text[first.end() : other], maxsplit=1)[0] if first else ""
    sizes = {way: m["than"] or m["points"] or "" for way, p in _BY.items() for m in p.finditer(clause)}
    test = next(iter(sizes)) if len(sizes) == 1 and not _NOT.search(clause) else None
    out = Reading(
        measures=list(dict.fromkeys(name for _, name in places)),
        bare=plain,
        topics=list(dict.fromkeys(name for _, name in sorted(topics))),
        period=periods[0] if len(periods) == 1 and periods[0] != "?" else None,
        dated=bool(periods) or bool(_TIME.search(text)),
        percent=bool(_PERCENT.search(rest)),
        excepted=bool(re.search(_EXCEPT, text)),
        group=bool(_GROUP.search(text)),
        condition=bool(first),
        otherwise=other < len(text),
        test=test,
        op=("<" if re.search(r"less|اقل", sizes[test]) else ">") if test else None,
        after=list(dict.fromkeys(name for at, name in places if at > other)),
        tested=tested[1] if tested else None,
        follow=(if_met, if_not),
        end=ends[0] if len(ends) == 1 else None,
        move=turns[0] if len(turns) == 1 else None,
        most_moved=bool(_MOST_MOVED.search(text)),
        leans=bool(_CONNECTIVE.match(text)) or len(text.split()) <= 4,
        versus=bool(base),
    )
    if not out.excepted and not _REST.search(text):
        known = {b: normalize(name) for b, name in (names or {}).items() if len(name) > 3}
        out.branches = [b for b, name in known.items() if re.search(rf"(?<!\w){re.escape(name)}(?!\w)", text)]
    some_city = "|".join(map(_city_pattern, cities)) or r"(?!)"
    listed = (
        rf"{_EXCEPT}{_FILLER}(?:{some_city})(?:\s*(?:,|&|\band\b|\bor\b|(?<!\w)(?:و|او)(?!\w))*\s*(?:{some_city}))*"
    )
    excepted = " ".join(m[0] for m in re.finditer(listed, text))
    for city in cities:
        if re.search(_city_pattern(city), excepted):
            out.left_out.append(city)
        elif re.search(_city_pattern(city), text):
            out.cities.append(city)
    return out


def complete(said: Reading, before: Reading) -> Reading:
    """A question that leans on the one before it takes from it what it does not say itself."""
    if not said.leans:
        return said
    if not said.measures:
        said.measures, said.bare = before.measures, before.bare
    if not said.dated:
        said.period, said.dated = before.period, before.dated
    said.end, said.move = said.end or before.end, said.move or before.move
    said.versus = said.versus or before.versus
    if not (said.branches or said.cities or said.left_out or said.excepted):  # it names no place: the one before holds
        said.branches, said.cities, said.left_out, said.group = (
            before.branches,
            before.cities,
            before.left_out,
            before.group,
        )
        said.excepted = before.excepted
    return said


def earlier(history: list[dict[str, Any]], cities: list[str], names: dict[str, str] | None = None) -> Reading:
    """The reading of the user's previous question, itself completed by the ones it leans on."""
    before = Reading()
    for message in (str(m.get("content", "")) for m in history if m.get("role") == "user"):
        before = complete(read(message, cities, names), before)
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
    if form.get("workflow") == "conditional" and form.get("condition"):
        metric = str(form["condition"].get("metric"))
        about = said.tested or (measures[0] if len(measures) == 1 else metric)
        if about in said.bare and TOPIC_OF[about] == TOPIC_OF.get(metric):
            about = metric  # "if waste is above 10,000": the word does not say which of the two
        if about != metric:
            changed["condition.metric"] = [metric, about]
            form["condition"] = {**form["condition"], "metric": about}
        if said.test and (said.test, said.op) != (form["condition"].get("test"), form["condition"].get("op")):
            changed["condition.test"] = [form["condition"].get("test"), said.test]
            form["condition"] = {**form["condition"], "test": said.test, "op": said.op}
    elif len(measures) == 1:
        put("metric", measures[0])
    if form.get("workflow") == "compare_branches" and said.most_moved:
        put("workflow", "biggest_change_detail")
    if (
        form.get("workflow") in ("kpi", "profit_drivers", "waste", "labour")
        and form.get("metric") in said.bare
        and not said.percent
    ):
        put("workflow", TOPIC_OF[form["metric"]])  # the cost, its change and what is behind it, not one percentage
        put("metric", AMOUNT[form["metric"]])
    if form.get("workflow") == "biggest_change_detail" and not form.get("detail"):
        ranked = TOPIC_OF[form.get("metric") or "operating_profit"]
        if detail := next((t for t in said.topics if t in DETAILS and t != ranked), None):
            put("detail", detail)  # "... then show its waste": of the branch found, not of all of them
    if said.period:
        put("period", said.period)
    elif not said.dated:
        put("period", "this_month")

    named = [b for b in form.get("branches") or [] if b in city_of]
    here = [b for b, c in city_of.items() if c in (said.cities or city_of.values()) and c not in said.left_out]
    if said.left_out:
        if not named or not set(named) <= set(
            here
        ):  # else the model left out what the words do, and maybe a branch too
            put("branches", here)
    elif len(said.branches) > 1 and not said.cities and set(named) < set(said.branches):
        put("branches", said.branches)  # one name alone can be half of "Olaya against all of them"
    elif said.branches and not named and not said.cities:
        put(
            "branches", said.branches
        )  # the words name branches (maybe in the question this one leans on); the model none
    elif said.cities:
        if not named or (said.group and not said.excepted and set(named) < set(here)):
            put("branches", here)
    elif not named and form.get("city"):
        # the model's own city, so not a difference from the words
        form["branches"] = [b for b, c in city_of.items() if c == form["city"]]
    return form, changed
