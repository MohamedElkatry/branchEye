"""Live awareness: what is happening now and what is coming, for the user's branches, without being asked.

Every turn the Context Builder asks the calendar service (agent/calendar_tool.py: the Calendar Context Service, or its
stub until the forecast branch merges) for today's Gregorian and Hijri date and the events of the next 14 days with
their status (expected or confirmed), authority, source and publication time, and the Tool Gateway for the latest open
insights and alerts. Both are scope-checked like any tool call and reach the model as data, with evidence tags on every
number (agent/evidence.py), so a day count or an impact is stated through a tag and checked like any other.

Nothing is cached between turns and no date is written here: when the service's calendar changes (a moon sighting is
announced), the next turn reads the new version, and its `calendar_version` goes into the turn's trace and the answer's
evidence refs. A line about an event in the next 7 days is added by code to the first answer of a conversation.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from agent.calendar_tool import run_calendar
from agent.evidence import EvidenceLedger
from contracts.tools import ToolCall

if TYPE_CHECKING:
    from agent.context import TurnContext
    from agent.tool_gateway import ToolGateway
    from contracts.tools import UserContext

log = logging.getLogger(__name__)
WINDOW_DAYS = 14  # events shown to the model
NEAR_DAYS = 7  # events that get a line of their own at the start of a conversation
MAX_EVENTS = 8
MAX_ROWS = 5  # open insights / alerts shown
SAFE_TOKEN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:/@-]{0,63}")  # what a string in them may look like
CONTEXT_CALL_CAP_S = 3.0  # the context reads never take more of the turn than this each
# events worth a line unprompted (a payday is in the context, not in the greeting)
LINE_TYPES = frozenset(
    {
        "ramadan",
        "last_ten_nights",
        "eid_al_fitr",
        "arafah",
        "eid_al_adha",
        "hajj_season",
        "islamic_new_year",
        "national_day",
        "founding_day",
    }
)
EVENT_FIELDS = (
    "event_id",  # carries the Hijri year ("SA-ramadan-1448-expected"): the verifier allows it as part of the date
    "type",
    "name_en",
    "name_ar",
    "start_date",
    "end_date",
    "status",
    "authority",
    "source_ref",
    "published_at",
    "days_until_start",
    "day_number",
)
HIJRI_FIELDS = ("year", "month_en", "month_ar", "day", "status", "authority")
READS = (("get_insights", "open_insights"), ("get_alerts", "open_alerts"))  # tool, key in the context

LINES = {
    "now": {
        "en": "Heads-up: today is day {n} of {name}{caveat}.",
        "ar": "تنبيه: اليوم هو اليوم {n} من {name}{caveat}.",
    },
    "soon": {
        "en": "Heads-up: {name} starts on {date}{caveat}, {when}.",
        "ar": "تنبيه: {name} يبدأ في {date}{caveat}، {when}.",
    },
    "today": {"en": "today", "ar": "اليوم"},
    "tomorrow": {"en": "tomorrow", "ar": "غدًا"},
    "days": {"en": "in {d} days", "ar": "بعد {d} يومًا"},
    "expected": {
        "en": " (expected: not officially announced yet)",
        "ar": " (متوقع: لم يُعلن رسميًا بعد)",
    },
    "confirmed": {"en": " (confirmed)", "ar": " (مؤكد)"},
}


@dataclass
class Awareness:
    """What one turn learned, kept apart from the model's context so code can use it after the answer."""

    seeds: list[tuple[str, Any, str]] = field(default_factory=list)  # (tool, raw data, source) in evidence order
    version: str | None = None  # the calendar's version this turn read
    events: list[dict[str, Any]] = field(default_factory=list)  # the brief's upcoming events, as read


def seeded_ledger(seeds: list[tuple[str, Any, str]]) -> EvidenceLedger:
    """A fresh ledger holding the context's evidence: the same entries in the same order every time, so the tags the
    model saw in the prompt mean the same in every loop (the single agent's and each specialist's)."""
    ledger = EvidenceLedger()
    for tool, data, source in seeds:
        ledger.add(tool, data, source=source)
    return ledger


# ---------------------------------------------------------------- the calendar
def _brief(answer: dict[str, Any], default_day: str) -> tuple[dict[str, Any], list[dict[str, Any]]] | None:
    """The service's answer as a compact brief: today's dates per country, and the events once each."""
    branches = [b for b in answer.get("branches") or [] if isinstance(b, dict)]
    today: dict[tuple[str, str], dict[str, Any]] = {}
    events: dict[str, dict[str, Any]] = {}
    for b in branches:
        day = str(b.get("business_date_now") or default_day)
        country = str(b.get("country") or "")
        hijri = next((d.get("hijri") for d in b.get("days") or [] if d.get("date") == day), None)
        if isinstance(hijri, dict):
            today.setdefault((country, day), {"country": country or None, "date": day, "hijri": {
                k: hijri[k] for k in HIJRI_FIELDS if hijri.get(k) is not None
            }})  # fmt: skip
        for e in b.get("events") or []:
            if not isinstance(e, dict) or e.get("status") == "cancelled" or e.get("superseded_by"):
                continue  # a cancelled event, and an expected one the announced one replaced
            events.setdefault(str(e.get("event_id")), {k: e[k] for k in EVENT_FIELDS if e.get(k) is not None})
    rows = sorted(events.values(), key=lambda e: (str(e.get("start_date")), str(e.get("type"))))[:MAX_EVENTS]
    if not today and not rows:
        return None  # a normal day with nothing to mention: the context says nothing
    brief: dict[str, Any] = {"calendar_version": answer.get("calendar_version"), "as_of": answer.get("as_of")}
    if today:
        brief["today"] = list(today.values())
    if rows:
        brief["upcoming"] = rows
    return brief, rows


