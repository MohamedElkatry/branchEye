"""Words as the code reads them: one spelling per word, and numbers written out ("خمسة وعشرين بالمئة", "two hundred
thousand riyals"). The verifier checks written-out numbers like digits (agent/verify.py) and the action policy accepts
them as quantities (agent/actions.py)."""

from __future__ import annotations

import re
from dataclasses import dataclass

_ALEF = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ى": "ي", "ة": "ه", "ـ": None, "،": ",", "؟": "?", "’": "'"})
_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")
_TASHKEEL = re.compile("[ً-ْ]")


def normalize(text: str) -> str:
    """One spelling per word: Arabic letter forms and digits, no diacritics, lower case."""
    return _TASHKEEL.sub("", text).translate(_ALEF).translate(_DIGITS).lower()


def _table(rows: str) -> dict[str, float]:
    return {word: float(row.split()[0]) for row in rows.strip().splitlines() for word in row.split()[1:]}


# Spellings after normalize(): formal, Gulf and Egyptian
_PLAIN = _table("""
0 zero صفر
1 one واحد واحده
2 two اثنين اثنان اثنتين اثنتان اتنين تنتين ثنتين
3 three ثلاثه ثلاث تلاته تلات
4 four اربعه اربع
5 five خمسه خمس
6 six سته ست
7 seven سبعه سبع
8 eight ثمانيه ثماني ثمان تمانيه تمن تمان
9 nine تسعه تسع
10 ten عشره عشر
11 eleven احدعشر حداشر احدعش
12 twelve اثناعشر اثنيعشر اتناشر اثنعش
13 thirteen ثلاثهعشر تلتاشر ثلطعش
14 fourteen اربعهعشر اربعتاشر اربعطعش
15 fifteen خمسهعشر خمستاشر خمسطعش
16 sixteen ستهعشر ستاشر سطعش
17 seventeen سبعهعشر سبعتاشر سبعطعش
18 eighteen ثمانيهعشر تمنتاشر ثمنطعش
19 nineteen تسعهعشر تسعتاشر تسعطعش
20 twenty عشرين عشرون
30 thirty ثلاثين ثلاثون تلاتين
40 forty fourty اربعين اربعون
50 fifty خمسين خمسون
60 sixty ستين ستون
70 seventy سبعين سبعون
80 eighty ثمانين ثمانون تمانين
90 ninety تسعين تسعون
200 مئتين مئتان مائتين مائتان ميتين
300 ثلاثمئه ثلاثمائه ثلثميه تلتميه
400 اربعمئه اربعمائه اربعميه ربعميه
500 خمسمئه خمسمائه خمسميه خمسميت
600 ستمئه ستمائه ستميه
700 سبعمئه سبعمائه سبعميه
800 ثمانمئه ثمانمائه ثمانميه ثمانيمئه تمنميه
900 تسعمئه تسعمائه تسعميه
2000 الفين الفان
2000000 مليونين مليونان
""")
_SCALE = _table("""
100 hundred مئه مائه ميه ميت
1000 thousand الف الاف
1000000 million مليون ملايين
1000000000 billion مليار مليارات
""")
_TEEN = re.compile(r"\b(احدي?|اثنا|اثني|ثلاثه?|اربعه?|خمسه?|سته?|سبعه?|ثمانيه?|تسعه?) (?:عشره|عشر)\b")
_WORD = re.compile(r"[^\W\d_]+")
_PERCENT = re.compile(r"\s*(?:%|per ?cent\b|(?:بال|في ال)(?:مئه|مائه|ميه)(?!\w))")
_MONEY = re.compile(r"\s*(?:sar|usd|aed|egp|kwd|qar|omr|bhd|jod|riyals?|dollars?|dirhams?|pounds?|dinars?|ريال|ريالات|دولار|درهم|دراهم|جنيه|دينار|ر\.س)(?!\w)")  # fmt: skip # noqa: E501
_COUNT = re.compile(r"\s*(?:orders?|units?|items?|sales|customers?|points?|طلبات|طلب|طلبيه|وحده|وحدات|قطعه|قطع|عميل|عملاء|نقطه|نقاط)(?!\w)")  # fmt: skip # noqa: E501
_HALF = re.compile(r"\s+(?:and a half|ونصف|ونص)(?!\w)")
_NOT_NUMBERS = re.compile(r"(?<!\w)(?:بال|في ال|ب|في )(?:مئه|مائه|ميه)(?!\w)|\bper cent\b")


