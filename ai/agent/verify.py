"""Verification of the model's answer (plan docs/plans/ASSISTANT_AGENTS.md Phase 2, G7).

- A tag ({{ev:3}}) is replaced by the field's value, written by code.
- A number the model typed itself is kept only if it is context (the user's small numbers and years, a branch id after
  "branch", a count of rows shown, a date or identifier from the results), or it matches a field of this turn's
  results, in which case code rewrites it from that field.
- A sentence with any other number is removed. Every digit is checked: digits glued to letters included.
Interpretations are labelled "Inferred", gaps are stated by code as "Unknown" / "Incomplete", and forecast numbers
carry their demo label.
"""

from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass, field
from typing import Any

from agent.actions import DRAFT
from agent.evidence import Evidence, EvidenceLedger, identifiers_in
from agent.render import LABEL_AR, render
from agent.words import NumberWord, RelativeClaim, normalize, number_words, relative_claims

_BASE, _BAD = 0xE000, "\uf8ff"  # private-use characters stand in for tags while numbers are checked
_OPEN, _CLOSE = "\x02", "\x03"  # around written numbers, so two never fuse into one ("6,120" "29.81")
_SENTINEL = re.compile("[\ue000-\uf8ff]")
_TAG = re.compile(r"(?:\{\{|\{|\[|⟨|<)\s*ev\s*[:#]?\s*(\d+)\s*(?:\}\}|\}|\]|⟩|>)|\bev:(\d+)\b", re.IGNORECASE)
_PUNCT = {"٫": ".", "٬": ",", "٪": "%", "％": "%", "﹪": "%", "−": "-"}
_CURRENCY = r"(?:SAR|USD|AED|EGP|KWD|QAR|OMR|BHD|JOD|ريال|ر\.س|دولار|درهم|جنيه|دينار)"
_SKIP = r"[\s*_`)\]]*"  # markdown and spaces between a number and its unit ("**5**%")
_PERCENT = r"(?:%|percent\b|per cent\b|بالمئة|في المئة|بالمية|في المية)"
_PERCENT_AFTER = re.compile(_SKIP + _PERCENT, re.IGNORECASE)
_UNIT_AFTER = re.compile(rf"{_SKIP}(?P<unit>{_PERCENT}|{_CURRENCY})", re.IGNORECASE)
_CURRENCY_AFTER = re.compile(rf"{_SKIP}{_CURRENCY}")
_CURRENCY_BEFORE = re.compile(r"(?P<unit>\$|SAR|USD|AED|EGP|KWD|QAR)\s*$")
_PREFIX_CODES = {"SAR", "USD", "AED", "EGP", "KWD", "QAR", "OMR", "BHD", "JOD"}  # written before an amount
_NEXT_NUMBER = re.compile("\\s*[0-9\ue000-\uf8ff]")
_COPIED_VALUE = re.compile(
    rf"(?<![\d.])(-?\d[\d,]*(?:\.\d+)?)(?:\s?([kK]|ألف))?\s*(?:%|{_CURRENCY})?\s*$"  # a value just before a tag
)
CURRENCY_CODES = {  # which data currencies a written currency word may stand for
    "SAR": {"SAR"},
    "ر.س": {"SAR"},
    "ريال": {"SAR", "QAR", "OMR"},
    "USD": {"USD"},
    "$": {"USD"},
    "دولار": {"USD"},
    "AED": {"AED"},
    "درهم": {"AED"},
    "EGP": {"EGP"},
    "جنيه": {"EGP"},
    "KWD": {"KWD"},
    "BHD": {"BHD"},
    "JOD": {"JOD"},
    "دينار": {"KWD", "BHD", "JOD"},
    "QAR": {"QAR"},
    "OMR": {"OMR"},
}
_NUM = re.compile(r"\d(?:[\d,]*\d)?(?:\.\d+)?")  # never a comma after it: "on 2027-02-08, sales were ..."
_SUFFIX = re.compile(r"\s?(?:(?P<k>[kK](?![A-Za-z])|ألف|thousand\b)|(?P<m>M(?![A-Za-z])|مليون|million\b))")
_SCALE_AFTER = re.compile(
    rf"{_SKIP}(?:[kKM](?![A-Za-z])|(?:hundred|thousand|million|billion|مئة|مائة|ألف|الف|آلاف|مليون|ملايين|مليار)(?!\w))"
)
_IDENT = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9_-]*[A-Za-z0-9])?")
_CODE = re.compile(r"[A-Za-z]")  # starts with a letter: MILK-1L, PR-DRAFT-1042, Q1 ("5K" does not)
_LONG_NUMBER = re.compile(r"\d{5}")  # "Olaya 7" is a name; a name with 999999 in it is not protected
_MONEY_CODE = re.compile(r"^(?:SAR|USD|AED|EGP|KWD|QAR)|(?:SAR|USD|AED|EGP|KWD|QAR)$", re.IGNORECASE)
_MARKER = re.compile(r"^\s*(?:[-*•]\s+|\d{1,2}[.)]\s+)?")
_SENTENCE = re.compile(r"(?<=[.!?؟])\s+(?=\S)")
_BRANCH_WORD = re.compile(r"(?:branch|فرع|فرع رقم)[\s#-]*$", re.IGNORECASE)
_BRANCH_LIST = re.compile(  # "branches 3, 5 and 8", "الفرعان 3 و5": what stands before the next id
    r"(?:\bbranches|فروع|فرعان|فرعين)\s*:?\s*((?:#?\d+(?:\s*(?:,|،|&|/|\band\b|\bor\b|و|أو)\s*)+)*)#?$", re.IGNORECASE
)
# Table columns whose header says what a bare number in them is; "Branches" (a count) is not one of them
_BRANCH_COLUMN = re.compile(r"branch(?:\s*(?:id|no\.?|number|#))?|(?:رقم\s+)?(?:ال)?فرع", re.IGNORECASE)
_RANK_COLUMN = re.compile(r"#|no\.?|rank|position|م|(?:ال)?ترتيب|(?:ال)?مركز", re.IGNORECASE)
_TABLE_RULE = re.compile(r"[\s|:]*-[\s|:-]*")  # |---|:--:|
_DAY_LABEL = re.compile(r"(?:^|[-•:(,|]\s*)(?:day|يوم|اليوم)\s*$", re.IGNORECASE)  # "Day 3:", not "per day 25"
_HOUR_WORD = re.compile(r"(?:hour|الساعة)\s*$", re.IGNORECASE)
_ROW_NOUNS = {
    "branch": re.compile(r"\s*(?:branches|branch|فروع|فرع)(?!\w)", re.IGNORECASE),
    "insight": re.compile(r"\s*(?:insights|insight|alerts|alert|ملاحظات|ملاحظة|تنبيهات|تنبيه)(?!\w)", re.IGNORECASE),
}
# The user's own numbers are context only as a time span or rank ("last 7 days", "top 3") or a year ("in 2023").
_SPAN_BEFORE = re.compile(r"(?:top|first|last|past|next|previous|أول|آخر|أعلى|أفضل|خلال)\s*(?:ال)?\s*$", re.IGNORECASE)
_SPAN_AFTER = re.compile(
    r"[\s-]*(?:days?|weeks?|months?|years?|hours?|أيام|يومًا|يوما|يوم|أسابيع|أسبوع|أشهر|شهور|شهر|سنوات|سنة|ساعات|ساعة)(?!\w)",
    re.IGNORECASE,
)
_YEAR_BEFORE = re.compile(r"(?:\bin|\bfor|\bduring|\bsince|\byear|عام|سنة|خلال|في|لعام)\s*$", re.IGNORECASE)

