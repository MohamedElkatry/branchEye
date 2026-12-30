# ruff: noqa: E501  (word lists read better on one line)
"""The time a question names, as the tools take it: one of their five periods, or YYYY-MM-DD..YYYY-MM-DD. Code reads it
from the words, because the model's form holds only the five periods and answers "in October" with another month.

A time without clear dates (a weekend, Ramadan, "the first week of December") is UNKNOWN and days to come are FUTURE: the
answer says so and never shows another period's figures instead."""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from contextvars import ContextVar
from dataclasses import dataclass, field, replace
from datetime import date, timedelta

from agent.router import MONTHS
from agent.words import normalize, number_words

UNKNOWN, FUTURE = "?", "future"
YEAR_AGO, PREVIOUS = "year_ago", "previous"  # what a period is compared with, by its relation to that period
DAY = timedelta(days=1)
Days = tuple[date, date]  # the first and the last
# The tenant's first day of the week (C-073; owner, 29 Dec 2026: Saturday, Sunday or Monday, Sunday by default). The Hybrid
# sets WEEK for each turn from UserContext.week_start; WEEK_START is the default when nothing is set.
WEEK_STARTS = {"monday": 0, "saturday": 5, "sunday": 6}  # date.weekday() of the first day
WEEK_START = "sunday"
WEEK: ContextVar[str | None] = ContextVar("week_start", default=None)


def span(period: str, today: str, week_start: str | None = None) -> Days:
    """The first and last day of a period. A week starts on `week_start`, else the turn's WEEK, else WEEK_START; an
    unknown day is a KeyError."""
    now = date.fromisoformat(today)
    weekday = WEEK_STARTS[week_start or WEEK.get() or WEEK_START]
    monday, first = now - timedelta(days=(now.weekday() - weekday) % 7), now.replace(day=1)  # the week's first day
    named = {
        "today": (now, now),
        "this_week": (monday, now),
        "last_week": (monday - 7 * DAY, monday - DAY),
        "this_month": (first, now),
        "last_month": (month_start(now, -1), first - DAY),
    }
    if period in named:
        return named[period]
    if re.fullmatch(r"\d{4}-\d{2}", period):
        first = date.fromisoformat(f"{period}-01")
        return first, month_start(first, 1) - DAY
    begins, _, ends = period.partition("..")
    return date.fromisoformat(begins), date.fromisoformat(ends or begins)