@dataclass(frozen=True)
class NumberWord:
    value: float
    unit: str  # percent | money | count | ""
    start: int  # in the normalized text
    end: int
    after: str  # the normalized text that follows


def number_words(text: str) -> list[NumberWord]:
    """Every number written out in words. `text` is normalized here."""
    text = normalize(text)
    # "ثلاثه عشر" is one word, kept the same length so positions hold
    joined = _TEEN.sub(
        lambda m: re.sub(r"احدي", "احد", m[0]).replace(" ", "").replace("عشره", "عشر").ljust(len(m[0])), text
    )
    plain = joined
    joined = _NOT_NUMBERS.sub(lambda m: "\x01" * len(m[0]), joined)
    found: list[NumberWord] = []
    total = current = 0.0
    start = end = 0
    last = 0.0
    size = 0  # words in the number being read
    scaled = False

    def close() -> None:
        nonlocal total, current, size, scaled
        if size:
            value = total + current
            if half := _HALF.match(plain, end):
                value += 0.5 * next(s for s in (1e9, 1e6, 1e3, 100.0, 1.0, 0.0) if last >= s or not s)
            stop = half.end() if half else end
            unit = next(
                (n for n, p in (("percent", _PERCENT), ("money", _MONEY), ("count", _COUNT)) if p.match(plain, stop)),
                "",
            )
            if not (size == 1 and scaled and not unit):  # "ألف شكر", "a million reasons": a scale alone is not a figure
                found.append(NumberWord(value, unit, start, stop, plain[stop:]))
        total = current = 0.0
        size, scaled = 0, False

    for m in _WORD.finditer(joined):
        word, linked = m.group(), False
        if word == "and" and size:
            continue
        if word not in _PLAIN and word not in _SCALE and word[0] == "و" and (word[1:] in _PLAIN or word[1:] in _SCALE):
            word, linked = word[1:], True
        value = _PLAIN.get(word, _SCALE.get(word))
        gap = joined[end : m.start()] if size else ""
        if value is None or (size and not re.fullmatch(r"[\s-]*(?:and\s+)?", gap)):
            close()
            if value is None:
                continue
        said_and = linked or "and" in gap
        is_scale = word in _SCALE
        if size:
            tens_unit = (last < 10 <= value < 100 and value % 10 == 0 and linked) or (
                20 <= last < 100 and value < 10 and not said_and
            )
            fits = is_scale if not linked else value < last
            if not (fits or tens_unit or (last >= 100 and value < last)):
                close()
        if not size:
            if is_scale and re.search(r"\d\s*$", text[: m.start()]):
                continue  # "182 ألف": digits, read by the verifier's own pattern
            start = m.start() + linked
        if is_scale and value >= 1000:
            total, current = total + (current or 1) * value, 0.0
        elif is_scale:
            current = (current or 1) * value
        elif value >= 1000:
            total += value
        else:
            current += value
        scaled = scaled or is_scale
        size, last, end = size + 1, value, m.end()
    close()
    return found


