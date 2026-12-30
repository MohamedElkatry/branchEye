"""Totals and shares made by code (user test 1, fault family 5; owner's choice, 30 Dec 2026: "the code sums").

A total is the sum of one additive amount over rows of the user's own branches in this turn's results, and a ratio or a
share is made from such sums, never averaged. Each one becomes an entry of the turn's evidence ledger with its parts
named, so the validator renders it like any other figure. No total is read from a tenant-wide field.
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import replace
from decimal import Decimal

from agent.evidence import Evidence, EvidenceLedger

# amounts whose sum over branches means something; a percentage, an average or a price never does
ADDITIVE = frozenset({"net_sales", "operating_profit", "waste_cost", "labour_cost", "orders", "qty", "cost"})
# a ratio as (numerator, denominator) amounts; percentages whose amounts a result does not carry are not listed
RATIOS = {"operating_margin_pct": ("operating_profit", "net_sales")}


class NotSummable(ValueError):
    """The parts cannot make one total (or one ratio): the answer says the total is unavailable."""


def _field(e: Evidence) -> str:
    return e.path.rsplit("/", 1)[-1]


def total(ledger: EvidenceLedger, refs: list[int], allowed: Collection[str]) -> int:
    """The sum of the entries `refs` as a new entry; returns its ref. `allowed`: the user's branches."""
    parts = [ledger.entries[r] for r in refs if r in ledger.entries]
    if not parts or len(parts) != len(refs):
        raise NotSummable("an unknown part")
    fields = {_field(e) for e in parts}
    if len(fields) != 1 or next(iter(fields)) not in ADDITIVE:
        raise NotSummable(f"not one additive amount: {sorted(fields)}")
    branches = [e.branch_id for e in parts]
    if None in branches or len(set(branches)) != len(branches):
        raise NotSummable("a part without its branch, or a branch twice")
    if not set(branches) <= {str(b) for b in allowed}:
        raise NotSummable("a branch outside the user's scope")
    for name in ("unit", "currency", "period", "label"):
        if len({getattr(e, name) for e in parts}) != 1:
            raise NotSummable(f"parts differ in {name}")
    value = float(sum(Decimal(repr(e.value)) for e in parts))
    return _add(ledger, parts[0], f"sum({'+'.join(f'ev{r}' for r in refs)})/{_field(parts[0])}", value, value)


def ratio(ledger: EvidenceLedger, top: int, bottom: int) -> int:
    """`top` / `bottom` in percent as a new entry (two amounts of one period and currency); returns its ref."""
    a, b = ledger.entries.get(top), ledger.entries.get(bottom)
    if a is None or b is None or b.value == 0:
        raise NotSummable("an unknown part, or nothing to divide by")
    if a.unit != b.unit or a.currency != b.currency or a.period != b.period:
        raise NotSummable("the two amounts are not of one unit, currency and period")
    value = float(Decimal(repr(a.value)) / Decimal(repr(b.value)) * 100)
    return _add(ledger, b, f"ratio(ev{top}/ev{bottom})", value, round(value, 1), unit="pct", currency=None)


def _add(ledger: EvidenceLedger, like: Evidence, path: str, value: float, display: float, **over: object) -> int:
    ref = len(ledger.entries) + 1
    ledger.entries[ref] = replace(
        like,
        ref=ref,
        tool="code",
        path=path,
        value=value,
        display=display,
        branch_id=None,
        source="computed by code from the evidence it names",
        **over,  # type: ignore[arg-type]
    )
    return ref
