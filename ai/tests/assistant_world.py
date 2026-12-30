"""A chain of five branches whose every day is written down, to ask the assistant what a manager asks. SYNTHETIC.

The truth is the sum of the raw days below, never what the code under test returns. No two (branch, measure, period)
figures are equal (test_truth_assistant.py checks it), so a figure of another branch, measure or period is seen.

Today is Monday 28 Dec 2026 and the data is complete until Sunday 27 Dec. From 1 Dec: Olaya's waste doubles, Al Malqa
sells 1,500 a day less, Al Sulimaniyah 1,000 more, and the beans cost more; Al Malqa's overtime triples from 5 Dec.
Olaya's sales hardly move, so 27 days of December against all of November look like a fall that did not happen. Corniche
opened on 10 Dec. Tahlia's 14 to 16 Nov never arrived (missing, not zero)."""

from __future__ import annotations

import json
import re
from datetime import date, timedelta
from typing import Any

from agent.context import BranchFacts, StaticFacts
from clients.dotnet_client import DotNetError
from contracts.tools import ChatRequest, UserContext
from eval.model_bench import fixtures

DAY = timedelta(days=1)
START, DEC, UNTIL, TODAY = date(2025, 1, 1), date(2026, 12, 1), date(2026, 12, 27), date(2026, 12, 28)
NAMES = {"R1": "Olaya", "R2": "Al Malqa", "R3": "Al Sulimaniyah", "J1": "Tahlia", "D1": "Corniche"}
CITY = {"R1": "Riyadh", "R2": "Riyadh", "R3": "Riyadh", "J1": "Jeddah", "D1": "Dammam"}
OPENED = {"D1": date(2026, 12, 10)}
MISSING = {("J1", date(2026, 11, d)) for d in (14, 15, 16)}
#            sales  cogs waste labour other overtime hours, a day
BASE = {
    "R1": (9000, 2800, 270, 2100, 2300, 3),
    "R2": (7000, 2150, 180, 1600, 1750, 5),
    "R3": (5000, 1550, 140, 1150, 1300, 2),
    "J1": (6100, 1870, 150, 1400, 1500, 4),
    "D1": (3000, 1000, 125, 900, 850, 1),
}
AMOUNTS = ("net_sales", "cogs", "waste_cost", "labour_cost", "other", "overtime_hours")
SHARES = {"cost_of_sales_pct": "cogs", "waste_pct": "waste_cost", "labour_pct": "labour_cost"}
KPIS = ("net_sales", "operating_profit", "operating_margin_pct", *SHARES)
WASTED = {  # the items thrown away, and their part of the branch's waste
    "R1": [("Fresh milk 1L", 0.5, "expired"), ("Butter croissant", 0.3, "over-production")],
    "R2": [("Fresh milk 1L", 0.4, "expired")],
    "R3": [("Butter croissant", 0.35, "over-production"), ("Banana bread", 0.2, "expired")],
    "J1": [("Fresh milk 1L", 0.3, "expired")],
    "D1": [("Banana bread", 0.45, "expired")],
}
PRICES = [  # item, supplier, the branches that buy it, each price and the day it began
    ("Arabica beans 1kg", "Al Bunn Trading", ["R1", "R3"], [(date(2026, 3, 1), 53.9), (DEC, 61.5)]),
    ("Fresh milk 1L", "Najd Dairy", list(NAMES), [(date(2026, 6, 1), 5.3), (date(2026, 11, 10), 5.0)]),
    ("Butter 500g", "Gulf Foods", list(NAMES), [(date(2026, 2, 1), 18.4)]),
]
STOCK = [  # branch, item, days of cover, status (contracts/planned_results.py STOCK_STATUSES)
    ("R3", "Arabica beans 1kg", 2.5, "reorder_now"),
    ("R1", "Fresh milk 1L", 1.2, "stockout_risk"),
    ("R1", "Butter 500g", 60.0, "over_stock"),
    ("R2", "Butter 500g", 9.0, "ok"),
    ("J1", "Fresh milk 1L", 7.0, "ok"),
]


def day(b: str, d: date) -> dict[str, float] | None:
    """One branch's day. None: no data for it."""
    if not OPENED.get(b, START) <= d <= UNTIL or (b, d) in MISSING:
        return None
    n = (d - START).days
    row = dict(zip(AMOUNTS, map(float, BASE[b]), strict=True))
    row["net_sales"] += n  # every day differs a little: a wrong day is a wrong figure
    row["cogs"] += n % 5
    row["waste_cost"] += n % 7
    row["labour_cost"] += n % 11
    if d >= DEC:
        row["net_sales"] += {"R2": -1500, "R3": 1000}.get(b, 0)
        row["waste_cost"] *= 2 if b == "R1" else 1
        row["cogs"] += 60 if b in ("R1", "R3") else 0  # the beans
    if b == "R2" and d >= date(2026, 12, 5):
        row["overtime_hours"] *= 3
        row["labour_cost"] += 200
    return row


