"""Declared facts about each branch and the point-in-time rules that use them (F0).

Everything here is DECLARED by .NET, never inferred from sales: opening hours, the POS source and how far its
data is confirmed complete (data_until), weekly closed days and closure dates. A closure counts only once it
was declared (`as_of`), so a backtest fold never benefits from a closure announced after its origin.
Declared closure dates and weekly closed days have no .NET contract yet (DOTNET_INTEGRATION.md §3.6).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, time
from typing import Literal

import numpy as np
import pandas as pd

from contracts.data import DataSource
from data.calendar import DEFAULT_PAYDAY
from data.snapshot import Snapshot
from engines.forecast.calendar_features import SAUDI_PAYDAY_COUNTRIES

CompletenessBasis = Literal["source_data_until", "observed", "unknown"]


@dataclass(frozen=True)
class Closure:
    """A declared closure. `declared_on` is when it became known; None means it is only known from its own
    date onwards (recorded after the fact), so a backtest never uses it to forecast that day in advance."""

    day: date
    declared_on: date | None = None
    # when a later declaration (an `open` exception, C-017) reopened the day: from then on it is not closed, while a
    # backtest from before still sees the closure; None: never revoked (every production closure today)
    revoked_on: date | None = None

    def known_by(self, as_of: date | None) -> bool:
        if as_of is None:
            return self.revoked_on is None
        return (self.declared_on or self.day) <= as_of and (self.revoked_on is None or as_of < self.revoked_on)


@dataclass(frozen=True)
class BranchMeta:
    """What the engine knows about a branch besides its sales. Declared = sent by .NET, never inferred."""

    source_id: str | None = None
    opens_hour: int | None = None
    closes_hour: int | None = None  # hour of the last trading hour (20 for 20:30)
    data_until: date | None = None  # last complete business day for ALL the source's branches,
    # as the source reports it: the only CONFIRMED completeness
    observed_until: date | None = None  # last day the same source has sales for ANY branch: evidence
    # only, it does not prove THIS branch is complete
    closed_weekdays: frozenset[int] = frozenset()  # declared weekly closed days, 0 = Monday
    closures: tuple[Closure, ...] = ()  # declared closure dates (contract request: see docs)
    # calendar (step 4, engines/forecast/calendar_features.py): from the branch list; payday only when known
    country: str | None = None  # ISO 3166-1 alpha-2
    city: str | None = None
    payday_day: int | None = None  # the 27th for SA (government salary day); else none until declared (D11)
    holidays: tuple[date, ...] = ()  # declared public holidays (benchmarks; no .NET contract yet)
    # daily weather (engines/forecast/weather.py: weather.daily_from_hourly), benchmarks only (no .NET contract);
    # data, not identity: left out of equality and the hash
    weather: pd.DataFrame | None = field(default=None, compare=False, hash=False)
    # the tenant's present for F7 (data_checks.tenant_until), set once per run; None outside a run (benchmarks)
    tenant_until: date | None = field(default=None, compare=False, hash=False)

    @property
    def has_declared_hours(self) -> bool:
        return self.opens_hour is not None and self.closes_hour is not None

    @property
    def complete_until(self) -> date | None:
        """Last day the data is known or believed complete: data_until (confirmed), else observed_until (not)."""
        return self.data_until or self.observed_until

    @property
    def completeness_confirmed(self) -> bool:
        return self.data_until is not None

    @property
    def completeness_basis(self) -> CompletenessBasis:
        return "source_data_until" if self.data_until else "observed" if self.observed_until else "unknown"

    def closed_dates(self, as_of: date | None = None) -> set[date]:
        return {c.day for c in self.closures if c.known_by(as_of)}

    def is_declared_closed(self, day: date, as_of: date | None = None) -> bool:
        return day.weekday() in self.closed_weekdays or day in self.closed_dates(as_of)


def overnight(meta: BranchMeta | None) -> bool:
    """The branch trades past midnight (e.g. opens 16:00, closes 02:00)."""
    return (
        meta is not None
        and meta.opens_hour is not None
        and meta.closes_hour is not None
        and meta.closes_hour < meta.opens_hour
    )


def _hour(t: object) -> int | None:
    if t is None or (isinstance(t, float) and pd.isna(t)):
        return None
    if isinstance(t, time):
        return t.hour
    try:
        return int(str(t)[:2])
    except ValueError:
        return None


def sales_sources(snapshot: Snapshot) -> dict[str, list[DataSource]]:
    """branch id -> the sources that deliver its sales, in capability order: those declaring `sales`, or, when none of
    a branch's sources declares it, its POS sources (as before F10)."""
    matching: dict[str, list[DataSource]] = {}
    for source in snapshot.capabilities.sources:
        if source.kind == "pos" or "sales" in source.capabilities:
            for b in source.branch_ids:
                matching.setdefault(str(b), []).append(source)
    return {b: [s for s in found if "sales" in s.capabilities] or found for b, found in matching.items()}


MAX_SOURCE_LAG_DAYS = 14  # a history import (kind "file") further behind the most advanced source has ended