MONTHS = {
    name: i
    for i, names in enumerate(
        [
            ("january", "jan", "يناير"),
            ("february", "feb", "فبراير"),
            ("march", "mar", "مارس"),
            ("april", "apr", "أبريل", "ابريل", "إبريل"),
            ("may", "مايو"),
            ("june", "jun", "يونيو"),
            ("july", "jul", "يوليو"),
            ("august", "aug", "أغسطس", "اغسطس"),
            ("september", "sept", "sep", "سبتمبر"),
            ("october", "oct", "أكتوبر", "اكتوبر"),
            ("november", "nov", "نوفمبر"),
            ("december", "dec", "ديسمبر"),
        ],
        start=1,
    )
    for name in names
}
_MONTH = "(?:" + "|".join(sorted(MONTHS, key=len, reverse=True)) + r")(?![A-Za-z])"
_ISO = re.compile(r"(\d{4})-(\d{2})-(\d{2})(?:T[\d:.]+(?:Z|[+-]\d{2}:?\d{2})?)?")
_DMY = re.compile(rf"(?<!\d)(\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?({_MONTH})(?:\s+(\d{{4}}))?", re.IGNORECASE)
_MDY = re.compile(rf"\b({_MONTH})\s+(\d{{1,2}})(?:st|nd|rd|th)?(?!\d)(?:,?\s+(\d{{4}}))?", re.IGNORECASE)
_MY = re.compile(rf"\b({_MONTH})\s+(\d{{4}})(?!\d)", re.IGNORECASE)
_TO = r"\s*(?:-|–|—|&|\bto\b|\buntil\b|\btill\b|\band\b|إلى|الى|حتى|و)\s*"
_DDMY = re.compile(  # "1-30 June 2023", "من 1 إلى 30 يونيو 2023"
    rf"(?<!\d)(\d{{1,2}})(?:st|nd|rd|th)?{_TO}(\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?({_MONTH})(?:,?\s+(\d{{4}}))?",
    re.IGNORECASE,
)
_MDDY = re.compile(  # "June 1 to 30, 2023"
    rf"\b({_MONTH})\s+(\d{{1,2}})(?:st|nd|rd|th)?{_TO}(\d{{1,2}})(?:st|nd|rd|th)?(?!\d)(?:,?\s+(\d{{4}}))?",
    re.IGNORECASE,
)
_ORDINAL = re.compile(r"(?<!\d)(\d{1,2})(?:st|nd|rd|th)\b", re.IGNORECASE)
_TIME = re.compile(r"(?<!\d)(\d{1,2}):\d{2}(?!\d)")

_CAUSAL = re.compile(
    r"\b(?:because|due to|likely|probably|might be|may be|seems?|appears?|suggests that|indicates that|driven by|"
    r"caused by)\b|بسبب|لأن|غالبًا|غالباً|غالبا|ربما|يبدو|قد يكون|يدل على|يشير إلى",
    re.IGNORECASE,
)
_CANNOT = re.compile(r"\b(?:can't|cannot|couldn't|unable)\b|لا يمكن|ما أقدر|تعذر", re.IGNORECASE)
_LABELLED = re.compile(r"(?:Inferred|Unknown|Incomplete|Note|استنتاج|غير معروف|غير مكتمل|ملاحظة)\s*:", re.IGNORECASE)