def span(period: str) -> tuple[date, date]:
    """A period as .NET would take it literally: `this_month` is the month so far, `last_month` all of it. A week
    starts on Sunday, the bench tenant's first day (C-073 default), counted here on its own, not with the planner's
    code."""
    monday = TODAY - timedelta(days=(TODAY.weekday() + 1) % 7)  # the week's first day: Sunday (weekday 6)
    first = TODAY.replace(day=1)
    named = {
        "today": (TODAY, TODAY),
        "yesterday": (TODAY - DAY, TODAY - DAY),
        "this_week": (monday, TODAY),
        "last_week": (monday - 7 * DAY, monday - DAY),
        "this_month": (first, TODAY),
        "last_month": ((first - DAY).replace(day=1), first - DAY),
    }
    if period in named:
        return named[period]
    a, _, z = period.partition("..")
    return date.fromisoformat(a), date.fromisoformat(z or a)


def value(b: str, metric: str, period: str) -> float | None:
    """The truth: the raw days added up. None: the branch has no day in the period."""
    s, e = span(period)
    rows = [r for i in range((e - s).days + 1) if (r := day(b, s + i * DAY))]
    if not rows:
        return None
    total = {k: sum(r[k] for r in rows) for k in AMOUNTS}
    profit = total["net_sales"] - sum(total[k] for k in ("cogs", "waste_cost", "labour_cost", "other"))
    if metric in SHARES:
        return round(100 * total[SHARES[metric]] / total["net_sales"], 1)
    if metric == "operating_margin_pct":
        return round(100 * profit / total["net_sales"], 1)
    return profit if metric == "operating_profit" else total[metric]


def pct(now: float | None, was: float | None) -> float | None:
    return None if now is None or not was else round((now / was - 1) * 100, 1)


def same_days_before(period: str) -> str:
    """The days a fair comparison is with: the month to date against the same days of the month before, else as many
    days just before."""
    s, e = span(period)
    e = min(e, UNTIL)
    if s.day == 1 and s.month == e.month:
        last = s - DAY
        whole = (e + DAY).day == 1
        return f"{last.replace(day=1)}..{last if whole else min(last, last.replace(day=min(e.day, last.day)))}"
    return f"{s - (e - s) - DAY}..{s - DAY}"


def item_id(name: str) -> str:
    return name.upper().replace(" ", "-")


