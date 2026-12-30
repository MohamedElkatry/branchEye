# ruff: noqa: E501  (word lists read better on one line)
"""What the words of a question state plainly: the measure, the city, the period, a condition. The Hybrid's model fills a
form (hybrid.py); where the words are clear they decide, and where they are not the model's reading stands. Every
difference between the two is kept in the turn's trace.

Why: on the 195 bench runs the model read "sales" as profit and left the city out, while the words were plain."""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import date
from difflib import SequenceMatcher
from typing import Any

from agent.router import METRICS, MONTHS
from agent.words import normalize
from eval.model_bench.items import ARABIC
from eval.model_bench.items import words as item_words
from eval.model_bench.dates import FUTURE, UNKNOWN, WEEKDAYS, times

# Patterns read normalize()d text. The first pattern that matches takes its words: "food cost" is not "cost" again below.
_MEASURES: list[tuple[str, str]] = [
    (
        "aov",
        r"\baov\b|\b(?:average|avg|mean) (?:order|ticket|basket|check|bill|transaction)(?: (?:value|size))?\b|\b(?:order|ticket|basket) (?:value|size)\b"
        r"|(?:متوسط|معدل) (?:قيمه |سعر )?(?:ال)?(?:طلب|طلبات|طلبيه|فاتوره|فواتير|سله)(?!\w)|قيمه الطلب(?!\w)",
    ),
    (
        "orders",
        r"(?<!purchase )(?<!supplier )\borders\b(?! (?:from|to)\b)|\border count\b|(?:عدد|كم|كام) (?:ال)?(?:طلب|طلبات|فاتوره|فواتير)(?!\w)(?! (?:ال)?(?:شراء|مورد))"
        r"|(?<!\w)[وب]?(?:ال)?طلبات(?!\w)(?! (?:ال)?(?:شراء|مورد))",
    ),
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
    "orders": "orders", "aov": "orders",
    "net_sales": "sales", "operating_profit": "profit", "operating_margin_pct": "margin", "cost_of_sales_pct": "food_cost",
    "waste_pct": "waste", "waste_cost": "waste", "labour_pct": "labour", "labour_cost": "labour", "overtime_hours": "labour",
}  # fmt: skip
_TOPICS = {
    "labour": r"\bstaff(?:ing)?\b|\bshifts?\b|موظف|ورديات|شفتات",
    "supplier_prices": r"\bsuppliers?\b|\bvendors?\b|مورد",
    "inventory": r"\bstock\b|\binventory\b|\brun(?:s|ning)? out\b|\bstock-?outs?\b|مخزون|نواقص"
    r"|(?<!\w)[وف]?(?:[بح]?[يت]خلص|خلصت|نفد|نفدت|[يت]نفد|نفاد)(?!\w)"  # «بيخلص», «ينفد»; «خلص» alone is "done"
    r"|(?<!\w)كم (?:باقي )?عندنا (?:(?:من )?(?:ال)?(?:" + "|".join(ARABIC) + r")(?!\w)|من (?!(?:ال)?(?:فروع|فرع|موظف)))"
    r"|\bhow (?:much|many) (?!(?:branch|store|location|outlet|restaurant|shop|staff|employee|people|order|customer)\w*)"
    r"\w+(?: \w+)? (?:do|does) (?:we|i|they) have\b",  # «كم عندنا حليب», "how much milk do we have"
}
_FORM_UNIT = {"today": "day", "this_week": "week", "last_week": "week", "this_month": "month", "last_month": "month"}
_BAR_KPIS = {"net_sales", "operating_profit", "cost_of_sales_pct", "waste_pct", "labour_pct", "orders", "aov"}
_FIGURES = ("kpi", "compare_branches", "biggest_change_detail", "profit_drivers")
DETAILS = ["waste", "labour", "supplier_prices"]  # what can be shown for the branch whose measure moved most
_CITIES = {  # the English name a branch record carries -> the Arabic one a question uses, without its article
    "riyadh": "رياض", "jeddah": "جده", "makkah": "مكه", "mecca": "مكه", "madinah": "مدينه المنوره", "medina": "مدينه المنوره",
    "dammam": "دمام", "khobar": "خبر", "al khobar": "خبر", "dhahran": "ظهران", "jubail": "جبيل", "taif": "طائف", "tabuk": "تبوك",
    "abha": "ابها", "khamis mushait": "خميس مشيط", "buraidah": "بريده", "hail": "حائل", "yanbu": "ينبع", "najran": "نجران",
    "jazan": "جازان", "al ahsa": "احساء", "hofuf": "هفوف", "dubai": "دبي", "abu dhabi": "ابو ?ظبي", "sharjah": "شارقه",
    "ajman": "عجمان", "doha": "دوحه", "manama": "منامه", "muscat": "مسقط", "amman": "عمان", "beirut": "بيروت",
    "cairo": "قاهره", "alexandria": "اسكندريه", "giza": "جيزه", "mansoura": "منصوره", "tanta": "طنطا",
}  # fmt: skip
COUNTRIES = {  # the ISO code a branch record carries -> the names a question uses
    "SA": ("saudi arabia|saudi|ksa", "سعوديه"), "AE": ("uae|united arab emirates|emirates", "امارات"), "EG": ("egypt", "مصر"),
    "KW": ("kuwait", "كويت"), "QA": ("qatar", "قطر"), "BH": ("bahrain", "بحرين"), "OM": ("oman", "عمان"),
    "JO": ("jordan", "اردن"), "LB": ("lebanon", "لبنان"), "US": ("usa|united states|america", "امريكا"),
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
_AHEAD = re.compile(  # asks for a forecast, with or without the days
    r"\b(?:forecast\w*|predict\w*|projections?)\b|(?<!\w)[وف]?(?:ال)?توقع(?:ات)?(?!\w)|\b(?:how\s+(?:much|many)|what|which|when)\b[^.?!]{0,40}\b(?:will|going\s+to)\b|^\W*will\b(?!\s+you)"
    r"|(?<!\w)(?:[هح]|س|(?:راح|رح)\s+)[نيت](?:بيع|كون|زيد|نزل|رتفع|نخفض|وصل)"
)
_REST = re.compile(r"\b(?:others?|rest)\b|باقي|بقيه|الثاني(?:ه|ين)|الاخري")
_CLAUSE_END = re.compile(r"[,.](?!\d)|[;؛?:\n]")
_FILLER = r"(?:\s+(?:in|the|my|our|all|branch(?:es)?|في|فرع|فروع|فرعي|فروعي|مدينه|حق))*\s+"
_CHANGE = "|".join(_CHANGES.values())
_BAR = re.compile(  # a bar a figure is held against: "more than 240k", «فوق 33٪»; the number is needed
    r"(?:(?P<up>\b(?:more than|over|above|greater than|higher than|exceed(?:s|ed|ing)?|at least)\b|(?<!\w)(?:اكثر من|اعلي من|فوق|[يت]?تجاوز)(?!\w))"
    r"|(?P<down>\b(?:less than|under|below|lower than|fewer than|at most)\b|(?<!\w)(?:اقل من|تحت|دون)(?!\w)))"
    r"\s*(?:sar\s*|ريال\s*)?(?P<num>\d[\d,]*(?:\.\d+)?)\s*(?P<unit>k\b|m\b|الف|الاف|مليون)?"
    r"(?!\s*(?:days?|weeks?|months?|years?|hours?|branch\w*|stores?|items?|orders?|times?|ايام|يوم|اسابيع|اسبوع|شهور"
    r"|اشهر|ساعات|ساعه|فروع|فرع|طلبات|مرات)\b)"  # "over 7 days" is a span, not a bar
)


def _bar(text: str) -> tuple[str, float] | None:
    """The side and the size of the one bar named; none for two, or for one in a condition (that is its own form)."""
    found = list(_BAR.finditer(text))
    if len(found) != 1:
        return None
    m = found[0]
    times = {"k": 1e3, "الف": 1e3, "الاف": 1e3, "m": 1e6, "مليون": 1e6}.get(m["unit"] or "", 1.0)
    return (">" if m["up"] else "<"), float(m["num"].replace(",", "")) * times


_ABOUT = re.compile(  # about the assistant itself: who it is, what it can do
    r"\bwho are you\b|\bwhat (?:can|do) you (?:do|help)\b|\bwhat are you\b|\bhow can you help\b"
    r"|(?<!\w)(?:مين|من) (?:انت|انتي|حضرتك)(?!\w)|(?<!\w)(?:وش|ايش|ايه|شو|ماذا) (?:تقدر|تقدري|يمكنك|بتعمل|تسوي)"
    r"|(?<!\w)(?:وش|ايش|ايه) (?:الاشياء|الحاجات)? ?(?:اللي|الي) (?:تقدر|تعرف)"
)
_DAYS = r"(?:yesterday|today|monday|tuesday|wednesday|thursday|friday|saturday|sunday|امس|اليوم|النهارده)"
_CHOICE = re.compile(rf"(?<!\w){_DAYS}(?!\w)[^.?!؟]*(?:\bor\b|(?<!\w)(?:ولا|او)(?!\w))[^.?!؟]*(?<!\w){_DAYS}(?!\w)")
_EVERY = re.compile(
    r"\b(?:all (?:(?:of )?(?:my|our|the) )?branch(?:es)?|every branch)\b|(?<!\w)(?:كل|جميع) (?:ال)?فروع"
)
_CAUSE = re.compile(
    r"\b(?:why|reasons?|caus\w*|driv\w*|behind|explain\w*|problems?|issues?|wrong|hurt\w*|happen\w*|going on)\b|مشاكل|مشكله|(?<!\w)(?:صار|حصل|جري)(?!\w)|(?<!\w)(?:ليش|ليه|لماذا|لمَ)(?!\w)|سبب|اسباب"
)
_TOTAL = re.compile(  # a total over branches: "total sales", «إجمالي المبيعات», «كل الفروع مع بعض»
    r"\b(?:total|overall|altogether|combined|sum)\b|اجمالي|مجموع|مجمل|(?<!\w)(?:مع|علي) بعض(?!\w)"
)
_SHARE = re.compile(  # each branch's part of the total; read where no measure took the words ("waste share")
    r"\bshares?\b|\bportion\b|\bper ?cent(?:age)? of (?:the )?total\b"
    r"|(?<!\w)[وف]?(?:ما )?(?:نسبه|حصه) (?:كل |ال)?(?:فرع|فروع)|(?<!\w)[وف]?(?:ال)?حصه(?!\w)"
)
# "this branch": the one on the user's screen
_HERE = re.compile(
    r"\b(?:this|my|the|our) (?:branch|store|outlet|restaurant|shop|location)\b(?! (?:with|that)\b)|\bhere\b|(?<!\w)(?:هنا|هني)(?!\w)"
    r"|(?:(?:هذا|هذي) ال|(?<!\w)[بل]?هال)(?:فرع|محل|مطعم)(?!\w)|(?<!\w)(?:[بل]?ال|لل)(?:فرع|محل|مطعم)(?!\w)(?! (?:ال(?!حالي)|اللي))"
)
# what the figures are not split by here (get_sales_breakdown and get_product_matrix have no workflow yet)
_SPLIT = re.compile(
    r"\b(?:peak|busiest|busy|rush) (?:hours?|times?|days?)\b|\b(?:by|per|each|every) (?:hour|day|weekday|item|customer|cashier|employee)\b|\b(?:hourly|daily)\b"
    r"|\bproducts?\b|\bitems\b|\bmenu\b|\bbest-? ?sell\w*|\bcategor(?:y|ies)\b|\bchannels?\b|\bdelivery\b|\btake-?away\b|\bdine-?in\b|\bcustomers?\b|\bguests?\b"
    r"|\bwhich (?:days?|hours?|weekdays?|time of day)\b[^.?!]{0,25}\b(?:best|better|busiest|worst|highest|lowest|most|least)\b"
    r"|(?<!\w)[وف]?(?:اي|انهي|ايش) (?:ال)?(?:يوم|ايام|ساعه|ساعات)(?!\w)[^.؟?!]{0,20}(?:افضل|احسن|اعلي|اكثر|اسوا|اقل|ذروه)"
    r"|ذروه|زحمه|(?:حسب|كل|لكل|بال) ?(?:ال)?(?:ساعه|يوم)(?!\w)|(?<!\w)يوميا(?!\w)|منتج|(?:ال)?(?:صنف|اصناف)(?!\w)|منيو|توصيل|(?<!\w)(?:ال)?(?:قناه|قنوات)(?!\w)|عملاء|زبا[يئ]ن"
)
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
    r"|(?:طيب|طب|تمام|اوكي|ماذا عن|وش عن|ايش عن|كمان|نفس)(?!\w)|و(?:ال|في|ب|ل|عن|ماذا|ما(?!\w)|وش|ايش|كم|كيف|هل|قارن|فرع|فروع|جده|مكه))"  # «وما نسبة…»: "and what…"
)