TOPICS = {
    "get_kpis": ("KPIs", "المؤشرات"),
    "compare_periods": ("the period comparison", "مقارنة الفترتين"),
    "get_branch_ranking": ("the branch ranking", "ترتيب الفروع"),
    "get_sales_breakdown": ("the sales breakdown", "توزيع المبيعات"),
    "get_forecast": ("the forecast", "التوقع"),
    "get_calendar_context": ("the calendar", "التقويم"),
    "get_insights": ("insights", "الملاحظات"),
    "get_alerts": ("alerts", "التنبيهات"),
    "get_product_matrix": ("product classes", "تصنيف المنتجات"),
    "get_root_causes": ("root-cause analysis", "تحليل الأسباب"),
    "investigate": ("the investigation", "التحقيق"),
    "get_inventory_status": ("stock levels", "مستويات المخزون"),
    "get_waste_summary": ("the waste breakdown", "تفصيل الهدر"),
    "get_staffing_plan": ("staffing plans", "خطط الموظفين"),
    "create_purchase_request_draft": ("the purchase draft", "مسودة طلب الشراء"),
}
TEXT = {
    "unverified": {
        "en": "I couldn't verify an answer against the data, so I've left it out.",
        "ar": "ما قدرت أتحقق من الإجابة من البيانات، فلم أعرضها.",
    },
    "removed": {
        "en": "Some statements were left out: their numbers couldn't be traced to the data.",
        "ar": "تم حذف بعض الجمل لأن أرقامها لا يمكن التحقق منها من البيانات.",
    },
    "forecast": {
        "en": "Note: forecast values are estimates from the forecast engine, not official KPIs.",
        "ar": "ملاحظة: أرقام التوقع تقدير من محرك التوقع وليست مؤشرات رسمية.",
    },
    "expected": {
        "en": "Note: expected dates may still change (for example Ramadan and Eid, until officially announced).",
        "ar": "ملاحظة: التواريخ المتوقعة قد تتغير (مثل رمضان والعيد، حتى الإعلان الرسمي).",
    },
    "inferred": {"en": "Inferred: ", "ar": "استنتاج: "},
    "cause": {
        "en": "Note: these are likely causes found in the data, not confirmed facts.",
        "ar": "ملاحظة: هذه أسباب محتملة ظهرت في البيانات وليست حقائق مؤكدة.",
    },
}


@dataclass
class Outcome:
    """What the turn learned from one tool call, for the gaps code states."""

    tool: str
    ok: bool
    status: str = "ok"
    code: str | None = None
    missing: list[str] = field(default_factory=list)  # branches without a forecast
    stale_since: str | None = None  # old data: the date it dates from


@dataclass
class Verification:
    text: str
    used: list[Evidence]
    rendered: int = 0  # numbers written from tags
    retyped: int = 0  # numbers the model typed that matched a field (rewritten from it)
    untraced: int = 0  # numbers with no source (their sentences are gone)
    segments_removed: int = 0


@dataclass
class _Allowed:
    """Numbers, dates and names that may appear without being a measure from a result."""

    small: set[int]  # the user's and the arguments' integers up to 31, and years
    branch_ids: set[str]
    identifiers: set[str]
    dates: set[str]
    months: set[tuple[int, int]]
    counts: dict[str, set[int]]
    day_counts: set[int]
    hours: set[int]
    names: set[str]  # branch names: their digits belong to the name
    hijri: set[tuple[str, str, str]]  # Hijri dates from the calendar service


def _normalize(text: str) -> str:
    """Every kind of digit becomes ASCII, so no number slips past the check in another script."""
    out = []
    for ch in text:
        if ord(ch) > 127 and unicodedata.category(ch).startswith("N"):
            value = unicodedata.numeric(ch, None)
            if value is not None:
                out.append(str(int(value)) if value == int(value) else repr(value))
                continue
        out.append(_PUNCT.get(ch, ch))
    return "".join(out)


def _allowed(
    ledger: EvidenceLedger,
    question: str,
    args: list[dict[str, Any]],
    branch_ids: list[str],
    known_dates: set[str],
    names: set[str],
) -> _Allowed:
    small: set[int] = set()
    identifiers = {t for t in ledger.identifiers if not _MONEY_CODE.search(t)}  # never an amount in disguise
    # the user's own branch ids that are codes (R2, BR-12): trusted scope, so a name even when no result names them
    identifiers |= {
        b for b in map(str, branch_ids) if identifiers_in(b) == {b} and _CODE.match(b) and not _MONEY_CODE.search(b)
    }
    dates = set(ledger.dates) | known_dates
    months: set[tuple[int, int]] = set()
    for source in [question, *(json.dumps(a, default=str, ensure_ascii=False) for a in args)]:
        text = _normalize(source)
        # the user's (or the model's) codes count as names only if they look like codes, never like amounts
        identifiers |= {t for t in identifiers_in(text) if _CODE.match(t) and not _MONEY_CODE.search(t)}
        dates.update(m.group()[:10] for m in _ISO.finditer(text))
        months.update((int(m[2]), MONTHS[m[1].lower()]) for m in _MY.finditer(text))
        for m in _NUM.finditer(text):
            v = float(m.group().replace(",", ""))
            if v.is_integer() and (v <= 31 or 1900 <= v <= 2100):
                small.add(int(v))
    months.update((int(d[:4]), int(d[5:7])) for d in dates)
    small.update(int(d[:4]) for d in dates)
    return _Allowed(
        small=small,
        branch_ids={str(b) for b in branch_ids},
        identifiers=identifiers,
        dates=dates,
        months=months,
        counts={"branch": ledger.counts["branch"] | {len(branch_ids)}, "insight": set(ledger.counts["insight"])},
        day_counts=set(ledger.day_counts),
        hours=set(ledger.hours),
        names={n for n in map(_normalize, names) if len(n) > 1 and not _LONG_NUMBER.search(n)},
        hijri={(day, _normalize(name), year) for day, name, year in ledger.hijri},
    )


def _date_known(allowed: _Allowed, day: int, month: int, year: str | None) -> bool:
    return any(int(d[5:7]) == month and int(d[8:10]) == day and (year is None or d[:4] == year) for d in allowed.dates)


_OF = r"(?:(?:of|من|شهر)\s+){0,2}"  # "1st of Ramadan", "1 من شهر رمضان"
_DAY_BEFORE = re.compile(rf"\d(?:st|nd|rd|th)?\s+{_OF}$")