def confirmed_until(sources: list[DataSource]) -> date | None:
    """F10: a day is complete only when every LIVE sales source of the branch has delivered it: the earliest
    data_until among the sources that report one, leaving out only a history import (`kind: "file"`) more than
    MAX_SOURCE_LAG_DAYS behind the most advanced source: it has ended and owes no later day. A live source that lags
    (an outage) still holds completeness back, so the days it owes are never trained on as complete (code review,
    23 Dec 2026). A source without a data_until can neither confirm nor hold back completeness (independent review,
    22 Dec 2026: the first version took the earliest over every source, so a CSV history import excluded the
    branch, and an unconfirmed source switched off the partial-day protection). With one source: its data_until."""
    dated = [(s, s.data_until) for s in sources if s.data_until is not None]
    if not dated:
        return None
    newest = max(d for _, d in dated)
    return min(d for s, d in dated if not (s.kind == "file" and (newest - d).days > MAX_SOURCE_LAG_DAYS))


def completeness_notes(snapshot: Snapshot) -> list[str]:
    """The run's warnings for sources left out of a branch's completeness (one line per source)."""
    ended: dict[str, list[str]] = {}
    lagging: dict[str, list[str]] = {}
    unconfirmed: dict[str, list[str]] = {}
    for branch_id, sources in sorted(sales_sources(snapshot).items()):
        if len(sources) < 2:
            continue
        dated = [s.data_until for s in sources if s.data_until is not None]
        newest = max(dated) if dated else None
        for s in sources:
            if s.data_until is None:
                unconfirmed.setdefault(s.source_id, []).append(branch_id)
            elif newest is not None and (newest - s.data_until).days > MAX_SOURCE_LAG_DAYS:
                (ended if s.kind == "file" else lagging).setdefault(
                    f"{s.source_id} (data_until {s.data_until})", []
                ).append(branch_id)
    notes = [f"source {k} is a history import more than {MAX_SOURCE_LAG_DAYS} days behind another sales source of "
             f"branches {v}: treated as ended, not as owing the later days" for k, v in ended.items()]  # fmt: skip
    notes += [f"source {k} is more than {MAX_SOURCE_LAG_DAYS} days behind another sales source of branches {v}: "
              "their data counts as complete only up to its data_until" for k, v in lagging.items()]  # fmt: skip
    notes += [f"source {k} reports no data_until for branches {v}: it neither confirms nor holds back their "
              "completeness" for k, v in unconfirmed.items()]  # fmt: skip
    return notes


def branch_meta(snapshot: Snapshot) -> dict[str, BranchMeta]:
    """What is DECLARED about each branch: opening hours (branch list), its POS source and that source's
    data_until, plus observed_until = the last day the same source has sales for any branch.

    Declared closure dates and weekly closed days have no .NET contract yet (DOTNET_INTEGRATION.md §3.6), so
    they are empty here: no closure is ever inferred from empty POS days."""
    covering = sales_sources(snapshot)
    sources = {b: found[0] for b, found in covering.items()}  # the branch's source id: its first sales source
    sales = snapshot.tables["sales-lines"]
    last_sale = pd.to_datetime(sales["business_date"]).groupby(sales["branch_id"].astype(str)).max()
    branches = snapshot.tables.get("branches")
    rows = branches.to_dict("records") if branches is not None else []
    source_of = {
        str(r["branch_id"]): (
            sources[str(r["branch_id"])].source_id if str(r["branch_id"]) in sources else r.get("source_id")
        )
        for r in rows
    }
    observed: dict[str | None, date] = {}
    for bid, day in last_sale.items():
        key = source_of.get(str(bid))
        observed[key] = max(observed.get(key, day.date()), day.date())
    out = {}
    for r in rows:
        bid = str(r["branch_id"])
        out[bid] = BranchMeta(
            source_id=source_of[bid],
            opens_hour=_hour(r.get("opens")),
            closes_hour=_hour(r.get("closes")),
            data_until=confirmed_until(covering.get(bid, [])),
            observed_until=observed.get(source_of[bid]),
            country=(country := _text(r.get("country"), upper=True)),
            city=_text(r.get("city")),
            payday_day=DEFAULT_PAYDAY if country in SAUDI_PAYDAY_COUNTRIES else None,
        )
    return out


def _text(v: object, upper: bool = False) -> str | None:
    if v is None or (isinstance(v, float) and np.isnan(v)) or not str(v).strip():
        return None
    return str(v).strip().upper() if upper else str(v).strip()


def apply_declared_closures(forecast: pd.DataFrame, meta: BranchMeta, as_of: date | None) -> pd.DataFrame:
    """Set declared closure dates to 0. Point in time: only closures known by `as_of` are used (None = the live
    run, where everything in the snapshot is known), so a backtest never benefits from a closure announced
    after its origin."""
    shut = forecast.index.isin([pd.Timestamp(d) for d in meta.closed_dates(as_of)])
    if not shut.any():
        return forecast
    out = forecast.copy()
    out.loc[shut, "point"] = 0.0
    if "method" in out.columns:
        out.loc[shut, "method"] = "declared_closure"
        out.loc[shut, "source_date"] = None
        out.loc[shut, "source_value"] = np.nan
    return out