# ---- a name in a branch's place that is none of the user's. Case tells a name in English, so it is read from the message
_NAME = r"[A-Z][\w-]*(?: [A-Z][\w-]*)*"
_SHOP = r"(?:[Bb]ranch|[Ss]tore|[Oo]utlet|[Rr]estaurant|[Ss]hop|[Ll]ocation)"
_AT = re.compile(
    rf"\bat (?:the |my |our )?({_NAME})|({_NAME}) {_SHOP}\b|\b{_SHOP} (?:number |no\.? ?)?#?({_NAME}|\d+)(?!\w)"
)
_NAMED = re.compile(  # about figures alone these are places too; about prices or stock they can be an item or a supplier
    rf"\b(?:in|for|from|near|with|and|vs\.?|versus|than|between|about|is|are|did|does|was|has) (?:the )?({_NAME})|({_NAME})(?='s\b)"
)
_NUMBERED = rf"(?:{_SHOP}|فرع) (?:number |no\.? ?|رقم )?#?"
_ITEMS = re.compile(r"\bprices?\b|\bstock\b|سعر|اسعار|مخزون")
_ARABIC_BRANCH = re.compile(
    r"(?<!\w)(?<!اي )(?<!كل )(?<!انهي )(?<!وش )(?<!ايش )(?:[بل]?ال|لل|[وبل])?فرع (?:رقم )?#?(\d+|ال(?!لي(?!\w)|ي(?!\w)|ذي|تي)\w+)"
)
_TITLE = re.compile(
    r"(?<=\s)(?:At|In|For|The|This|Of|And|Is|Are|Was|Were|Did|My|Last|By|To)\b"
)  # What Were Sales At ...
_NO_NAME = set(
    "i a an the al my our your this that these those last next past each every any all one both new main top best worst highest lowest total net gross"
    " what which how why when where who whose it there here let show compare give tell list rank find get is are was were do does did has have can"
    " could please about arabic english excel pdf branch branches store stores outlet outlets restaurant restaurants shop shops location locations"
    " day days week weeks month months quarter year years today yesterday tomorrow time ramadan eid hajj national founding christmas summer winter"
    " riyal riyals dirham dirhams pound pounds sept sales profit cost costs"
    " hijri gregorian islamic lunar calendar".split()  # calendars are not places
) | {*MONTHS, *WEEKDAYS}  # fmt: skip