def _protected(seg: str, allowed: _Allowed) -> list[tuple[int, int]]:
    """Spans whose digits belong to a known date, time, ordinal or identifier."""
    spans = [m.span() for m in _ISO.finditer(seg) if m.group()[:10] in allowed.dates]
    spans += [m.span() for m in _DMY.finditer(seg) if _date_known(allowed, int(m[1]), MONTHS[m[2].lower()], m[3])]
    spans += [m.span() for m in _MDY.finditer(seg) if _date_known(allowed, int(m[2]), MONTHS[m[1].lower()], m[3])]
    spans += [m.span() for m in _MY.finditer(seg) if (int(m[2]), MONTHS[m[1].lower()]) in allowed.months]
    ranges = [(m.span(), (m[1], m[2]), m[3], m[4]) for m in _DDMY.finditer(seg)]
    ranges += [(m.span(), (m[2], m[3]), m[1], m[4]) for m in _MDDY.finditer(seg)]
    for span, days, month, year in ranges:  # both ends must be known dates
        if all(_date_known(allowed, int(d), MONTHS[month.lower()], year) for d in days):
            spans.append(span)
    dated = [(m.start(), m.end()) for pattern in (_DMY, _MDY) for m in pattern.finditer(seg)]
    spans += [
        m.span()
        for m in _ORDINAL.finditer(seg)
        if int(m[1]) <= 31 and not any(a <= m.start() < b for a, b in dated)  # "2nd July" must be a known date
    ]
    spans += [m.span() for m in _TIME.finditer(seg) if int(m[1]) in allowed.hours]
    spans += [m.span() for m in _IDENT.finditer(seg) if m.group() in allowed.identifiers]
    spans += [m.span() for name in allowed.names for m in re.finditer(re.escape(name), seg)]
    for day, name, year in allowed.hijri:  # whole dates only
        if day:
            whole = rf"(?<!\d){day}(?:st|nd|rd|th)?\s+{_OF}{re.escape(name)}(?:\s+{year})?(?!\d)"
            spans += [m.span() for m in re.finditer(whole, seg)]
        else:  # month (or event) and year, unless another day number stands before it
            found = re.finditer(rf"{re.escape(name)}\s+{year}(?!\d)", seg)
            spans += [m.span() for m in found if not _DAY_BEFORE.search(seg[: m.start()])]
    return spans


@dataclass
class _Table:
    """A markdown table being read: its header cells and the current row's place (1 = first row under the header)."""

    header: list[str]
    row: int = 0


def _cells(line: str) -> list[tuple[int, int]]:
    """Each cell's (start, end) in a table row."""
    cells, start = [], 0
    for end in [i for i, c in enumerate(line) if c == "|"] + [len(line)]:
        cells.append((start, end))
        start = end + 1
    return cells[1:] if line.lstrip().startswith("|") else cells


def _table_spans(seg: str, table: _Table, allowed: _Allowed) -> list[tuple[int, int]]:
    """Cells that hold a branch id under "Branch", or the row's own place under "Rank"."""
    spans = []
    for (a, b), title in zip(_cells(seg), table.header, strict=False):
        cell = seg[a:b].strip(" *_`#")
        if (_BRANCH_COLUMN.fullmatch(title) and cell in allowed.branch_ids) or (
            _RANK_COLUMN.fullmatch(title) and cell == str(table.row)
        ):
            spans.append((a, b))
    return spans


def _listed_branch(before: str, value: int, allowed: _Allowed) -> bool:
    """The next id in "branches 3, 5 and ...", when every id so far is one of the user's."""
    listed = _BRANCH_LIST.search(before)
    return listed is not None and {*re.findall(r"\d+", listed[1]), str(value)} <= allowed.branch_ids


def _context_number(seg: str, start: int, end: int, value: int, allowed: _Allowed) -> bool:
    before = seg[:start]
    span = _SPAN_AFTER.match(seg, end) is not None
    users = value in allowed.small
    return (
        (str(value) in allowed.branch_ids and _BRANCH_WORD.search(before) is not None)
        or _listed_branch(before, value, allowed)
        or (0 <= value <= 31 and _DAY_LABEL.search(before) is not None)
        or (value in allowed.hours and _HOUR_WORD.search(before) is not None)
        or any(value in allowed.counts[k] and noun.match(seg, end) is not None for k, noun in _ROW_NOUNS.items())
        or (users and value <= 31 and (span or _SPAN_BEFORE.search(before) is not None))
        or (value in allowed.day_counts and span)
        or (users and value >= 1900 and _YEAR_BEFORE.search(before) is not None)
        or (value <= 50 and before.endswith("#"))
    )


def _match(
    ledger: EvidenceLedger, value: float, decimals: int, scale: float, percent: bool, money: bool
) -> Evidence | None:
    """The field this typed number states, if any: same sign (a positive number may state a fall), rounded no further
    than the decimals written; a bare small integer never rounds (so "4" is not "4.2%")."""
    tolerance = 0.5 * 10**-decimals + 1e-9 if decimals <= 2 else 1e-9
    best: tuple[float, Evidence] | None = None
    for e in ledger.entries.values():
        if (percent and e.unit not in ("pct", "")) or (money and e.unit not in ("money", "")):
            continue
        if (value < 0 <= e.display) or (scale > 1 and abs(e.display) < scale):
            continue
        rounding_bare = decimals == 0 and not (percent or money) and scale == 1 and abs(e.display) < 1000
        if rounding_bare and not float(e.display).is_integer():
            continue
        diff = abs(abs(e.display) / scale - abs(value))
        if diff <= tolerance and (best is None or diff < best[0]):
            best = (diff, e)
    return best[1] if best else None


def _drop_copies(seg: str, ledger: EvidenceLedger) -> str:
    """ "182450.0 {{ev:3}}": the model copied the value and then its tag; keep the tag only."""
    for m in reversed(list(_SENTINEL.finditer(seg))):
        e = None if m.group() == _BAD else ledger.entries.get(ord(m.group()) - _BASE)
        head = seg[: m.start()]
        copy = _COPIED_VALUE.search(head)
        if e is None or copy is None:
            continue
        digits = copy[1].replace(",", "")
        decimals = len(digits.split(".")[1]) if "." in digits else 0
        scale = 1000.0 if copy[2] else 1.0
        if abs(abs(e.display) / scale - abs(float(digits))) <= 0.5 * 10**-decimals + 1e-9:
            seg = head[: copy.start()] + seg[m.start() :]
    return seg


