"""Dates in a question that the tools' period names cannot say, read by code into the tools' range format
(`YYYY-MM-DD..YYYY-MM-DD`): yesterday, one day, a range of days, the last N days, a quarter, a month without its
year, the first week of a month, this or last year. A named time that needs the Hijri calendar (Ramadan, Eid) is
"?": the planner answers that it cannot cover it, never with another period's figures. The tools' own names
(today, this/last week, this/last month) and "Month YEAR" stay with `agent.router.periods_named`."""

from __future__ import annotations

import calendar
import re
from datetime import date, timedelta

from agent.router import MONTHS
from agent.words import normalize

_W, _E = r"(?<!\w)", r"(?!\w)"
_ANY = "|".join(sorted(map(re.escape, MONTHS), key=len, reverse=True))
_FULL = "|".join(sorted((re.escape(k) for k in MONTHS if len(k) > 3 or not k.isascii()), key=len, reverse=True))
_PRE = r"(?:[وفب]?(?:ال)?)?"  # Arabic clitics before a month: «وأكتوبر», «بنوفمبر»
_TO = r"\s*(?:-|–|to|till|until|through|and|الي|الى|لين|لحد|حتي|حتى|و)\s*"
_DAY = r"(\d{1,2})(?:st|nd|rd|th)?"

_HIJRI = re.compile(r"\bramadan\b|\beid\b|رمضان|(?<!\w)[وفب]?(?:ال)?عيد(?!\w)")
_BEFORE_YESTERDAY = re.compile(r"\bday before yesterday\b|اول (?:امس|امبارح|مبارح)")
_YESTERDAY = re.compile(r"\byesterday\b|(?<!\w)[وف]?(?:امس|امبارح|مبارح|البارحه)(?!\w)")
_LAST_N = re.compile(r"\b(?:last|past|previous)\s+(\d+)\s+days?\b|(?<!\w)[وف]?(?:في )?اخر\s+(\d+)\s+(?:ايام|يوم)(?!\w)")
_LAST_Q = re.compile(r"\b(?:last|previous)\s+quarter\b|الربع (?:الماضي|السابق|اللي فات|الي فات|الفايت)")
_THIS_Q = re.compile(r"\bthis quarter\b|الربع (?:الحالي|هذا)|هذا الربع|هالربع")
_NAMED_Q = re.compile(r"\bq([1-4])\b(?:\s*(\d{4}))?|الربع (الاول|الثاني|الثالث|الرابع)")
_THIS_Y = re.compile(r"\bthis year\b|هذه السنه|هالسنه|السنه دي|السنه الحاليه|هذا العام|العام الحالي")
_LAST_Y = re.compile(r"\blast year\b|السنه (?:الماضيه|اللي فاتت|الي فاتت|الفايته)|العام الماضي")
_FIRST_WEEK = re.compile(rf"(?:\bfirst week of|اول اسبوع (?:من|في)?)\s*{_PRE}({_ANY}){_E}")
_RANGE_MD = re.compile(rf"{_W}{_PRE}({_ANY}){_E}\s+{_DAY}{_TO}{_DAY}{_E}")  # December 1 to 10
_RANGE_DM = re.compile(rf"{_W}{_DAY}{_TO}{_DAY}\s+(?:of\s+|من\s+)?{_PRE}({_ANY}){_E}")  # 15 to 20 December
_ONE_DM = re.compile(rf"{_W}{_DAY}\s+(?:of\s+|من\s+)?{_PRE}({_ANY}){_E}(?!\s*\d{{4}})")  # 23 September
_ONE_MD = re.compile(rf"{_W}{_PRE}({_ANY})\s+{_DAY}{_E}")  # November 15
_MONTH = re.compile(rf"{_W}{_PRE}({_FULL}){_E}(?!\s*\d)")  # November (no day, no year)
_ORDINAL_Q = {"الاول": 1, "الثاني": 2, "الثالث": 3, "الرابع": 4}


def _span(start: date, end: date) -> str:
    return f"{start.isoformat()}..{end.isoformat()}"


def _month_end(year: int, month: int) -> date:
    return date(year, month, calendar.monthrange(year, month)[1])


def _latest(month: int, day: int, now: date) -> date:
    """The most recent date with this month and day, today included."""
    year = now.year if (month, day) <= (now.month, now.day) else now.year - 1
    return date(year, month, min(day, calendar.monthrange(year, month)[1]))


def _quarter(n: int, year: int) -> tuple[date, date]:
    return date(year, 3 * n - 2, 1), _month_end(year, 3 * n)


def resolve(message: str, today: str) -> str | None:
    """The period the message names that the tools' own names cannot say, as a range; "?" for one no range can hold;
    None when it names none of these."""
    text, now = normalize(message), date.fromisoformat(today)
    if _HIJRI.search(text):
        return "?"
    if _BEFORE_YESTERDAY.search(text):
        return _span(now - timedelta(days=2), now - timedelta(days=2))
    if _YESTERDAY.search(text):
        return _span(now - timedelta(days=1), now - timedelta(days=1))
    if m := _LAST_N.search(text):
        n = int(m[1] or m[2])
        return _span(now - timedelta(days=n), now - timedelta(days=1)) if 0 < n <= 366 else "?"
    if _LAST_Q.search(text):
        q = (now.month - 1) // 3 + 1
        return _span(*_quarter(q - 1, now.year)) if q > 1 else _span(*_quarter(4, now.year - 1))
    if _THIS_Q.search(text):
        return _span(_quarter((now.month - 1) // 3 + 1, now.year)[0], now)
    if m := _NAMED_Q.search(text):
        n = int(m[1]) if m[1] else _ORDINAL_Q[m[3]]
        year = int(m[2]) if m[2] else now.year if _quarter(n, now.year)[0] <= now else now.year - 1
        start, end = _quarter(n, year)
        return _span(start, min(end, now))
    if m := _FIRST_WEEK.search(text):
        first = _latest(MONTHS[m[1]], 1, now)
        return _span(first, first + timedelta(days=6))
    if m := _RANGE_MD.search(text):
        month, a, b = MONTHS[m[1]], int(m[2]), int(m[3])
        return _span(_latest(month, a, now), _latest(month, a, now).replace(day=b)) if 0 < a <= b <= 31 else None
    if m := _RANGE_DM.search(text):
        a, b, month = int(m[1]), int(m[2]), MONTHS[m[3]]
        return _span(_latest(month, a, now), _latest(month, a, now).replace(day=b)) if 0 < a <= b <= 31 else None
    for pattern, day_first in ((_ONE_DM, True), (_ONE_MD, False)):
        if m := pattern.search(text):
            day, month = (int(m[1]), MONTHS[m[2]]) if day_first else (int(m[2]), MONTHS[m[1]])
            if 0 < day <= 31:
                one = _latest(month, day, now)
                return _span(one, one)
    if _THIS_Y.search(text):
        return _span(date(now.year, 1, 1), now)
    if _LAST_Y.search(text):
        return _span(date(now.year - 1, 1, 1), date(now.year - 1, 12, 31))
    if m := _MONTH.search(text):
        month = MONTHS[m[1]]
        if month == now.month:
            return None  # "this month": the tools' own name
        year = now.year if month < now.month else now.year - 1
        return _span(date(year, month, 1), _month_end(year, month))
    return None