class WorldDotNet:
    """The .NET API over the raw days, called the way the product calls it. `change`: (endpoint, answer) -> answer."""

    def __init__(self, user: UserContext, currency: str | None = "SAR", change: Any = None):
        self.user, self.currency, self.change = user, currency, change
        self.calls: list[tuple[str, dict[str, Any], str | None]] = []

    def call_tool(self, method, endpoint, args, user_token, tenant_id=None, timeout=None, idempotency_key=None):
        self.calls.append((endpoint, dict(args), tenant_id))
        asked = [str(args["branch_id"])] if args.get("branch_id") else list(self.user.branch_ids)
        if not set(asked) <= set(self.user.branch_ids):
            raise DotNetError(f"{endpoint} -> 403", status=403)
        body = self.answer(endpoint, args, [b for b in NAMES if b in asked])
        return self.change(endpoint, body) if self.change else body

    def answer(self, endpoint: str, args: dict[str, Any], branches: list[str]) -> dict[str, Any]:
        period = str(args.get("period") or "this_month")
        meta = {"currency": self.currency, "period": period}
        if endpoint == "/ai/tools/kpis":
            return {**meta, "branches": [r for b in branches if (r := self.kpis(b, period))]}
        if endpoint == "/ai/tools/kpis/compare":
            other = str(args["compare_to"])
            rows = [r for b in branches if (r := self.kpis(b, period, other))]
            return {**meta, "compare_to": other, "branches": rows}
        if endpoint == "/ai/tools/branches/ranking":
            m = str(args["metric"])
            found = [(v, b) for b in branches if (v := value(b, m, period)) is not None]
            rows = [{"rank": i, "branch_id": b, m: v} for i, (v, b) in enumerate(sorted(found, reverse=True), 1)]
            return {**meta, "metric": m, "ranking": rows}
        if endpoint in ("/ai/results/waste", "/ai/results/labour"):
            measures = ("waste_cost",) if endpoint.endswith("waste") else ("labour_cost", "overtime_hours")
            if endpoint.endswith("labour"):  # it takes one date: the month up to it
                d = min(date.fromisoformat(str(args.get("date") or TODAY)), UNTIL)
                period = f"{d.replace(day=1)}..{d}"
            other, rows = same_days_before(period), []
            for b in branches:
                if value(b, measures[0], period) is None:
                    continue
                row: dict[str, Any] = {"branch_id": b}
                for m in measures:
                    now, was = value(b, m, period), value(b, m, other)
                    row |= {m: now, f"{m}_compare": was}
                    if m != "overtime_hours":
                        row[f"{m}_change_pct"] = pct(now, was)
                if endpoint.endswith("waste"):
                    row["top_items"] = [
                        {"item_id": item_id(i), "name": i, "cost": round(row["waste_cost"] * part), "reason": why}
                        for i, part, why in WASTED[b]
                    ]
                rows.append(row)
            return {**meta, "period": period, "compare_to": other, "branches": rows}
        if endpoint == "/ai/results/supplier-prices":
            return {**meta, "items": self.prices(branches)}
        if endpoint == "/ai/results/root-causes":
            named = {"R1": "waste", "R2": "labour"} if args["metric"] == "operating_profit" else {}
            items = [{"branch_id": b, "metric": args["metric"], "main_driver": named.get(b, "none")} for b in branches]
            return {**meta, "items": items}
        if endpoint == "/ai/results/inventory":
            rows = [
                {"branch_id": b, "item_id": item_id(i), "name": i, "days_of_cover": c, "status": s}
                for b, i, c, s in STOCK
                if b in branches and not (args.get("only_at_risk") and s == "ok")
            ]
            return {"currency": self.currency, "items": rows}
        raise DotNetError(f"{endpoint} -> 404", status=404)

    @staticmethod
    def kpis(b: str, period: str, other: str | None = None) -> dict[str, Any] | None:
        if value(b, "net_sales", period) is None:
            return None
        row: dict[str, Any] = {"branch_id": b, "branch_name": NAMES[b]}
        for m in KPIS:
            row[m] = now = value(b, m, period)
            if other:
                row[f"{m}_compare"] = was = value(b, m, other)
                share = m.endswith("_pct")
                points = None if now is None or was is None else round(now - was, 1)
                row[f"{m}_change_pts" if share else f"{m}_change_pct"] = points if share else pct(now, was)
        return row

    @staticmethod
    def prices(branches: list[str]) -> list[dict[str, Any]]:
        out = []
        for item, supplier, buyers, history in PRICES:
            if mine := [b for b in buyers if b in branches]:
                (since, now), was = history[-1], history[-2][1] if len(history) > 1 else None
                option = {
                    "supplier_id": supplier.upper().replace(" ", "-"), "name": supplier, "unit_cost": now,
                    "effective_from": since.isoformat(), "previous_unit_cost": was, "change_pct": pct(now, was),
                    "is_cheapest": True,
                }  # fmt: skip
                out.append({"item_id": item_id(item), "name": item, "branch_ids": mine, "options": [option]})
        return out


def facts(until: date | None = UNTIL) -> StaticFacts:
    return StaticFacts(
        {
            b: BranchFacts(
                branch_id=b, name=NAMES[b], country="SA", city=CITY[b], timezone="Asia/Riyadh", data_until=until,
                data_basis="source_data_until",
            )
            for b in NAMES
        }
    )  # fmt: skip


def manager(lang: str = "en", branches: list[str] | None = None, tenant: str = "world") -> UserContext:
    return UserContext(
        tenant_id=tenant, user_id="u1", role="area_manager", branch_ids=branches or list(NAMES),
        permissions=fixtures.PERMISSIONS, language="en" if lang == "en" else "ar", user_token="jwt",
    )  # fmt: skip


class Form:
    """A model that returns one form, whatever it is asked."""

    model, temperature = "scripted", 0.0

    def __init__(self, form: dict[str, Any]):
        self.form = {"period": "this_month", **form}
        self.prompts: list[str] = []

    def _send(self, payload: dict[str, Any], time_limit: float | None) -> dict[str, Any]:
        self.prompts.append(json.dumps(payload, ensure_ascii=False))
        return {"choices": [{"message": {"content": json.dumps(self.form)}, "finish_reason": "stop"}]}


def request(message: str, user: UserContext, history: list[dict[str, str]] | None = None) -> ChatRequest:
    return ChatRequest(conversation_id="c1", message=message, user=user, history=history or [])


_NAMES = re.compile("|".join(re.escape(n) for n in sorted({p[0] for p in PRICES} | {"Banana bread"}, key=len)))


def numbers(answer: str) -> list[float]:
    """Every figure an answer states: not its dates, branch codes, pack sizes or list numbers."""
    text = re.sub(r"\d{4}-\d{2}-\d{2}|\([A-Z]\d\)|(?m:^\d+\. )", " ", _NAMES.sub(" ", answer))
    return [float(m.replace(",", "")) for m in re.findall(r"(?<![\w.])[-+]?\d[\d,]*(?:\.\d+)?", text)]