def _unit_fits(word: str, e: Evidence) -> bool:
    """May this written unit stand next to this field? Unknown-unit fields keep the model's word."""
    percent = re.fullmatch(_PERCENT, word, re.IGNORECASE) is not None
    if e.unit == "pct":
        return percent
    if e.unit == "money":
        return not percent and (e.currency is None or e.currency in CURRENCY_CODES.get(word, set()))
    return e.unit == ""


def _units(seg: str, start: int, end: int, e: Evidence) -> tuple[list[tuple[int, int, str]], bool]:
    """(edits that drop units that don't fit the field; whether a fitting unit is already written)."""
    edits: list[tuple[int, int, str]] = []
    written = False
    after = _UNIT_AFTER.match(seg, end)
    if after and after["unit"] in _PREFIX_CODES and _NEXT_NUMBER.match(seg, after.end("unit")):
        after = None  # "{{ev:2}} SAR {{ev:3}}": the currency belongs to the next amount
    for found, span_start in ((after, None), (_CURRENCY_BEFORE.search(seg[:start]), start)):
        if found is None:
            continue
        if _unit_fits(found["unit"], e):
            written = True
            continue
        a, b = found.start("unit"), found.end("unit")
        if span_start is not None:  # before the number: drop the word and the space after it
            b = span_start
        elif a > 0 and seg[a - 1] == " ":  # after the number: drop the space before the word
            a -= 1
        edits.append((a, b, ""))
    return edits, written


_TIME_NOUN = re.compile(
    r"\s*(?:days?|weeks?|months?|years?|hours?|يوم|ايام|اسبوع|اسابيع|شهر|شهور|اشهر|سنه|سنوات|ساعه|ساعات)(?!\w)"
)
_BRANCH_NOUN = re.compile(r"\s*(?:of (?:your|the|my) )?(?:branch|branches|فرع|فروع)(?!\w)")
_MONTH_NOUN = re.compile(
    rf"\s*(?:of\s+)?({'|'.join(sorted({normalize(m) for m in MONTHS}, key=len, reverse=True))})(?!\w)"
)
# What may follow a small number that is plain language, not a figure: "two of them", "three ideas", "five days".
_PLAIN_COUNT = re.compile(
    r"\s*(?:of|or|more|other|another|times?|ways?|things?|reasons?|steps?|actions?|options?|ideas?|points?|tips?|"
    r"questions?|days?|weeks?|months?|hours?|branch|branches|من|منهم|منها|منهن|فرع|فروع|ايام|يوم|اسابيع|اشهر|ساعات|"
    r"مرات|مره|خطوات|اسباب|افكار|نصايح|اسيله)(?!\w)"
)
_MONTH_BY_WORD = {normalize(name): number for name, number in MONTHS.items()}


def _word_supported(word: NumberWord, ledger: EvidenceLedger, allowed: _Allowed) -> bool:
    """A number written out in words needs the same source as its digits. Small ones without a unit ("one of them",
    "the two branches") are plain language."""
    value, whole = word.value, float(word.value).is_integer()
    if not word.unit:
        if value <= 1 or (value <= 10 and _PLAIN_COUNT.match(word.after)):
            return True  # "one" is a pronoun; "two of them", "five ideas" count nothing the tenant has
        if whole and (month := _MONTH_NOUN.match(word.after)):
            return _date_known(allowed, int(value), _MONTH_BY_WORD[month[1]], None)
        if whole and _TIME_NOUN.match(word.after):
            return int(value) in allowed.small | allowed.day_counts
        if whole and _BRANCH_NOUN.match(word.after):
            return int(value) in allowed.counts["branch"] | {len(allowed.branch_ids)}
    for scale in (1_000_000.0, 1_000.0, 1.0):  # "two hundred thousand" is rounded to thousands, like "200K"
        if value >= scale and (value / scale).is_integer():
            return _match(ledger, value / scale, 0, scale, word.unit == "percent", word.unit == "money") is not None
    return _match(ledger, value, 1, 1.0, word.unit == "percent", word.unit == "money") is not None


_BEFORE_SUFFIX = re.compile(r"_(?:compare|before|previous|prev|last_year)$")
_RATIO_TOLERANCE = 0.1  # "half" holds for 45-55 %, "doubled" for x1.8-x2.2


def _measure(path: str) -> tuple[str, bool]:
    """(the measure a field holds, whether it is the earlier period's value): net_sales_compare is the "before" of
    net_sales, and total_net_sales is net_sales for all branches."""
    key = path.rsplit("/", 1)[-1]
    return _BEFORE_SUFFIX.sub("", key).removeprefix("total_"), _BEFORE_SUFFIX.search(key) is not None


def _near(value: float, want: float) -> bool:
    return abs(value - want) <= _RATIO_TOLERANCE * abs(want)


# The measure a sentence names, matched on normalize()d text -> the words its fields carry. A ratio in words is checked
# only against fields of the measure named; a field that names none of these (share_pct) stays a candidate.
_NAMED_MEASURES = {
    "waste": (re.compile(r"\bwast(?:e|ed|age)\b|هدر"), ("waste",)),
    "overtime": (re.compile(r"\bover ?time\b|اوفر ?تايم|(?:ساعات|وقت|عمل|دوام) (?:ال)?اضافي"), ("overtime",)),
    "labour": (re.compile(r"\blabou?r\b|\bstaff(?:ing)?\b|\bpayroll\b|عماله|موظفين"), ("labour",)),
    "sales": (re.compile(r"\bsales\b|\brevenue\b|\bturnover\b|مبيعات|ايراد"), ("sales",)),
    "profit": (re.compile(r"\bprofits?\b|(?<!\w)(?:ال)?(?:ربح|ارباح)"), ("profit",)),
    "price": (re.compile(r"\bprices?\b|\bunit costs?\b|سعر|اسعار"), ("price", "unit_cost")),
    "orders": (re.compile(r"\borders?\b|\btransactions\b|طلبات"), ("orders",)),
}