def _sound(word: str) -> str:
    """A name without what its spellings differ in: Malqa, Malga, Malka; Corniche, Kornish."""
    text = re.sub(r"[aeiouyw]|h$", "", re.sub(r"[qgc]", "k", re.sub(r"[cs]h", "s", word)))
    return re.sub(r"(.)\1+", r"\1", text)


def _same(a: str, b: str) -> bool:
    """Two spellings of one name. Two consonants say little by themselves: Road is not Riyadh."""
    alike, sound = SequenceMatcher(None, a, b).ratio(), _sound(a)
    return alike >= 0.85 or (alike >= (0.6 if len(sound) > 2 else 0.7) and sound == _sound(b))


def _strangers(
    raw: str, text: str, measured: str, own: list[str], arabic: list[str] | None = None
) -> tuple[list[str], list[str]]:
    """Names in a branch's place that are not like any of the user's own (`own`: names, ids, places): those that surely
    stand for a place, and those that do when the question is about figures. `measured`: the text without its measures."""
    known = {word for name in own for word in re.findall(r"\w+", normalize(name))} - _NO_NAME

    def strange(m: re.Match[str]) -> Iterator[str]:
        at = next(i for i in range(1, len(m.groups()) + 1) if m[i])
        words = [
            w[0]
            for w in re.finditer(r"[\w-]+", m[at])
            if "\x00" not in measured[m.start(at) + w.start() : m.start(at) + w.end()]
            and normalize(w[0]) not in _NO_NAME
            and not re.fullmatch(r"[A-Z]+|(?:Q|H|W|FY)\d+", w[0])  # SAR, KPI, Q3
        ]
        if words and not any(_same(normalize(w), k) for w in words for k in known):
            yield " ".join(words)

    named_in_english = all(re.search(r"[A-Za-z]", name) for name in own)
    if len(raw) != len(text) or not named_in_english or not own or _TITLE.search(raw) or raw.isupper():
        sure, maybe = [], []
    else:
        sure = [x for m in _AT.finditer(raw) for x in strange(m)]
        maybe = [x for m in _NAMED.finditer(raw) for x in strange(m)] if not _ITEMS.search(text) else []
    ends = "|".join(_ENDS.values())
    for m in _ARABIC_BRANCH.finditer(measured):
        word = m[1]
        bare = word.removeprefix("ال")
        if word.isdigit() and not any(re.search(rf"(?<!\d){word}(?!\d)", name) for name in own):
            sure.append(word)
        elif not word.isdigit() and not (bare in _TIME_WORDS or re.fullmatch(ends, word) or any(bare in k for k in [*known, *(arabic or [])])):  # fmt: skip
            maybe.append(raw[m.start(1) : m.end(1)] if len(raw) == len(text) else word)
    return list(dict.fromkeys(sure)), list(dict.fromkeys(x for x in maybe if x not in sure))