def month_start(day: date, n: int = 0) -> date:
    """The first day of the month n months after this day's."""
    at = day.year * 12 + day.month - 1 + n
    return date(at // 12, at % 12 + 1, 1)


# ---------------------------------------------------------------- what a period is compared with
def days_before(period: str, start: date, stop: date) -> Days:
    """As many days of the period before. From the first of a month on, they are the month before's (all of it for a whole
    month); one day or this week has the same weekdays a week before; any other days have the ones just before them."""
    length = stop - start
    if start.day == 1 and (period == "this_month" or length >= 7 * DAY):
        was = month_start(start, (start.year - stop.year) * 12 + start.month - stop.month - 1)
        return was, start - DAY if (stop + DAY).day == 1 else min(was + length, start - DAY)
    if period == "this_week" or not length:
        return start - 7 * DAY, stop - 7 * DAY
    return start - length - DAY, start - DAY


def year_before(period: str, start: date, stop: date) -> Days:
    """The same dates a year before; for less than a week, the same weekdays."""
    if stop - start < 7 * DAY and period != "this_month":
        return start - 364 * DAY, stop - 364 * DAY
    first, last = (d.replace(year=d.year - 1, day=28 if (d.month, d.day) == (2, 29) else d.day) for d in (start, stop))
    return first, last


def equal_days(
    period: str, against: str | None, today: str, last: date, week_start: str | None = None
) -> tuple[Days, Days] | None:
    """The days to compare: the period's up to `last`, the last complete one, and as many of what it is compared with.
    27 days of December against all of November read as a fall of a tenth. None: no complete day yet."""
    start, end = span(period, today, week_start)
    stop = min(end, last)
    if stop < start:
        return None
    if against in (None, PREVIOUS):
        return (start, stop), days_before(period, start, stop)
    if against == YEAR_AGO:
        return (start, stop), year_before(period, start, stop)
    was, until = span(str(against), today, week_start)
    ended = min(until, last)
    if ended < was:
        return None
    if max(end, until) >= date.fromisoformat(today) or (stop, ended) != (end, until):  # one of the two is not over
        length = min(stop - start, ended - was)
        stop, ended = start + length, was + length
    return (start, stop), (was, ended)


# ---------------------------------------------------------------- the words, after normalize() and with numbers as digits
_M = "|".join(sorted(MONTHS, key=len, reverse=True))
_TH = r"(?:st|nd|rd|th)?"
_PRE = r"(?<!\w)[وف]?(?:لل|[بكل]?ال|[بكل])?"  # what Arabic writes onto a word: «بنوفمبر»
_AGO = r"(?:اللي\s+)?(?:فات(?:ت|وا?)?|راح(?:ت|وا?)?|عد(?:ي|ت|وا?)|(?:ال)?(?:ماضي(?:ه|ين)?|فايت(?:ه|ين)?|سابق(?:ه|ين)?|منصرمه?))(?!\w)"
_AHEAD = r"(?:اللي\s+)?(?:ال)?(?:جاي(?:ه|ين)?|قادم(?:ه|ين)?|مقبل(?:ه|ين)?)(?!\w)"
_NOW = r"(?:ده|دا|دي|هذا|هذي|هذه|(?:ال)?حاليه?|(?:ال)?جاريه?)(?!\w)"
_AR = {"week": "اسبوع", "month": "شهر", "quarter": "ربع", "year": "(?:سنه|عام)"}
_UNIT_OF = {
    "day": r"days?|يوم|ايام",
    "week": r"weeks?|اسبوع|اسابيع",
    "month": r"months?|شهر|شهور|اشهر",
    "quarter": r"quarters?",
    "year": r"years?|سنه|سنين|سنوات",
}
_U = "|".join(_UNIT_OF.values())
_YEAR = (
    r"(?:(?:,\s*|\s+)(?:of\s+|(?:من\s+)?(?:عام|سنه)\s+)?(?P<year>20\d\d)(?!\d)"
    rf"|\s+(?P<year_ago>(?:of\s+)?last\s+year\b|(?:من\s+|في\s+)?(?:ال)?(?:سنه|عام)\s+{_AGO}))?"
)
_ORDINALS = {"first": 1, "اول": 1, "second": 2, "ثاني": 2, "تاني": 2, "third": 3, "ثالث": 3, "تالت": 3, "fourth": 4, "رابع": 4, "اخير": 4}  # fmt: skip
_NTH = r"(?:ثاني|تاني|ثالث|تالت|رابع|اخير)"
WEEKDAYS = {
    name: n
    for n, names in enumerate(
        ["monday اثنين اتنين", "tuesday ثلاثاء ثلاث تلات", "wednesday اربعاء اربع", "thursday خميس", "friday جمعه",
         "saturday سبت", "sunday احد حد"])
    for name in names.split()
}  # fmt: skip
_W = "|".join(sorted(WEEKDAYS, key=len, reverse=True))
_TO = r"\s*(?:-|–|to|until|till|through|الي|لحد|لغايه|حتي|ل)\s*(?:the\s+|يوم\s+|شهر\s+)?"


@dataclass
class _Time:
    unit: str = ""  # day | days | week | month | quarter | year
    start: date | None = None
    end: date | None = None
    kind: str = "dates"  # or UNKNOWN, FUTURE, YEAR_AGO, PREVIOUS
    name: str = ""  # one of the tools' five periods
    at: int = 0  # where its words are
    to: int = 0


Words = dict[str, str]  # the named groups of a match that took something; "" is the whole match, "<" the text before it
Made = _Time | None  # None: these words are no time after all


def _day(when: date) -> _Time:
    return _Time("day", when, when)


def _months(first: date, n: int, unit: str) -> _Time:
    return _Time(unit, first, month_start(first, n) - DAY)


def _year_month(w: Words, today: date) -> tuple[int, int]:
    """Without a year: the latest such month that has begun."""
    month = MONTHS.get(w["month"]) or int(w["month"])
    if "year" in w:
        return int(w["year"]), month
    return today.year - (1 if "year_ago" in w else month > today.month), month


def _one_day(w: Words, today: date) -> Made:
    """ "15 December": without a year, the latest one that has come."""
    year, month = _year_month(w, today)
    when = date(year, month, int(w["day"]))
    return _day(when if when <= today or "year" in w else when.replace(year=year - 1))


def _days(w: Words, today: date) -> Made:
    year, month = _year_month(w, today)
    first, last = int(w["day"]), int(w["until"])
    end = date(year, month, last)
    try:  # "25 to 5 December": from 25 November
        start = date(year, month, first) if first <= last else month_start(end, -1).replace(day=first)
    except ValueError:  # "31 to 5 December" has no 31 November
        return _Time(kind=UNKNOWN)
    return _Time("days", start, end)


def _numbers(w: Words, today: date) -> Made:
    """15/12 and 15/12/2026: the day comes first, unless only the other order is a date."""
    a, b = int(w["a"]), int(w["b"])
    day, month = (a, b) if b <= 12 else (b, a)
    year = w.get("year", str(today.year))
    when = date(int(year if len(year) == 4 else f"20{year}"), month, day)
    return _day(when if when <= today or "year" in w else when.replace(year=when.year - 1))


def _month(w: Words, today: date) -> Made:
    if w["month"] == "may" and not ({"year", "year_ago"} & set(w) or _BEFORE_MAY.search(w["<"])):
        return None  # "sales may be low"
    return _months(date(*_year_month(w, today), 1), 1, "month")


def _day_of_month(w: Words, today: date) -> Made:
    """ "the 15th of last month"; «يوم 15» alone: the latest one."""
    day = int(w["day"])
    ago = "ago" in w or ("this" not in w and day > today.day)
    return _day(month_start(today, -1 if ago else 0).replace(day=day))


def _quarter(w: Words, today: date) -> Made:
    n = _ORDINALS.get(w["n"]) or int(w["n"][0])
    year = int(w["year"]) if "year" in w else today.year - (1 if "year_ago" in w else 3 * n - 2 > today.month)
    return _months(date(year, 3 * n - 2, 1), 3, "quarter")


def _this(unit: str) -> Callable[[Words, date], Made]:
    def make(_: Words, today: date) -> Made:
        if unit in ("week", "month"):
            return _Time(unit, *span(f"this_{unit}", today.isoformat()), name=f"this_{unit}")
        return _Time(unit, month_start(today, -((today.month - 1) % (3 if unit == "quarter" else 12))), today)

    return make


def _last(unit: str) -> Callable[[Words, date], Made]:
    def make(_: Words, today: date) -> Made:
        if unit in ("week", "month"):
            return _Time(unit, *span(f"last_{unit}", today.isoformat()), name=f"last_{unit}")
        return _back(1, unit, today)

    return make


def _back(n: int, unit: str, today: date) -> _Time:
    """The last n days or weeks, to yesterday; the last n whole months, quarters or years before this one."""
    if unit in ("day", "week"):
        return _Time("days", today - n * (7 if unit == "week" else 1) * DAY, today - DAY)
    size = {"month": 1, "quarter": 3, "year": 12}[unit]
    here = month_start(today, -((today.month - 1) % size))
    return _Time(unit, month_start(here, -n * size), here - DAY)


def _last_n(w: Words, today: date) -> Made:
    unit = next(u for u, p in _UNIT_OF.items() if re.fullmatch(p, w["unit"].replace("سنت", "سنه")))
    return _back(int(w.get("n", 2)), unit, today)  # «أسبوعين»: two, without a number


def _rolling(w: Words, today: date) -> Made:
    """ "the past month", «آخر شهر»: that many days, not a calendar month."""
    unit = next(u for u, p in _UNIT_OF.items() if re.fullmatch(p, w["unit"]))
    return _Time(
        "days", today - {"day": 1, "week": 7, "month": 30, "quarter": 90, "year": 365}[unit] * DAY, today - DAY
    )


def _weekday(w: Words, today: date) -> Made:
    return _day(today - ((today.weekday() - WEEKDAYS[w["weekday"]]) % 7 or 7) * DAY)  # the latest one that is over


def _relative(kind: str) -> Callable[[Words, date], Made]:
    """A time that is not dates of its own; its unit, if a word of it names one."""

    def make(w: Words, _: date) -> Made:
        units = (u for u, p in _UNIT_OF.items() if re.search(rf"(?<!\w)(?:ال)?(?:{p})(?!\w)", w[""]))
        return _Time(next(units, ""), kind=kind)

    return make


_BEFORE_MAY = re.compile(
    r"\b(?:in|of|for|during|since|from|to|until|till|last|this|vs|versus|against|than|with|through)\s+$"
)
_OF_EN = rf"(?:last\s+|this\s+|the\s+)*(?:{_M}|month|week|quarter|year)\b(?:\s+20\d\d)?"
_OF_AR = rf"(?:ال)?(?:شهر\s+)?(?:{_M}|شهر|سنه|عام|ربع|اسبوع)(?!\w)"
# In this order: the first rule that matches takes its words, so "the month before last" is not "last month" below. A
# group's number is only there because a name can stand once in a pattern: "n2" is read as "n".
_RULES: list[tuple[str, Callable[[Words, date], Made]]] = [
    (  # days to come
        rf"\btomorrow\b|\b(?:next|coming|upcoming)\s+(?:\d+\s+|few\s+)?(?:{_U}|week-?ends?|{_M}|{_W})\b|\bin\s+(?:a|\d+)\s+(?:days?|weeks?|months?)\b"
        rf"|(?<!\w)(?:بكره|بكرا|غدا)(?!\w)|(?<!\w)(?:ال)?(?:{_U}|يومين|اسبوعين|شهرين|عام|ربع|{_M}|{_W})\s+{_AHEAD}",
        _relative(FUTURE),
    ),
    (  # what a period is compared with, whichever period that is
        r"\b(?:the\s+)?same\s+(?:period|time|month|week|weekday|quarter|days?|dates?)\s+(?:of\s+|in\s+|from\s+)?(?:the\s+)?(?:last|previous|past)\s+year\b"
        r"|\bthis\s+time\s+last\s+year\b|\ba\s+year\s+(?:ago|earlier|before)\b|\byear[\s-](?:over|on)[\s-]year\b|\byoy\b"
        rf"|{_PRE}نفس\s+(?:ال)?(?:فتره|مده|وقت|شهر|اسبوع|يوم|ايام|ربع|تاريخ)\s+(?:من\s+|في\s+)?(?:ال)?(?:سنه|عام)\s+{_AGO}",
        _relative(YEAR_AGO),
    ),
    (
        r"\bthe\s+(?:week|month|quarter|year|day|period)\s+before\b(?!\s+(?:last|yesterday))|\bprevious\s+(?:period|day)\b|\bsame\s+(?:day|weekday)\s+last\s+week\b"
        r"|(?<!\w)(?:ال)?(?:فتره|شهر|اسبوع|يوم|ربع|سنه)\s+(?:اللي\s+)?قبله?ا?(?!\w)(?!\s+ال)|(?<!\w)(?:ال)?فتره\s+(?:ال)?سابقه(?!\w)"
        rf"|(?<!\w)نفس\s+اليوم\s+(?:من\s+)?الاسبوع\s+{_AGO}",
        _relative(PREVIOUS),
    ),
    (  # from the beginning of a period until today
        r"\b(?:since|from)\s+(?:the\s+)?(?:start|beginning|first)\s+of\s+(?:the\s+|this\s+)?(?P<unit>week|month|quarter|year)\b",
        lambda w, today: _this(w["unit"])(w, today),
    ),
    *(
        (rf"(?<!\w)(?:من|منذ)\s+(?:بدايه|اول|مطلع)\s+(?:هذا\s+|هذه\s+|هذي\s+)?ه?ال{ar}(?!\w)", _this(unit))
        for unit, ar in _AR.items()
    ),
    (  # no clear dates
        rf"\bweek-?\s?ends?\b|\bweekdays?\b|\bh[12]\b|\bfortnight\b|\b(?:week|month|quarter|year)\s+before\s+last\b|\b(?:last|past|recent|previous)\s+(?:few|several|couple\s+of)\s+(?:{_U})\b"
        rf"|\b(?:first|second|third|fourth|last|final|[1-4]{_TH})\s+(?:\d+\s+|few\s+)?(?:week|half|days)\s+(?:of|in)\s+{_OF_EN}|\b(?:early|mid|late|(?:middle|start|beginning|end|half)\s+of)[\s-]+(?:in\s+)?{_OF_EN}"
        rf"|\b(?:every|each)\s+(?:{_W})\b|\b(?:mon|tues|wednes|thurs|fri|satur|sun)days\b|\b(?:white|black)\s+friday\b|\b(?:national|founding)\s+day\b|\b(?:ramadan|eid|hajj)\b|\b(?:last|this|the)\s+(?:summer|winter)\b"
        rf"|(?:نهايه|عطله|اجازه)\s+(?:نهايه\s+)?(?:ال)?اسبوع(?!\w)|ويك ?-?اند|(?<!\w)[وف]?(?:لل|[بكل]?ال)?(?:رمضان|عيد|اضحي)(?!\w)|(?<!\w)ب?رمضان(?!\w)|(?<!\w)(?:شهر|في)\s+(?:شعبان|شوال|رجب|محرم|صفر|ذ[وي]\s+\w+)|(?<!\w)(?:ال|بال)(?:صيف|شتا)(?!\w)"
        rf"|(?<!\w)[وف]?اخر\s+(?:كم|كام|بضعه|عده)\s+(?:{_U})(?!\w)|(?<!\w)(?:ال)?(?:شهر|اسبوع|سنه|ربع)\s+(?:اللي\s+)?قبل\s+ال\w+|(?<!\w)[وف]?اخر\s+ال(?:شهر|سنه|اسبوع)(?!\w)"
        rf"|(?<!\w)[وف]?(?:اول|اخر|{_NTH})\s+(?:\d+\s+)?(?:اسبوع|اسبوعين|نصف?|يومين|ايام|يوم)\s+(?:من\s+|في\s+|ب){_OF_AR}|(?<!\w)(?:ال)?(?:اسبوع|نصف?)\s+ال(?:اول|{_NTH})(?:\s+(?:من\s+|في\s+|ب){_OF_AR})?"
        rf"|(?<!\w)[وبف]?(?:منتصف|نصف?|وسط|اوائل|اواخر|نهايه|بدايه|اول|مطلع)\s+{_OF_AR}|(?<!\w)(?:كل\s+(?:يوم\s+)?|ايام\s+)(?:ال)?(?:{_W})(?!\w)|(?:ال)?يوم\s+(?:ال)?(?:وطني|تاسيس)|الجمعه\s+البيضا",
        _relative(UNKNOWN),
    ),
    # dates
    (r"(?<!\d)(?P<y>20\d\d)[-/](?P<m>\d{1,2})[-/](?P<d>\d{1,2})(?!\d)", lambda w, _: _day(date(int(w["y"]), int(w["m"]), int(w["d"])))),
    (r"(?<![a-z\d/.,-])(?!24/7)(?P<a>\d{1,2})(?:/(?P<b>\d{1,2})(?:/(?P<year>20\d\d|\d\d))?|[.-](?P<b2>\d{1,2})[.-](?P<year2>20\d\d))(?![\d/%])", _numbers),
    (rf"\b(?:between\s+|بين\s+(?:يوم\s+)?)(?P<day>\d{{1,2}}){_TH}\s*(?:and|&|و)\s*(?P<until>\d{{1,2}}){_TH}\s+(?:of\s+|من\s+)?(?:شهر\s+)?(?P<month>{_M}|(?<=شهر )\d{{1,2}})(?!\w){_YEAR}", _days),
    (rf"(?<![a-z\d.,/])(?P<day>\d{{1,2}}){_TH}{_TO}(?P<until>\d{{1,2}}){_TH}\s+(?:of\s+|من\s+)?(?:شهر\s+)?(?P<month>{_M}|(?<=شهر )\d{{1,2}})(?!\w){_YEAR}", _days),
    (rf"{_PRE}(?P<month>{_M})\s+(?P<day>\d{{1,2}}){_TH}{_TO}(?P<until>\d{{1,2}}){_TH}(?![\d%/:])(?!\s+(?:{_M})(?!\w)){_YEAR}", _days),
    (rf"(?<![a-z\d.,/])(?P<day>\d{{1,2}}){_TH}\s+(?:of\s+|من\s+|في\s+)?(?:شهر\s+)?(?P<month>{_M}|(?<=شهر )\d{{1,2}})(?!\w){_YEAR}", _one_day),
    (rf"{_PRE}(?P<month>{_M})\s+(?P<day>\d{{1,2}}){_TH}(?![\d%/:.]){_YEAR}", _one_day),
    (rf"(?<![a-z\d.,/])(?P<day>\d{{1,2}}){_TH}\s+(?:of\s+|من\s+|في\s+)?(?:(?P<ago>last\s+month\b|الشهر\s+{_AGO})|(?P<this>this\s+month\b|(?:هذا\s+)?ه?الشهر(?!\w)(?:\s+{_NOW})?))", _day_of_month),
    (rf"\bon\s+the\s+(?P<day>\d{{1,2}})(?:st|nd|rd|th)\b|{_PRE}يوم\s+(?P<day2>\d{{1,2}})(?![\d%])(?!\s*(?:{_U}|الف))", _day_of_month),
    # quarters, and a number of days, weeks or months back
    (rf"\bq(?P<n>[1-4])\b{_YEAR}|\b(?P<n2>first|second|third|fourth|[1-4](?:st|nd|rd|th))\s+quarter\b|{_PRE}ربع\s+ال(?P<n3>اول|{_NTH})(?!\w)", _quarter),
    (rf"\b(?:last|past|previous)\s+(?P<n>\d{{1,3}})\s+(?P<unit>{_U})\b|(?<!\w)(?:[وفب]?اخر\s+|ال)(?P<n2>\d{{1,3}})\s+(?P<unit2>{_U})(?!\w)(?:\s+(?:{_AGO}|(?:ال)?اخيره?(?!\w)))?", _last_n),
    (rf"(?<!\w)[وفب]?اخر\s+(?P<unit>يوم|اسبوع|شهر|سنت)ين(?!\w)|(?<!\w)(?:ال)?(?P<unit2>يوم|اسبوع|شهر|سنت)ين\s+(?:{_AGO}|(?:ال)?اخيرين(?!\w))", _last_n),
    (r"\b(?P<n>\d{1,3})\s+days?\s+ago\b|(?<!\w)(?:قبل|من)\s+(?P<n2>\d{1,3})\s+(?:ايام|يوم)(?!\w)", lambda w, today: _day(today - int(w["n"]) * DAY)),
    (rf"\bpast\s+(?P<unit>{_U})\b|(?<!\w)[وفب]?اخر\s+(?P<unit2>يوم|اسبوع|شهر|سنه)(?!\w)", _rolling),
    (r"\b(?:the\s+)?day\s+before\s+yesterday\b|(?<!\w)[وف]?(?:اول|قبل)\s+(?:امس|ا?مبارح|البارحه?)(?!\w)", lambda _, today: _day(today - 2 * DAY)),
    (r"\byesterday\b|\blast\s+night\b|(?<!\w)[وبل]?(?:امس|ا?مبارح|البارحه?)(?!\w)", lambda _, today: _day(today - DAY)),
    # months, then units by their relation to today
    (rf"{_PRE}(?:(?:شهر|month)\s+)?(?P<month>{_M}|(?:(?<=شهر )|(?<=month ))(?:1[0-2]|[1-9])(?!\s*(?:{_U})))(?![\w%])(?:\s+{_AGO})?{_YEAR}", _month),
    *((rf"\b(?:last|previous)\s+{unit}\b|{_PRE}{ar}\s+{_AGO}", _last(unit)) for unit, ar in _AR.items()),
    *(
        (rf"\b(?:this|current)\s+{unit}\b|\b{unit}[\s-](?:to[\s-]date|so\s+far)\b|\b{unit[0]}td\b|\b{unit}[\s-](?:over|on)[\s-]{unit}\b|(?:هذا\s+|هذي\s+|هذه\s+|(?<!\w)[وفبل]?ه)ال{ar}(?!\w)|{_PRE}{ar}\s+{_NOW}", _this(unit))
        for unit, ar in _AR.items()
    ),
    (r"\b(?:in|during|for|of|over|than|vs|versus|against|with|to|and|year)\s+(?P<y>20\d\d)(?![\d-])|(?<!\w)(?:[بل]?(?:ال)?(?:سنه|عام)|في|خلال|ب)\s*(?P<y2>20\d\d)(?![\d-])", lambda w, _: _months(date(int(w["y"]), 1, 1), 12, "year")),
    (r"\btoday\b|(?<!\w)[وبل]?(?:اليوم|ا?لنهارده|انهارده)(?!\w)", lambda _, today: _Time("day", today, today, name="today")),
    # «الاثنين» is also "the two" and «الحد» "the limit": those need «يوم» or «اللي فات»
    (rf"\b(?:last\s+|this\s+)?(?P<weekday>{_W})\b(?<=day)|{_PRE}(?:يوم\s+(?:ال)?(?P<weekday2>{_W})|(?<=ال)(?P<weekday3>ثلاثاء|اربعاء|خميس|جمعه|سبت|احد)|(?<=ال)(?P<weekday4>{_W})(?=\s+{_AGO}))(?!\w)(?:\s+{_AGO})?", _weekday),
    *((rf"\bthe\s+{unit}\b|{_PRE}(?<=ال){_AR[unit]}(?!\w)", _this(unit)) for unit in ("week", "month", "year")),  # «مبيعات الشهر»: this one
]  # fmt: skip
_COMPILED = [(re.compile(pattern), make) for pattern, make in _RULES]
_HARMLESS = re.compile(  # no period: how long stock lasts, a rate, "these days", "branch 3 this month"
    r"\bwithin\s+(?:the\s+|an?\s+|\d+\s+)?\w+|\b(?:per|an?|each|every)\s+(?:day|week|month|year)\b(?!\s+(?:ago|before|earlier))|\bhow\s+many\s+\w+"
    r"|(?<!\w)(?:خلال|كل|بعد)\s+(?:اسبوع|شهر|يوم|سنه)(?!\w)|(?<!\w)(?<!اخر )كم\s+(?:يوم|اسبوع|شهر)(?!\w)"
    rf"|(?:\b(?:branch|store|outlet|shop|restaurant)\s+(?:number\s+|no\.?\s*)?|فرع\s+(?:رقم\s+)?)#?\d+(?![\d/-]|\s+(?:of\s+|من\s+)?(?:شهر\s+)?(?:{_M}))"
)
_LEFT = re.compile(rf"(?<!\w)[وف]?(?:لل|[بك]?ال|هال|[بلك])?(?P<unit>{_U})(?!\w)")

_CHANGED = (
    r"(?:chang\w*|mov\w*|went|gr[eo]w\w*|rose|ris\w*|fell|fall\w*|drop\w*|declin\w*|increas\w*|decreas\w*|up|down|higher|lower|more|less|better|worse"
    r"|(?:ا?ت)?تغير\w*|زاد\w*|زياده|ارتفع\w*|نزل\w*|انخفض\w*|هبط\w*|تراجع\w*|قلت?|طلع\w*)"
)
_THAN_AR = r"(?:اكثر|اقل|اعلي|اكبر|اصغر|افضل|احسن|اسوا)"
_FILL = r"(?:(?:the|those|what|it|they|we|sales|profits?|costs?|figures?|was|were|did|had|of|in|for|during|نفس|مبيعات|ارباح|ربح|تكلفه|هدر|في|شهر|يوم|كان|كانت)\s+)*$"
_TIL = re.compile(_TO.replace("ل)", r"ل|\.\.)"))
_AND = re.compile(r"\s*(?:and|&|و)\s*(?:the\s+)?")
_OPENS = re.compile(r"(?:\b(?:from|between)\s+(?:the\s+)?|(?<!\w)(?:من|بين)\s+(?:يوم\s+|شهر\s+)?)$")
_SINCE = re.compile(r"(?:\bsince\s+(?:the\s+)?|(?<!\w)منذ\s+)$")
_COMPARE = re.compile(r"\bcompar\w*|\bdifference\b|قارن|مقارنه|(?<!\w)(?:ال)?فرق(?!\w)")
# The words before a time that make it what another one is compared with ...
_VERSUS = re.compile(
    rf"(?:\b(?:versus|vs\.?|against|than)\s+|\bcompared\s+(?:to|with)\s+|\bcompar\w*\b[^.?!]{{0,80}}\s(?:to|with|against)\s+|(?<!\w)(?:مقابل|ضد)\s+|مقارنه\s+(?:ب|مع\s+|ل)"
    rf"|قارن[^.?!]{{0,80}}\s(?:ب|مع\s+)|(?<!\w)(?:{_CHANGED}|{_THAN_AR})(?!\w)[^.?!]{{0,40}}\sعن\s+|{_THAN_AR}\s+من\s+){_FILL}"
)
# ... and those that do so only for a week or longer: "a drop on Friday" and "up over the last 3 days" name the days
_VERSUS_LONG = re.compile(rf"(?<!\w){_CHANGED}(?!\w)[^.?!]{{0,20}}\s(?:from|on|over|من)\s+{_FILL}")
_SIXTH = r"(?<!\d)6(?:th)?\s+(?:of\s+)?(?:october|اكتوبر)(?!\w)"  # a city of Egypt


def _digits(text: str) -> str:
    """Numbers in words as digits: "three days", «أول نوفمبر»."""
    for n in reversed(number_words(text)):
        if not n.unit and float(n.value).is_integer() and n.value < 1000:
            text = f"{text[: n.start]}{int(n.value)}{text[n.end :]}"
    text = re.sub(rf"\bfirst(?=\s+(?:of\s+)?(?:{_M})\b)", "1", text)
    text = re.sub(rf"\b(since|from)\s+(?:the\s+)?(?:beginning|start)\s+of\s+(?=(?:{_M})\b)", r"\1 1 ", text)
    return re.sub(
        rf"(?<!\w)[وف]?(?:اول|(?:(?<=من )|(?<=منذ ))(?:بدايه|مطلع))\s+(?=(?:شهر\s+)?(?:{_M})(?!\w))", "1 ", text
    )


def _hide(pattern: str | re.Pattern[str], text: str) -> str:
    return re.sub(pattern, lambda m: "\x01" * len(m[0]), text)


def _find(text: str, today: date) -> tuple[list[_Time], str]:
    """Every time in the text, in order, and the text without their words."""
    found: list[_Time] = []
    for pattern, make in _COMPILED:
        for m in pattern.finditer(text):
            words = {re.sub(r"\d$", "", k): v for k, v in m.groupdict().items() if v}
            try:
                made = make(words | {"": m[0], "<": text[: m.start()]}, today)
            except ValueError:  # the 31st of a month with 30 days, 80/20
                continue
            if made:
                names = [m.start(g) for g in m.groupdict() if g.startswith(("day", "month", "weekday")) and m[g]]
                attached = re.match(r"[وف]?(?:[بك](?=ال|نفس)|ل(?=ل|نفس))?", m[0])  # «بالشهر»: the time is «الشهر»
                at = min(names, default=m.start() + (attached.end() if attached else 0))
                found.append(replace(made, at=at, to=m.end()))
                text = text[: m.start()] + "\x01" * len(m[0]) + text[m.end() :]
    return sorted(found, key=lambda t: t.at), text


def _name(t: _Time, today: date) -> str:
    """The period as the tools take it, up to today."""
    if t.kind != "dates" or t.name or t.start is None or t.end is None:
        return t.name or t.kind
    if t.start > t.end:
        return UNKNOWN
    if t.start > today:
        return FUTURE
    days = (t.start, min(t.end, today))
    for name in ("today",) if t.unit == "day" else ("this_month", "last_month"):
        if span(name, today.isoformat()) == days:
            return name
    return f"{days[0]}..{days[1]}"


@dataclass
class Times:
    asked: list[str] = field(default_factory=list)  # the periods asked about, the earliest first
    against: str | None = None  # what they are compared with: a period, YEAR_AGO or PREVIOUS
    implied: bool = False  # only that is named, and the period asked about follows from it
    left: set[str] = field(default_factory=set)  # the units of the time words that no rule reads


def _ends(text: str, first: _Time, t: _Time) -> bool:
    """ "from 1 December to 10 December", "between October and November": t is where the span that `first` opens ends."""
    if first.kind != "dates" or t.kind != "dates" or first.unit == "days":
        return False
    between, opened = text[first.to : t.at], bool(_OPENS.search(text[: first.at]))
    compare = bool(_COMPARE.search(text))
    return bool(_TIL.fullmatch(between)) and (opened or not compare) or bool(_AND.fullmatch(between)) and opened and not compare  # fmt: skip


def _until_now(text: str, t: _Time) -> bool:
    """ "since October", "from 1 December". "From October" alone is of that month, «من أكتوبر» is since then."""
    if t.kind != "dates" or t.unit == "days":
        return False
    before, dated = text[: t.at], t.unit == "day" and bool(re.search(r"\d", text[t.at : t.to]))
    since = _SINCE.search(before) or (dated and re.search(r"\bfrom\s+(?:the\s+)?$", before))
    return bool(since or (not t.name and re.search(r"(?<!\w)من\s+(?:يوم\s+|شهر\s+)?$", before)))


def times(text: str, today: date, places: Iterable[str] = ()) -> Times:
    """What a question's words, after normalize(), say about time. `places`: the user's branch names and cities, so that
    a name with a date in it ("6th of October") is not read as one."""
    text = _digits(re.sub(r"\bsept\b", "sep", text))
    for place in map(normalize, places):
        text = _hide(rf"(?<!\w){re.escape(place)}(?!\w)", text) if place else text
        text = _hide(_SIXTH, text) if re.search(_SIXTH, place) else text
    text = _hide(rf"(?:(?<=فرع )|(?<=مدينه )|(?<=branch )){_SIXTH}", text)
    found, rest = _find(_hide(_HARMLESS, text), today)
    asked: list[_Time] = []
    against: _Time | None = None
    for t in found:
        before = text[: t.at]
        if t.kind in (YEAR_AGO, PREVIOUS) or (
            against is None and (_VERSUS.search(before) or (t.unit in _AR and _VERSUS_LONG.search(before)))
        ):
            against = t
        elif asked and _ends(text, asked[-1], t):
            first, end = asked[-1], t.end or today
            start = first.start or today
            start = start.replace(year=start.year - 1) if start > end else start  # "from 25 December to 5 January"
            asked[-1] = _Time("days", start, end, at=first.at, to=t.to)
        else:
            asked.append(t)
    if asked and _until_now(text, asked[-1]):
        asked[-1] = replace(asked[-1], unit="days", end=today, name="")
    out = Times(asked=list(dict.fromkeys(_name(t, today) for t in sorted(asked, key=lambda t: t.start or date.min))))
    if against:
        out.against = _name(against, today)
        if not asked:  # "compared with last week": this week
            unit = against.unit if against.unit in _AR else "day" if "day" in against.unit else "month"
            now = _Time("day", today, today, name="today") if unit == "day" else _this(unit)({}, today)
            out.asked, out.implied = [_name(now, today)] if now else [], True
        elif against.unit == "year" and against.kind == "dates" and asked[0].unit != "year":
            out.against = YEAR_AGO  # "this month compared with last year": the same days of last year
    for m in _LEFT.finditer(rest):
        out.left.add(next(u for u, p in _UNIT_OF.items() if re.fullmatch(p, m["unit"])))
    return out


def resolve(message: str, today: str) -> str | None:
    """The one time a message names, as the tools take it (user test 1, fault 3): a period name, a date range, or
    UNKNOWN when it names a time no range can hold. None: it names no time, or more than one."""
    found = times(normalize(message), date.fromisoformat(today))
    return found.asked[0] if len(found.asked) == 1 else None