def read_calendar(
    user: UserContext, facts: Any, now: datetime, service: Any = None
) -> tuple[dict[str, Any] | None, list[dict[str, Any]], str | None]:
    """(brief, events, calendar version). The brief is None when the calendar has nothing to say or cannot be read;
    the version is still returned when the service answered. One call for today and the next 14 days, through the same
    adapter the get_calendar_context tool uses."""
    first = now.date()
    args = {"start_date": first.isoformat(), "end_date": (first + timedelta(days=WINDOW_DAYS)).isoformat()}
    answer = run_calendar(args, user, facts, now, **({"service": service} if service is not None else {}))
    if "error" in answer:
        log.warning("calendar context unavailable: %s", (answer.get("error") or {}).get("code"))
        return None, [], None
    version = str(answer.get("calendar_version") or "") or None
    found = _brief(answer, first.isoformat())
    return (None, [], version) if found is None else (found[0], found[1], version)


# ---------------------------------------------------------------- open insights and alerts
def _short(data: Any) -> Any:
    """The first rows of each list in the answer (the latest first is the service's order); empty lists are dropped.
    Only numbers and one-word tokens (keys, ids, dates) are kept: this goes into the system prompt, where a sentence
    written by someone else (a product name, a note) would rank as an instruction."""
    if isinstance(data, str):
        return data if SAFE_TOKEN.fullmatch(data) else None  # an id, a key or a date: never a sentence
    if isinstance(data, list):
        return [_short(x) for x in data[:MAX_ROWS]]
    if isinstance(data, dict):
        return {k: v for k, v in ((k, _short(v)) for k, v in data.items()) if v not in ([], None)}
    return data


def read_open(
    gateway: ToolGateway, tools: frozenset[str], limit_for: Callable[[float], float | None]
) -> list[tuple[str, Any, str]]:
    """(tool, data, key) for the latest open insights and alerts the user may see. A tool that is hidden, denied, slow
    or failing is left out: the turn goes on without it."""
    out = []
    offered = {t.name for t in gateway.available_tools()}
    for tool, key in READS:
        if tool not in offered or tool not in tools:
            continue
        limit = limit_for(CONTEXT_CALL_CAP_S)
        if limit is None:
            break
        result = gateway.execute_detailed(ToolCall(id=f"context_{tool}", name=tool, arguments={}), time_limit=limit)
        data = result.result.data
        if not result.result.ok or data is None:
            continue
        data = _short(data)
        if data:
            out.append((tool, data, key))
    return out


# ---------------------------------------------------------------- the line at the start of a conversation
def proactive_line(events: list[dict[str, Any]], lang: str, text: str) -> str:
    """One short line about the nearest event in the next 7 days (or one that is on now), written by code from the
    service's own fields. Nothing when no event qualifies, or the answer already names it."""
    candidates = [
        e
        for e in events
        if e.get("type") in LINE_TYPES
        and (
            e.get("day_number") is not None
            or (isinstance(e.get("days_until_start"), int) and 0 <= e["days_until_start"] <= NEAR_DAYS)
        )
    ]
    if not candidates:
        return ""
    event = min(candidates, key=lambda e: (e.get("day_number") is None, e.get("days_until_start") or 0))
    name = str(event.get("name_ar") if lang == "ar" and event.get("name_ar") else event.get("name_en") or "")
    if not name or any(str(event.get(k) or "\0") in text for k in ("name_en", "name_ar")):
        return ""
    caveat = LINES["expected" if event.get("status") == "expected" else "confirmed"][lang]
    if event.get("day_number") is not None:
        return LINES["now"][lang].format(n=event["day_number"], name=name, caveat=caveat)
    days = int(event.get("days_until_start") or 0)
    when = LINES["today" if days == 0 else "tomorrow" if days == 1 else "days"][lang].format(d=days)
    return LINES["soon"][lang].format(name=name, date=event.get("start_date"), caveat=caveat, when=when)


def gather(
    ctx: TurnContext,
    user: UserContext,
    now: datetime,
    *,
    service: Any = None,
    gateway: ToolGateway | None = None,
    tools: frozenset[str] = frozenset(),
    limit_for: Callable[[float], float | None] = lambda cap: cap,
) -> Awareness:
    """Fill the context with the calendar brief and the open insights and alerts, tagged for evidence. Each part fails
    alone: whatever cannot be read is left out, and the turn answers without it."""
    aware = Awareness()
    parts: list[tuple[str, Any, str, str]] = []  # (tool, data, source, key in the context)
    try:
        brief, aware.events, aware.version = read_calendar(user, ctx.facts, now, service)
    except Exception:  # the calendar never costs the turn its answer
        log.exception("calendar context failed")
        brief = None
    if brief is not None:
        parts.append(("get_calendar_context", brief, f"calendar_context.v1@{aware.version or 'unknown'}", "calendar"))
    if gateway is not None:
        try:
            parts += [
                (t, d, f"/ai/results/{t.removeprefix('get_')}", k) for t, d, k in read_open(gateway, tools, limit_for)
            ]
        except Exception:
            log.exception("open insights unavailable")
    aware.seeds = [(t, d, s) for t, d, s, _ in parts]
    ledger = EvidenceLedger()
    for tool, data, source, key in parts:  # the model sees each part with its evidence tags
        ctx.data[key] = ledger.add(tool, data, source=source)
    ctx.dates |= ledger.dates
    return aware