_TIME_WORDS = {"يوم", "اسبوع", "شهر", "سنه", "عام", "ربع", "نهارده", "حالي", "ماضي", "فايت", *MONTHS, *WEEKDAYS}


@dataclass
class Reading:
    measures: list[str] = field(default_factory=list)  # as in hybrid.MEASURES, in the order of the question
    bare: set[str] = field(default_factory=set)  # measures named by their topic alone: "waste", not "waste %"
    topics: list[str] = field(default_factory=list)  # values of TOPIC_OF and keys of _TOPICS, in the same order
    period: str | None = None  # the one period named, in the tools' format; UNKNOWN or FUTURE (dates.py)
    both: list[str] = field(default_factory=list)  # two periods named side by side, the earlier first
    against: str | None = None  # what the period is compared with
    implied: bool = False  # only that is named: "and compared with last year?"
    changed: bool = False  # it asks how a figure moved, not only what it is
    cause: bool = False  # it asks why, or what is behind a figure
    every: bool = False  # "all branches", «كل الفروع»: no narrower scope from before
    items: set[str] = field(default_factory=set)  # words that can name an item (items.py)
    bar: tuple[str, float] | None = None  # "more than 240k": (">", 240000.0); not in a condition
    about: bool = False  # "who are you?", «وش تقدر تسوي؟»
    dated: bool = False  # it names a time, also one that is not read
    left: set[str] = field(default_factory=set)  # the units of the time words that are not read
    cities: list[str] = field(default_factory=list)  # and countries, by their ISO code
    strange: list[str] = field(default_factory=list)  # places named that are none of the user's, in the user's words
    unsure: list[str] = field(default_factory=list)  # names that are one if the question is about figures
    here: bool = False  # "this branch"
    split: bool = False  # by product, hour, day, channel or customer
    total: bool = False  # over all of the branches
    share: bool = False  # each branch's part of that total: «نسبة كل فرع منها»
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
    """A city or, by its ISO code, a country, as a question names it."""
    english, arabic = COUNTRIES.get(city) or (re.escape(normalize(city)), _CITIES.get(normalize(city)))
    if not arabic:
        return rf"(?<!\w)(?:{english})(?!\w)"
    return rf"(?<!\w)(?:{english}|[وف]?(?:لل|[بك]?ال|[بلك])?(?:{arabic}))(?!\w)"