def _measures_named(seg: str) -> set[str]:
    text = normalize(seg)
    return {name for name, (pattern, _) in _NAMED_MEASURES.items() if pattern.search(text)}


def _of_another_measure(key: str, named: set[str]) -> bool:
    """The field holds a known measure, and not one the sentence names."""
    holds = {name for name, (_, stems) in _NAMED_MEASURES.items() if any(s in key for s in stems)}
    return bool(named) and bool(holds) and not holds & named


def _relative_supported(claim: RelativeClaim, ledger: EvidenceLedger, named: set[str] | None = None) -> bool:
    """A ratio in words holds only if this turn's results show it: a share or change in percent ("half" = 50 %,
    "doubled" = +100 %), or two values of the same measure in that ratio. A share is one value over another (a branch
    over the total); a change is a value over its own earlier value in the same row, never the other way round, and
    never a ratio of two different measures."""
    factor, change = claim.factor, claim.kind == "change"
    target = (factor - 1) * 100 if change else factor * 100
    entries = [e for e in ledger.entries.values() if not _of_another_measure(e.path.rsplit("/", 1)[-1], named or set())]
    for e in entries:
        key = e.path.rsplit("/", 1)[-1]
        if (
            e.unit == "pct"
            and any(w in key for w in ("change", "growth", "delta")) == change
            and _near(e.display, target)
        ):
            return True
    values = [(e, *_measure(e.path)) for e in entries if e.unit != "pct" and e.value and "change" not in e.path]
    for a, measure, a_before in values:
        for b, other, b_before in values:
            if a is b or measure != other or a.unit != b.unit or a.value / b.value <= 0:
                continue
            if change and not a_before and b_before and a.path.rsplit("/", 1)[0] == b.path.rsplit("/", 1)[0]:
                if _near(a.value / b.value, factor):
                    return True
            if not change and not a_before and not b_before and _near(a.value / b.value, factor):
                return True
    return False


def _check(
    seg: str, ledger: EvidenceLedger, allowed: _Allowed, lang: str, table: _Table | None = None
) -> tuple[str | None, list[Evidence], int, int, int]:
    """One sentence: (its text, or None to remove it; evidence used; rendered; retyped; untraced)."""
    if re.search(r"\{\{\s*ev", seg, re.IGNORECASE):  # a malformed tag
        return None, [], 0, 0, 1
    seg = _drop_copies(seg, ledger)
    edits: list[tuple[int, int, str]] = []
    used: list[Evidence] = []
    rendered = retyped = untraced = 0
    protected = _protected(seg, allowed) + (_table_spans(seg, table, allowed) if table else [])
    for m in _NUM.finditer(seg):
        start, end = m.span()
        if any(a <= start and end <= b for a, b in protected):
            continue
        negative = start > 0 and seg[start - 1] == "-" and not (start > 1 and seg[start - 2].isalnum())  # "Branch-3"
        start -= 1 if negative else 0
        digits = m.group().replace(",", "")
        value = -float(digits) if negative else float(digits)
        decimals = len(digits.split(".")[1]) if "." in digits else 0
        suffix = _SUFFIX.match(seg, end)
        scale = 1.0
        if suffix:
            scale, end = (1_000.0 if suffix["k"] else 1_000_000.0), suffix.end()
        percent = _PERCENT_AFTER.match(seg, end) is not None
        currency_before = _CURRENCY_BEFORE.search(seg[:start]) is not None
        money = currency_before or _CURRENCY_AFTER.match(seg, end) is not None
        before, after = seg[start - 1 : start], seg[end : end + 1]
        glued = (before.isascii() and (before.isalpha() or before == "_")) or (
            after.isascii() and after.isalpha() and not suffix
        )
        if glued and not money:
            untraced += 1
            continue
        bare = not (suffix or percent or money or decimals)
        if bare and _context_number(seg, start, end, int(value), allowed):
            continue
        e = _match(ledger, value, decimals, scale, percent, money)
        if e is None:
            untraced += 1
            continue
        unit_edits, written = _units(seg, start, end, e)
        wrong_currency = e.unit == "money" and bool(unit_edits) and not written  # write the data's instead
        shown = render(e, lang, with_unit=wrong_currency, magnitude=value >= 0 and e.display < 0)
        edits.extend(unit_edits)
        edits.append((start, end, shown))
        used.append(e)
        retyped += 1
    for m in _SENTINEL.finditer(seg):
        e = None if m.group() == _BAD else ledger.entries.get(ord(m.group()) - _BASE)
        if e is None or _SCALE_AFTER.match(seg, m.end()):  # "{{ev:1}} million" would say another number
            untraced += 1
            continue
        unit_edits, written = _units(seg, m.start(), m.end(), e)
        edits.extend(unit_edits)
        edits.append((m.start(), m.end(), render(e, lang, with_unit=not written)))
        used.append(e)
        rendered += 1
    for word in number_words(seg):
        if not _word_supported(word, ledger, allowed):
            untraced += 1
    for claim in relative_claims(seg):  # "half the sales", "اتضاعفت": checked like a number
        if not _relative_supported(claim, ledger, _measures_named(seg)):
            untraced += 1
    if untraced:
        return None, [], 0, 0, untraced
    return _apply(seg, edits), used, rendered, retyped, 0


