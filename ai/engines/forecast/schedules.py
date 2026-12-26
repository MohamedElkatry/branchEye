"""Task 11: declared weekly schedules and one-off closures (contract request C-017), behind BE_FORECAST_WEEKLY_CLOSURES.

OFF by default (BE_FORECAST_WEEKLY_CLOSURES=0): nothing is read and the output is unchanged. ON, and only when the
snapshot carries the C-017 tables (`schedules`, `closures`; docs/handoff/WEEKLY_CLOSURES.md):

    schedules   one row per branch, schedule version and weekday: branch_id, schedule_version, effective_from,
                effective_to (empty = open-ended), published_at (with UTC offset), weekday (0 = Monday), open (bool)
    closures    one row per closure version: branch_id, closure_id, version, date, kind ("closed" | "open"),
                declared_on (with UTC offset; empty = known only from its own date), status ("active" | "cancelled")

Every closed weekday of a schedule version becomes a DATED declared closure (closures.Closure) from its
effective_from to its effective_to (or the horizon's end), declared on the version's published_at. The engine already
treats dated closures point in time (Closure.known_by): a backtest origin before the publication never sees them, a
day before effective_from is never closed, and the forecast day says `declared_closed` (C-015). One-off closures are
added the same way; an `open` exception removes that date's scheduled closure.

Known limits (documented, not hidden): an `open` exception or a cancellation is applied as known at the snapshot's
end, so a backtest origin before it already sees it (rare and short-lived); missing POS data never creates a closure.
Rows that fail validation are dropped and listed in the returned warnings.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import replace
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import pandas as pd

from contracts import failures
from data.snapshot import Snapshot
from engines.forecast.closures import BranchMeta, Closure

SCHEDULE_COLUMNS = ("branch_id", "schedule_version", "effective_from", "published_at", "weekday", "open")
CLOSURE_COLUMNS = ("branch_id", "closure_id", "version", "date", "kind", "status")


def enabled(env: Mapping[str, str]) -> bool:
    return env.get("BE_FORECAST_WEEKLY_CLOSURES", "0") == "1"


ENABLED = enabled(os.environ)


def config() -> dict[str, object] | bool:
    """For the config hash: off changes nothing, so it is not in the hash."""
    return {"source": "C-017 schedules + closures", "mode": "dated_closures.v1"} if ENABLED else False


def _empty(v: object) -> bool:
    """None, "", NaN or NaT: pandas reads an empty cell of a datetime column as NaT, which is truthy and compares
    with nothing (code review, 23 Dec 2026)."""
    if v is None or (isinstance(v, str) and v == ""):
        return True
    try:
        return bool(pd.isna(v))
    except (TypeError, ValueError):
        return False


def _instant(v: object) -> datetime | None:
    if _empty(v):
        return None
    t = pd.Timestamp(v)
    if t.tzinfo is None:
        raise ValueError(f"{v!r} has no UTC offset")
    return t.to_pydatetime()


def _day(v: object) -> date | None:
    if _empty(v):
        return None
    return pd.Timestamp(v).date()


def apply(metas: Mapping[str, BranchMeta], snapshot: Snapshot, horizon_days: int) -> tuple[dict, list[str]]:
    """The metas with the C-017 closures added (run only when ENABLED), and the run's warnings."""
    tables = snapshot.tables
    if "schedules" not in tables and "closures" not in tables:
        return dict(metas), ["weekly closures switched on but the snapshot has no schedules or closures: not used"]
    until = snapshot.window[1] + timedelta(days=horizon_days + 14)
    branches = tables.get("branches")
    zones = (
        {str(b): z for b, z in zip(branches["branch_id"], branches["timezone"], strict=True)}
        if branches is not None and "timezone" in branches.columns
        else {}
    )
    found, warnings = closures_from_tables(tables.get("schedules"), tables.get("closures"), until, zones)
    out = dict(metas)
    for branch_id, extra in found.items():
        meta = out.get(branch_id, BranchMeta())
        out[branch_id] = replace(meta, closures=(*meta.closures, *extra))
    warnings.append(f"weekly closures: {sum(len(v) for v in found.values())} declared closure days read")
    return out, warnings


def _local_date(instant: datetime, zone: str | None) -> date:
    """The branch's business date of a publication time (origins are business dates in the branch's zone)."""
    try:
        return instant.astimezone(ZoneInfo(zone or "UTC")).date()
    except (ZoneInfoNotFoundError, ValueError):
        return instant.astimezone(ZoneInfo("UTC")).date()