def is_city(word: str) -> bool:
    """Whether a word elsewhere() returned is a city of `_CITIES` (and not a branch name)."""
    return any(re.fullmatch(_city_pattern(city), normalize(word)) for city in _CITIES)


def is_known_place(word: str) -> bool:
    """A city of `_CITIES` or a country of COUNTRIES: public names an answer may repeat (a branch name is not one)."""
    return any(re.fullmatch(_city_pattern(place), normalize(word)) for place in [*_CITIES, *COUNTRIES])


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


def _known_strangers(raw: str, text: str, cities: list[str], names: str) -> list[str]:
    """Cities and countries code knows, named in the question and none of the user's. `names`: the user's branch names."""
    arabic = {(COUNTRIES.get(c) or ("", _CITIES.get(normalize(c))))[1] for c in cities} - {None}
    out = []
    for place in sorted([*_CITIES, *COUNTRIES], key=len, reverse=True):
        in_arabic = COUNTRIES[place][1] if place in COUNTRIES else _CITIES[place]
        if place in COUNTRIES and not COUNTRIES.keys() & set(cities):
            continue  # the user's own countries are not known
        if place in cities or in_arabic in arabic or place in map(normalize, cities):
            continue
        if (m := re.search(_city_pattern(place), text)) and m[0] not in names:
            shown = raw[m.start() : m.end()] if len(raw) == len(text) else m[0]
            shown = re.sub(r"^[وف]?(?:لل|[بك]ال)(?=\w{3})", "ال", shown)
            out.append(shown if shown.isascii() or shown.startswith("ال") else re.sub(r"^[وفبلك]+(?=\w{3})", "", shown))
            text = text[: m.start()] + "\x01" * len(m[0]) + text[m.end() :]
    return out