def _apply(seg: str, edits: list[tuple[int, int, str]]) -> str:
    """Apply number rewrites and unit deletions. A deletion never cuts into a written number, overlapping deletions
    merge, and two written numbers never fuse."""
    numbers = sorted(e for e in edits if e[2])
    deletions: list[tuple[int, int, str]] = []
    for a, b, _ in sorted(e for e in edits if not e[2]):
        for start, end, _new in numbers:
            if a < end and start < b:
                a, b = (a, min(b, start)) if a < start else (max(a, end), b)
        if a >= b:
            continue
        if deletions and a <= deletions[-1][1]:
            deletions[-1] = (deletions[-1][0], max(deletions[-1][1], b), "")
        else:
            deletions.append((a, b, ""))
    for start, end, new in sorted(numbers + deletions, reverse=True):
        seg = seg[:start] + (f"{_OPEN}{new}{_CLOSE}" if new else "") + seg[end:]
    seg = re.sub(rf"(?<=[\d.,%]){_OPEN}|(?<={_CLOSE}){_OPEN}", " ", seg)
    seg = re.sub(rf"{_CLOSE}(?=\d)", " ", seg)
    seg = re.sub(rf"(?<=SAR|USD|AED|EGP|KWD|QAR|OMR|BHD|JOD){_OPEN}", " ", seg)
    return seg.replace(_OPEN, "").replace(_CLOSE, "")


def verify(
    text: str,
    ledger: EvidenceLedger,
    *,
    lang: str,
    question: str,
    args: list[dict[str, Any]],
    branch_ids: list[str],
    known_dates: set[str] | None = None,
    names: set[str] | None = None,
) -> Verification:
    # the model cannot forge a tag stand-in or a number boundary
    text = re.sub("[\x00-\x08]", "", _SENTINEL.sub("", _normalize(text)))
    text = _TAG.sub(
        lambda m: chr(_BASE + ref) if (ref := int(m[1] or m[2])) in ledger.entries and ref < 0x1800 else _BAD, text
    )
    allowed = _allowed(ledger, question, args, branch_ids, known_dates or set(), names or set())
    result = Verification(text="", used=[])
    lines: list[str] = []
    table: _Table | None = None
    for line in text.split("\n"):
        if line.count("|") < 2:
            table = None
        elif table is None:
            table = _Table([line[a:b].strip(" *_`") for a, b in _cells(line)])
        elif not _TABLE_RULE.fullmatch(line):
            table.row += 1
        marker = _MARKER.match(line)
        prefix = marker.group() if marker else ""
        body = line[len(prefix) :]
        if not body.strip():
            lines.append(line)
            continue
        kept = []
        for seg in [body] if table else _SENTENCE.split(body):
            new, used, rendered, retyped, untraced = _check(seg, ledger, allowed, lang, table)
            result.untraced += untraced
            if new is None:
                result.segments_removed += 1
                continue
            kept.append(new)
            result.used.extend(e for e in used if e not in result.used)
            result.rendered += rendered
            result.retyped += retyped
        if kept:
            lines.append(prefix + " ".join(kept))
    result.text = re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()
    return result


def _label_inferences(text: str, lang: str) -> str:
    lines = []
    for line in text.split("\n"):
        marker = _MARKER.match(line)
        prefix = marker.group() if marker else ""
        body = line[len(prefix) :]
        if _CAUSAL.search(body) and not _LABELLED.match(body) and not _CANNOT.search(body):
            body = TEXT["inferred"][lang] + body
        lines.append(prefix + body)
    return "\n".join(lines)


def _say(lang: str, english: str, arabic: str) -> str:
    return arabic if lang == "ar" else english


def _gap(o: Outcome, lang: str) -> str | None:
    en, ar = TOPICS.get(o.tool, ("the data", "البيانات"))
    topic = ar if lang == "ar" else en
    if not o.ok:
        if o.code == "not_available":
            return _say(lang, f"Not available yet: {topic}.", f"غير متاح حاليًا: {topic}.")
        if o.code in ("permission_denied", "upstream_denied", "out_of_scope"):
            return _say(
                lang,
                f"Unknown: you don't have access to {topic} for this request.",
                f"غير معروف: ليست لديك صلاحية الوصول إلى {topic} في هذا الطلب.",
            )
        if o.code == "result_too_large":
            return _say(
                lang,
                f"Unknown: {topic} was too large; ask for one branch or a shorter period.",
                f"غير معروف: {topic} أكبر من اللازم؛ اطلب فرعًا واحدًا أو فترة أقصر.",
            )
        if o.code == "scope_violation":
            return _say(
                lang,
                f"Unknown: {topic} was withheld because it held data outside your access.",
                f"غير معروف: تم حجب {topic} لأنها تحتوي بيانات خارج صلاحيتك.",
            )
        return _say(lang, f"Unknown: {topic} could not be fetched.", f"غير معروف: تعذر الحصول على {topic}.")
    if o.status == "no_data":
        return _say(lang, f"Unknown: no data for {topic}.", f"غير معروف: لا توجد بيانات عن {topic}.")
    if o.status == "insufficient":
        return _say(lang, f"Unknown: not enough history for {topic}.", f"غير معروف: التاريخ غير كافٍ لحساب {topic}.")
    if o.status == "partial" and o.missing:
        branches = ", ".join(o.missing)
        many = len(o.missing) > 1
        what, what_ar = ("calendar data", "تقويم") if o.tool == "get_calendar_context" else ("forecast", "توقع")
        return _say(
            lang,
            f"Incomplete: no {what} for branch{'es' if many else ''} {branches}.",
            f"غير مكتمل: لا يوجد {what_ar} {'للفروع' if many else 'للفرع'} {branches}.",
        )
    if o.status == "partial":
        return _say(lang, f"Incomplete: {topic} is missing some data.", f"غير مكتمل: بعض بيانات {topic} ناقصة.")
    return None


def _stale(o: Outcome, lang: str) -> str | None:
    if not o.ok or o.stale_since is None:
        return None
    if o.tool == "get_forecast":
        return _say(
            lang,
            f"Note: the forecast was issued on {o.stale_since} and may be out of date.",
            f"ملاحظة: التوقع صادر بتاريخ {o.stale_since} وقد يكون قديمًا.",
        )
    return _say(
        lang,
        f"Note: the latest insights cover up to {o.stale_since}.",
        f"ملاحظة: أحدث الملاحظات تغطي حتى {o.stale_since}.",
    )


