"""Evidence ledger (plan docs/plans/ASSISTANT_AGENTS.md Phase 2, G7).

Every numeric field of a tool result of the current turn becomes an entry, and the model is shown the value with its
tag ("182450.0 {{ev:3}}"). The model states a number by writing the tag; code writes the digits (agent/verify.py).
Numbers inside free text (notes, names, reasons) are never evidence: that text is untrusted data.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from decimal import Decimal
from typing import Any

MONEY_KEYS = frozenset(
    {
        "net_sales",
        "total_net_sales",
        "net_sales_change",
        "aov",
        "labour_cost",
        "operating_profit",
        "waste_cost",
        "cost",
        "impact",
        "expected_impact",
        "cost_observed",
        "cost_expected",
        "waste_observed",
        "waste_expected",
        "price",
        "unit_cost",
        "previous_unit_cost",
    }
)
COUNT_KEYS = frozenset({"orders", "qty", "units_now", "units_before", "units", "n", "days", "window_days"})
PCT_KEYS = frozenset({"share_pct", "wape", "mape", "holdout_wape", "selection_wape"})
FRACTION_KEYS = frozenset({"interval_level", "level"})  # 0.8 is stated as 80%
# positions, not measures (a calendar's weekday and week numbers would otherwise vouch for almost any small number)
STRUCTURAL_KEYS = frozenset({"horizon_days", "rank", "hour", "weekday", "iso_year", "iso_week"})
ROW_KINDS = {"branches": "branch", "ranking": "branch", "insights": "insight", "alerts": "insight"}
TEXT_KEYS = frozenset(
    {"note", "text", "reason", "reasons", "cause", "driver", "description", "message", "name_en", "name_ar"}
)
DATE_KEYS = frozenset(
    {
        "date",
        "start",
        "end",
        "period",
        "compare_to",
        "month",
        "issued_at",
        "created_at",
        "data_until",
        "training_cutoff",
        "as_of",
        "effective_from",
        "start_date",
        "end_date",
        "business_date_now",
        "local_now",
        "published_at",
        "verified_at",
    }
)
_HIJRI_YEAR = re.compile(r"-(1[34]\d{2})-(?:expected|confirmed|cancelled)$")  # event ids: SA-ramadan-1448-expected
_NUMERIC = re.compile(r"-?\d+(?:\.\d+)?")
_ISO_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
_IDENT = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9_-]*[A-Za-z0-9])?")


def _is_id(key: str) -> bool:
    return (
        key in {"id", "name"} or key.endswith(("_id", "_ids", "_name", "_ref", "_hash", "version")) or key == "source"
    )


def identifiers_in(text: str) -> set[str]:
    """Tokens that mix letters and digits (MILK-1L, PR-DRAFT-1042): names, not measures."""
    return {t for t in _IDENT.findall(text) if re.search(r"[A-Za-z]", t) and re.search(r"\d", t)}


@dataclass(frozen=True)
class Evidence:
    ref: int
    tool: str
    path: str  # e.g. "branches/0/net_sales"
    value: float  # as in the result
    display: float  # as a reader states it (a 0.8 interval level is 80 percent)
    unit: str  # "money" | "pct" | "count" | ""
    currency: str | None = None
    branch_id: str | None = None
    period: str | None = None
    as_of: str | None = None
    source: str = ""
    metric_version: str | None = None
    label: str | None = None  # the result's validation label (demo data), shown with its numbers

    def ref_string(self) -> str:
        """ChatResponse.evidence_refs entry: "ev3|get_kpis|branches/0/net_sales=182450.0|USD|branch=3|..." """
        parts = [f"ev{self.ref}", self.tool, f"{self.path}={self.value!r}", self.currency or self.unit or "-"]
        for key, value in (
            ("branch", self.branch_id),
            ("period", self.period),
            ("as_of", self.as_of),
            ("source", self.source),
            ("metric_version", self.metric_version),
        ):
            if value:
                parts.append(f"{key}={value}")
        return "|".join(parts)


@dataclass(frozen=True)
class _Context:
    tool: str
    source: str = ""
    currency: str | None = None
    result_unit: str | None = None
    branch_id: str | None = None
    period: str | None = None
    as_of: str | None = None
    metric: str = ""
    metric_version: str | None = None
    label: str | None = None

    def within(self, node: dict[str, Any]) -> _Context:
        def text(key: str) -> str | None:
            value = node.get(key)
            return value if isinstance(value, str) else None

        period = text("period") or text("date")
        span = node.get("period")
        if isinstance(span, dict) and span.get("start"):
            period = f"{span.get('start')}..{span.get('end')}"
        unit = text("unit")
        branch = node.get("branch_id")
        return _Context(
            tool=self.tool,
            source=text("source") or self.source,
            currency=text("currency") or self.currency,
            result_unit=unit if unit in ("money", "count") else self.result_unit,
            branch_id=str(branch) if isinstance(branch, (str, int)) else self.branch_id,
            period=period or self.period,
            as_of=text("issued_at") or text("created_at") or self.as_of,
            metric=text("metric") or self.metric,
            metric_version=text("metric_version") or self.metric_version,
            label=text("validation_label") or self.label,
        )


def _unit(key: str, ctx: _Context) -> str:
    key = key.removesuffix("_compare")  # the same measure in the other period
    if key.endswith("_pct") or key in PCT_KEYS or key in FRACTION_KEYS:
        return "pct"
    if key in ("point", "lower", "upper"):
        return "count" if ctx.result_unit == "count" else "money"
    if key in MONEY_KEYS:
        return "money"
    if key in ("value", "baseline", "observed", "expected"):
        if ctx.metric.endswith("_pct"):
            return "pct"
        return "money" if ctx.metric.endswith(("_cost", "_sales", "_profit", "_value")) else ""
    return "count" if key in COUNT_KEYS else ""


class EvidenceLedger:
    """The turn's evidence. `add` returns the result as the model should see it, with tags on every measure."""

    def __init__(self) -> None:
        self.entries: dict[int, Evidence] = {}
        self.dates: set[str] = set()
        # Hijri dates the calendar service gave: (day or "", month or event name, year), e.g. ("1", "Ramadan", "1448")
        self.hijri: set[tuple[str, str, str]] = set()
        self.expected: set[str] = set()  # names of dates it marks "expected": not officially announced yet
        self.identifiers: set[str] = set()
        self.counts: dict[str, set[int]] = {"branch": set(), "insight": set()}  # rows shown ("3 branches")
        self.day_counts: set[int] = set()  # forecast horizons
        self.hours: set[int] = set()

    def merge(self, other: EvidenceLedger) -> int:
        """Take in another ledger's evidence; its entry N becomes N + the returned offset."""
        offset = len(self.entries)
        for ref, e in other.entries.items():
            self.entries[ref + offset] = replace(e, ref=ref + offset)
        for name in ("dates", "hijri", "expected", "identifiers", "day_counts", "hours"):
            getattr(self, name).update(getattr(other, name))
        for kind, seen in other.counts.items():
            self.counts[kind] |= seen
        return offset

    def add(self, tool: str, data: Any, *, source: str = "") -> Any:
        return self._walk(data, _Context(tool=tool, source=source), "", "")

    def _calendar_names(self, node: dict[str, Any]) -> None:
        """A Hijri day ("1 Ramadan 1448") or an event ("Ramadan 1448", the year from its id)."""
        in_id = _HIJRI_YEAR.search(str(node.get("event_id") or ""))
        year = str(node.get("year") or (in_id.group(1) if in_id else ""))
        for name in (node.get(k) for k in ("month_en", "month_ar", "name_en", "name_ar")):
            if not isinstance(name, str) or not name.strip():
                continue
            if year:
                self.hijri.add(("", name, year))
                if node.get("day"):
                    self.hijri.add((str(node["day"]), name, year))
            if node.get("status") == "expected":
                self.expected.add(name)

    def _walk(self, node: Any, ctx: _Context, key: str, path: str) -> Any:
        if isinstance(node, dict):
            if key == "hijri" or "event_id" in node:
                self._calendar_names(node)
            if key == "hijri":  # a date, not measures: its day, month and year are never numbers on their own
                return node
            inner = ctx.within(node)
            return {k: self._walk(v, inner, str(k), f"{path}/{k}" if path else str(k)) for k, v in node.items()}
        if isinstance(node, list):
            if key in ROW_KINDS and all(isinstance(x, dict) for x in node):
                self.counts[ROW_KINDS[key]].add(len(node))
            return [self._walk(x, ctx, key, f"{path}/{i}") for i, x in enumerate(node)]
        if isinstance(node, bool) or node is None:
            return node
        if isinstance(node, str):
            if key in DATE_KEYS:
                self.dates.update(_ISO_DATE.findall(node))
            if _is_id(key):
                self.identifiers.update(identifiers_in(node))
            if key in DATE_KEYS or key in TEXT_KEYS or _is_id(key) or not _NUMERIC.fullmatch(node):
                return node
        if _is_id(key) or key in DATE_KEYS or key in TEXT_KEYS:
            return node
        value = float(node)
        if key in STRUCTURAL_KEYS:
            if key == "horizon_days":
                self.day_counts.add(int(value))
            elif key == "hour":
                self.hours.add(int(value))
            return node
        ref = len(self.entries) + 1
        display = float(Decimal(repr(value)) * 100) if key in FRACTION_KEYS and abs(value) <= 1 else value
        self.entries[ref] = Evidence(
            ref=ref,
            tool=ctx.tool,
            path=path,
            value=value,
            display=display,
            unit=_unit(key, ctx),
            currency=ctx.currency,
            branch_id=ctx.branch_id,
            period=ctx.period,
            as_of=ctx.as_of,
            source=ctx.source,
            metric_version=ctx.metric_version,
            label=ctx.label,
        )
        return f"{node} {{{{ev:{ref}}}}}"