def read(
    message: str,
    cities: list[str],
    names: dict[str, str] | None = None,
    today: date | None = None,
    whole: bool = True,
) -> Reading:
    """What the words of one message state. `cities`: of the user's branches, and their countries' ISO codes. `names`:
    the user's branches, id -> name. `whole`: every one has a name and a city, so that a place that is none of them is
    not the user's."""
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
    when = times(text, today or date.today(), [*(names or {}).values(), *cities])
    unclear = next((p for p in (UNKNOWN, FUTURE) if p in when.asked or p == when.against), None)
    past = [p for p in when.asked if p not in (UNKNOWN, FUTURE)]  # "the forecast last month" is about last month
    unclear = UNKNOWN if len(when.asked) > 2 else FUTURE if _AHEAD.search(text) and not past else unclear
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
        period=unclear or (when.asked[0] if len(when.asked) == 1 else None),
        both=when.asked if len(when.asked) == 2 and not unclear else [],
        against=when.against,
        implied=when.implied,
        changed=not first and bool(when.against or len(when.asked) == 2 or re.search(_CHANGE, text)),
        dated=bool(when.asked or when.left),
        left=when.left,
        percent=bool(_PERCENT.search(rest)),
        excepted=bool(re.search(_EXCEPT, text)),
        group=bool(_GROUP.search(text)),
        condition=bool(first),
        bar=None if first or turns or _CAUSE.search(text) or re.search(_CHANGE, text) else _bar(text),
        about=bool(_ABOUT.search(text)),
        otherwise=other < len(text),
        test=test,
        op=("<" if re.search(r"less|اقل", sizes[test]) else ">") if test else None,
        after=list(dict.fromkeys(name for at, name in places if at > other)),
        tested=tested[1] if tested else None,
        follow=(if_met, if_not),
        end=ends[0] if len(ends) == 1 else None,
        move=turns[0] if len(turns) == 1 else None,
        most_moved=bool(_MOST_MOVED.search(text)),
        here=bool(_HERE.search(text)),
        split=bool(_SPLIT.search(text)) and not _CHOICE.search(text),
        total=bool(_TOTAL.search(text)),
        share=bool(_SHARE.search(rest)),
        cause=bool(_CAUSE.search(text)),
        every=bool(_EVERY.search(text)),
        items=item_words(
            message, _NO_NAME | {w for n in [*(names or {}).values(), *cities] for w in normalize(n).split()}
        ),
        leans=bool(_CONNECTIVE.match(text)) or len(text.split()) <= 4,
        versus=bool(when.against),  # "compare it with last month": the period before beside this one
    )
    if not out.excepted and not _REST.search(text):
        known = {b: normalize(name) for b, name in (names or {}).items() if len(name) > 3}
        said = {b: name for b, name in known.items() if re.search(rf"(?<!\w){re.escape(name)}(?!\w)", text)}
        # a code; one that is a number needs the word before it: "branch 3", «فرع رقم 3»
        codes = [
            b for b in names or {}
            if re.search((_NUMBERED if b.isdigit() else r"(?<!\w)") + re.escape(normalize(b)) + r"(?!\w)", text)
        ]  # fmt: skip
        out.branches = [b for b in names or {} if b in said or b in codes]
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
    if names and whole and not out.excepted:  # what is left out need not be there
        raw = "".join(c for c in message if normalize(c))  # as long as the text, so that places in one are in the other
        out.strange = _known_strangers(raw, text, cities, normalize(" ".join(names.values())))
        own = [*names.values(), *names, *(COUNTRIES[c][0] if c in COUNTRIES else c for c in cities)]
        arabic = [_CITIES[normalize(c)] for c in cities if normalize(c) in _CITIES]  # «فرع الرياض»: the user's city
        sure, out.unsure = _strangers(raw, text, rest, own, arabic)
        out.strange += [x for x in sure if not any(x in y or y in x for y in out.strange)]
    return out