# ---------------------------------------------------------------- relative claims ("half the sales", "doubled")
# A ratio said in words is a number too: the verifier checks it against the results like digits (agent/verify.py).
# kind "share": a part of a whole ("half the sales", "نص المبيعات"); kind "change": now against before ("doubled",
# "اتضاعفت", "fell by half", "نزلت للنص"). Matched after normalize().
_METRIC = (
    r"(?:total |net |gross )?(?:sales|revenue|orders|profits?|income|customers|transactions"
    r"|traffic|costs?|spend|turnover)"
)
_METRIC_AR = r"(?:ال)?(?:مبيعات|ايرادات|طلبات|ارباح|ربح|دخل|عملاء|زبائن|تكاليف|تكلفه|مصاريف|مصروفات)"
_MULTIPLE = r"(\d+(?:\.\d+)?|two|three|four|five|ten|اثنين|ثلاث|ثلاثه|اربع|اربعه|خمس|خمسه|عشر|عشره)"
_RELATIVE: list[tuple[re.Pattern[str], str, float | None]] = [
    (re.compile(r"\bdoubl(?:e|ed|es|ing)\b|\btwice\b"), "change", 2.0),
    (re.compile(r"\btripl(?:e|ed|es|ing)\b|\bthrice\b"), "change", 3.0),
    (re.compile(r"\bquadrupl(?:e|ed|es|ing)\b"), "change", 4.0),
    (re.compile(r"\bhalv(?:ed|ing|es)\b|\b(?:by|in|to) half\b"), "change", 0.5),
    (
        re.compile(
            r"\bhalf (?:of )?(?:what (?:it|they) (?:was|were)|last (?:day|week|month|year)|the previous|before)\b"
        ),
        "change",
        0.5,
    ),
    (
        re.compile(rf"\bhalf (?:of )?(?:the |your |its |their |our |all )?{_METRIC}\b|\bhalf as (?:much|many)\b"),
        "share",
        0.5,
    ),
    (re.compile(rf"\b(?:a|one) third (?:of )?(?:the |your |its |their |our |all )?{_METRIC}\b"), "share", 1 / 3),
    (re.compile(rf"\b(?:a|one) quarter (?:of )?(?:the |your |its |their |our |all )?{_METRIC}\b"), "share", 0.25),
    (
        # "3 times as much", "five-fold": not "opened 3 times", which counts events
        re.compile(
            rf"(?<!\w){_MULTIPLE}[\s-]*(?:times (?:as|more|higher|bigger|larger|the|what)|fold)\b"
            rf"|(?<!\w){_MULTIPLE}\s+اضعاف(?!\w)"
        ),
        "change",
        None,
    ),
    (re.compile(r"(?<!\w)\w*ضاعف\w*|(?<!\w)(?:ال|بال|لل|و)?ضعف(?:ين|ان)?(?!\w)"), "change", 2.0),
    (re.compile(r"(?:زاد|زادت|ارتفع|ارتفعت|يزيد|تزيد)\s+(?:ب)?مرتين(?!\w)"), "change", 2.0),
    (re.compile(r"(?<!\w)(?:الي|لل|بال|ب)\s*(?:ال)?(?:نصف|نص)(?!\w)"), "change", 0.5),
    (re.compile(rf"(?<!\w)(?:ال|و)?(?:نصف|نص)\s+{_METRIC_AR}(?!\w)"), "share", 0.5),
    (re.compile(rf"(?<!\w)(?:ال|و)?ثلث\s+{_METRIC_AR}(?!\w)"), "share", 1 / 3),
    (re.compile(rf"(?<!\w)(?:ال|و)?ربع\s+{_METRIC_AR}(?!\w)"), "share", 0.25),
]
_MULTIPLES = {"two": 2.0, "three": 3.0, "four": 4.0, "five": 5.0, "ten": 10.0} | {
    w: _PLAIN[w] for w in ("اثنين", "ثلاث", "ثلاثه", "اربع", "اربعه", "خمس", "خمسه", "عشر", "عشره")
}


@dataclass(frozen=True)
class RelativeClaim:
    factor: float  # 0.5 for "half", 2 for "doubled"
    kind: str  # share | change
    phrase: str


def relative_claims(text: str) -> list[RelativeClaim]:
    """Every ratio said in words. `text` is normalized here; overlapping phrases count once."""
    text = normalize(text)
    found: list[RelativeClaim] = []
    taken: list[tuple[int, int]] = []
    for pattern, kind, factor in _RELATIVE:
        for m in pattern.finditer(text):
            if any(a < m.end() and m.start() < b for a, b in taken):
                continue
            value = factor
            if value is None:
                word = next(g for g in m.groups() if g)
                value = _MULTIPLES.get(word) or float(word)
            taken.append(m.span())
            found.append(RelativeClaim(value, kind, m.group()))
    return found