def closures_from_tables(
    schedules: pd.DataFrame | None,
    closures: pd.DataFrame | None,
    until: date,
    zones: Mapping[str, str | None] | None = None,
) -> tuple[dict[str, tuple[Closure, ...]], list[str]]:
    """branch id -> dated declared closures up to `until`, and the warnings for rows that were dropped. Each date
    follows the LATEST-published schedule version covering it (a new version supersedes an older one, never adds to
    it), declared on that version's publication, as a business date in the branch's zone (`zones`: branch id -> IANA
    name; UTC when unknown)."""
    zones = zones or {}
    warnings: list[str] = []
    out: dict[str, set[tuple[date, date | None, date | None]]] = {}  # day, declared on, revoked on
    versions: dict[str, list[tuple[datetime, date, date, set[int]]]] = {}
    if schedules is not None and len(schedules):
        if missing := [c for c in SCHEDULE_COLUMNS if c not in schedules.columns]:
            return {}, [f"schedules ignored: missing columns {missing}"]
        for (branch, version), g in schedules.groupby(["branch_id", "schedule_version"], sort=True):
            try:
                start, end = _day(g["effective_from"].iloc[0]), _day(g.get("effective_to", pd.Series([None])).iloc[0])
                published = _instant(g["published_at"].iloc[0])
                days = {int(w): bool(o) for w, o in zip(g["weekday"], g["open"], strict=True)}
                stop = min(end or until, until)
            except (ValueError, TypeError) as exc:
                text = failures.describe("INPUT_ROW_INVALID", exc, f"branch_id={branch} schedule_version={version}")
                warnings.append(f"schedule {branch} {version} ignored: {text}")
                continue
            if start is None or published is None or set(days) != set(range(7)):
                warnings.append(
                    f"schedule {branch} {version} ignored: needs effective_from, published_at and 7 weekdays"
                )
                continue
            if not any(days.values()):
                warnings.append(f"schedule {branch} {version} ignored: every day closed (use closures)")
                continue
            closed = {w for w, is_open in days.items() if not is_open}
            versions.setdefault(str(branch), []).append((published, start, stop, closed))
    for branch, vs in versions.items():  # per date, the latest-published version covering it decides
        d, last = min(v[1] for v in vs), max(v[2] for v in vs)
        while d <= last:
            covering = [v for v in vs if v[1] <= d <= v[2]]
            if covering:
                published, _, _, closed = max(covering, key=lambda v: v[0])
                if d.weekday() in closed:
                    out.setdefault(branch, set()).add((d, _local_date(published, zones.get(branch)), None))
            d += timedelta(days=1)
    if closures is not None and len(closures):
        if missing := [c for c in CLOSURE_COLUMNS if c not in closures.columns]:
            warnings.append(f"closures ignored: missing columns {missing}")
        else:
            latest = closures.sort_values("version").groupby(["branch_id", "closure_id"], sort=True).tail(1)
            one_offs: dict[tuple[str, date], list[tuple[datetime, int, str, str, date | None]]] = {}
            for row in latest.itertuples(index=False):
                try:
                    day, declared = _day(row.date), _instant(getattr(row, "declared_on", None))
                except (ValueError, TypeError) as exc:
                    text = failures.describe("INPUT_ROW_INVALID", exc, f"branch_id={row.branch_id}")
                    warnings.append(f"closure {row.branch_id} {row.closure_id} ignored: {text}")
                    continue
                if day is None or row.kind not in ("closed", "open"):
                    warnings.append(f"closure {row.branch_id} {row.closure_id} ignored: needs a date and kind")
                    continue
                if row.status == "cancelled":
                    continue  # a cancelled one-off adds nothing (and never removes the weekly schedule's closure)
                branch = str(row.branch_id)
                local = _local_date(declared, zones.get(branch)) if declared else None
                when = declared or datetime.combine(day, time.min, tzinfo=timezone.utc)  # no declared_on: its day
                one_offs.setdefault((branch, day), []).append((when, int(row.version), str(row.closure_id), row.kind,
                                                               local))  # fmt: skip
            # one date's one-offs in the order they were declared (ties: version, closure_id), never in row order: a
            # closed one adds a closure known from its declaration; an open one revokes the closures known so far
            # from its declaration on, so a backtest from before still sees them (PR #2 review, 23 Dec 2026)
            for (branch, day), entries in sorted(one_offs.items()):
                dates = out.setdefault(branch, set())
                for _, _, _, kind, local in sorted(entries, key=lambda x: x[:3]):
                    if kind == "closed":
                        dates.add((day, local, None))
                        continue
                    for item in [x for x in dates if x[0] == day and x[2] is None]:
                        dates.discard(item)
                        dates.add((day, item[1], local or day))
    return {
        b: tuple(Closure(d, declared_on=k, revoked_on=r) for d, k, r in sorted(v, key=lambda x: (x[0], str(x[1]))))
        for b, v in out.items()
    }, warnings