def complete(said: Reading, before: Reading) -> Reading:
    """A question that leans on the one before it takes from it what it does not say itself."""
    if not said.leans:
        return said
    if not said.measures:
        said.measures, said.bare = before.measures, before.bare
    if not said.dated:
        said.period, said.both, said.dated, said.left = before.period, before.both, before.dated, before.left
        said.against, said.changed = before.against, said.changed or before.changed
    elif said.implied and before.period:
        said.period = before.period
    said.end, said.move = said.end or before.end, said.move or before.move
    said.versus = said.versus or before.versus
    said.cause = said.cause or before.cause
    said.items = said.items or before.items  # "and last month?" after milk: milk
    said.total = said.total or (before.total and not said.share)  # "and last month?" after a total is a total again
    if not (said.branches or said.cities or said.left_out or said.excepted or said.every):  # no place: the one before
        said.branches, said.cities, said.left_out, said.group = (
            before.branches,
            before.cities,
            before.left_out,
            before.group,
        )
        said.excepted = before.excepted
    return said


def earlier(
    history: list[dict[str, Any]], cities: list[str], names: dict[str, str] | None = None, today: date | None = None
) -> Reading:
    """The reading of the user's previous question, itself completed by the ones it leans on."""
    before = Reading()
    for message in (str(m.get("content", "")) for m in history if m.get("role") == "user"):
        before = complete(read(message, cities, names, today=today), before)
    return before


def settle(
    intent: dict[str, Any], said: Reading, before: Reading, places: dict[str, set[str]], page: dict[str, str]
) -> tuple[dict[str, Any], dict[str, Any]]:
    """The model's form with the words' reading over it, and what that changed: field -> [the model's, the words']. `said`
    is complete()d; `before` is the reading of the user's previous question. `places`: the user's branches, each with its
    city and country. `page`: the screen, checked against the user's scope (agent/context.py safe_page)."""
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
    if said.bar and len(measures) == 1 and measures[0] in _BAR_KPIS and not (said.cause or said.changed or said.move) and form.get("workflow") in ("conditional", "food_cost", "labour", "waste", "profit_drivers"):  # fmt: skip
        put("workflow", "kpi")  # "which branches have food cost over 33%?": the levels against the bar
        put("metric", measures[0])
    if form.get("workflow") == "unsupported" and set(said.topics) == {"inventory"}:
        put("workflow", "inventory")  # «في شي بيخلص؟»: the model gave up on words it has no example of
    if form.get("workflow") == "profit_drivers" and not (said.changed or said.move or said.cause):
        put("workflow", "kpi")  # "and profit?" after the levels: the levels, not only the branches whose profit fell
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
    if said.period or said.both:
        put("period", said.period or said.both[1])
    elif not said.dated:
        put("period", page.get("period") or "this_month")
    elif (units := said.left - {"day"}) and _FORM_UNIT.get(str(form.get("period"))) not in units:
        put("period", UNKNOWN)  # a quarter, say, in words nobody reads: the form has no such period to guess
    if form.get("workflow") == "unsupported" and len(measures) == 1 and form["period"] not in _FORM_UNIT:
        put("workflow", "kpi")  # dates the form has no word for: that is why the model gave up on the question
    if measures and TOPIC_OF[measures[0]] == "orders" and form.get("workflow") not in (*_FIGURES, "conditional", *said.topics):  # fmt: skip
        put("workflow", "kpi")  # the form has no such measure

    named = [b for b in form.get("branches") or [] if b in places]
    about_figures = form.get("workflow") in (*_FIGURES, "labour", "unsupported")
    # a name that may be a place: only when the question names none of the user's branches beside it
    said.strange += [x for x in said.unsure if about_figures and (x.isascii() or not named) and not said.branches]
    # "Riyadh, Saudi Arabia" is the city
    wide = {c for at in places.values() if at & (set(said.cities) - COUNTRIES.keys()) for c in at if c in COUNTRIES}
    areas, left_out = set(said.cities) - wide, set(said.left_out)
    here = [b for b, at in places.items() if (not said.cities or at & areas) and not at & left_out]
    if said.strange:
        put("branches", [b for b in places if b in said.branches or (said.cities and b in here)])
    elif said.left_out:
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
        form["branches"] = [b for b, at in places.items() if form["city"] in at]
    elif said.here and page.get("branch_id") in places and (not named or len(named) == len(places)):
        put("branches", [page["branch_id"]])
    return form, changed