def _old_data(stale_data: dict[str, str], lang: str) -> list[str]:
    by_date: dict[str, list[str]] = {}
    for branch, until in sorted(stale_data.items()):
        by_date.setdefault(until, []).append(branch)
    return [
        _say(
            lang,
            f"Note: data is complete only until {until} for branch{'es' if len(b) > 1 else ''} {', '.join(b)}.",
            f"ملاحظة: البيانات مكتملة حتى {until} فقط {'للفروع' if len(b) > 1 else 'للفرع'} {', '.join(b)}.",
        )
        for until, b in by_date.items()
    ]


CAUSE_TOOLS = frozenset({"get_root_causes", "investigate"})  # likely causes, never facts
_BASIS = {"en": "Basis", "ar": "الأساس"}
_PERIODS = {  # the tools' period names (agent/tools/catalog.py), as the user reads them; a month or a range stays
    "today": ("today", "اليوم"),
    "yesterday": ("yesterday", "أمس"),
    "this_week": ("this week", "هذا الأسبوع"),
    "last_week": ("last week", "الأسبوع الماضي"),
    "this_month": ("this month", "هذا الشهر"),
    "last_month": ("last month", "الشهر الماضي"),
}


def _ranges(points: list[Evidence], used: list[Evidence], ledger: EvidenceLedger, lang: str) -> list[str]:
    """A forecast is never a single number: where the answer states a point without its range, code adds the range."""
    shown = {e.path for e in used}
    lines = []
    for e in points:
        if not e.path.endswith("/point"):
            continue
        base = e.path.removesuffix("point")
        low, high = (next((x for x in ledger.entries.values() if x.tool == e.tool and x.path == base + k), None)
                     for k in ("lower", "upper"))  # fmt: skip
        if low is None or high is None or (base + "lower" in shown and base + "upper" in shown):
            continue
        where = ", ".join(x for x in (f"{e.branch_id}" if e.branch_id else "", e.period or "") if x)
        lines.append(
            _say(
                lang,
                f"Forecast range{f' ({where})' if where else ''}: {render(low, lang)} to {render(high, lang)}.",
                f"نطاق التوقع{f' ({where})' if where else ''}: من {render(low, lang)} إلى {render(high, lang)}.",
            )
        )
    return lines[:3]


def _basis(used: list[Evidence], until: dict[str, str], lang: str) -> str:
    """One line under every answer that used data: which branches and periods the figures cover, how far the data
    reaches and, for a forecast, when it was run. Written by code from the evidence, so a model cannot omit it."""
    data = [e for e in used if e.tool != "get_calendar_context"]
    if not data:
        return ""
    branches = sorted({e.branch_id for e in data if e.branch_id})
    periods = list(dict.fromkeys(e.period for e in data if e.period))[:3]
    ends = [until[b] for b in (branches or list(until)) if b in until]
    runs = sorted({e.as_of for e in data if e.tool == "get_forecast" and e.as_of})
    where = ", ".join(branches)
    parts = [
        _say(lang, f"branch {where}" if len(branches) == 1 else f"branches {where}" if branches else "your branches",
             f"الفرع {where}" if len(branches) == 1 else f"الفروع {where}" if branches else "فروعك"),
        *([", ".join(_say(lang, *_PERIODS.get(p, (p, p))) for p in periods)] if periods else []),
        _say(lang, f"data until {min(ends)}", f"البيانات حتى {min(ends)}") if ends
        else _say(lang, "data end date unknown", "تاريخ انتهاء البيانات غير معروف"),
        *([_say(lang, f"forecast run {runs[-1]}", f"تاريخ تشغيل التوقع {runs[-1]}")] if runs else []),
    ]  # fmt: skip
    return f"{_BASIS[lang]}: " + "; ".join(parts) + "."


_SAYS_EXPECTED = re.compile(r"\bexpected\b|متوقع|يتوقع|يُتوقع", re.IGNORECASE)


def compose(
    v: Verification,
    ledger: EvidenceLedger,
    outcomes: list[Outcome],
    *,
    lang: str,
    stale_data: dict[str, str] | None = None,
    data_until: dict[str, str] | None = None,
) -> str:
    """The reply: the verified text with inferences labelled, then what code knows is missing or must be shown, and
    the basis of every figure: its branch, period, the data's end date and the forecast's run time."""
    body = _label_inferences(v.text, lang) if v.text else ""
    parts: list[str] = []
    if body:
        parts.append(body)
        if v.segments_removed:
            parts.append(TEXT["removed"][lang])
    elif v.segments_removed:
        parts.append(TEXT["unverified"][lang])
    answered = {o.tool for o in outcomes if o.ok}
    for o in outcomes:
        if o.tool == DRAFT and not o.ok:
            continue  # what became of a draft is said once, by the turn (agent/loop.py draft_note)
        lines = [None if not o.ok and o.tool in answered else _gap(o, lang), _stale(o, lang)]
        parts.extend(line for line in lines if line and line not in parts)
    if stale_data and answered - {"get_calendar_context"}:  # only when this answer used the branches' data
        parts.extend(_old_data(stale_data, lang))
    if any(name in body for name in ledger.expected) and not _SAYS_EXPECTED.search(body):
        parts.append(TEXT["expected"][lang])
    forecast = [e for e in v.used if e.tool == "get_forecast"]
    if forecast:
        note = TEXT["forecast"][lang]
        label = forecast[0].label
        if label and label not in body:
            shown = LABEL_AR.get(label, label) if lang == "ar" else label
            if shown not in body:
                note = f"{note} ({shown})"
        parts.append(note)
        parts.extend(_ranges(forecast, v.used, ledger, lang))
    if answered & CAUSE_TOOLS:
        parts.append(TEXT["cause"][lang])
    basis = _basis(v.used, data_until or {}, lang)
    if basis:
        parts.append(basis)
    return "\n".join(parts)
