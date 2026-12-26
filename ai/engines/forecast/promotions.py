"""Task 10: planned promotions as known-future inputs (contract request C-018), behind BE_FORECAST_PROMOTIONS.

OFF by default (BE_FORECAST_PROMOTIONS=0) and, even ON, no model uses these inputs yet: whether promotions help a
tenant is measured first on data that has them (experiment branch; the only evidence so far is the 22 Dec review's
UNVERIFIED public retail replay, docs/handoff/PROMOTIONS.md). This module is the AI side of the contract:

    validate     one row per promotion version (promotion_id, version, branch_ids, business_date_from,
                 business_date_to, status, published_at with UTC offset; discount_value / discount_unit optional);
                 a row that fails is dropped and listed in the warnings
    point in time `known_at(as_of)`: per promotion the latest version published at or before as_of. A cancelled
                 version removes it from then on. A promotion first published AFTER its own start is a backfill: it is
                 never used to forecast its own days (only explained afterwards)
    covariates   `daily_inputs(branch, start, end, as_of)`: per day `promotion` (0/1) and `discount_pct`. Without the
                 `promotions` capability the answer is None (UNKNOWN, never "no promotion"); with it, days up to the
                 dataset's `complete_until` are 0 where nothing runs. No contract carries that date yet (C-018 is
                 proposed), so horizon_inputs treats every day after the snapshot as unknown where nothing runs
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime, time, timezone
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import pandas as pd

from contracts import failures
from data.snapshot import Snapshot

REQUIRED = ("promotion_id", "version", "business_date_from", "business_date_to", "status", "published_at")


def enabled(env: Mapping[str, str]) -> bool:
    return env.get("BE_FORECAST_PROMOTIONS", "0") == "1"


ENABLED = enabled(os.environ)


def config() -> dict[str, object] | bool:
    return {"source": "C-018 promotions", "mode": "inputs_only.v1"} if ENABLED else False


@dataclass(frozen=True)
class Promotion:
    promotion_id: str
    version: int
    branch_ids: tuple[str, ...] | None  # None: every branch
    start: date
    end: date
    status: str
    published_at: datetime
    first_published_at: datetime  # of version 1 (or the earliest version present): detects backfills
    discount_pct: float | None


def parse(rows: pd.DataFrame | None) -> tuple[list[Promotion], list[str]]:
    """Validated promotion versions, and a warning per dropped row."""
    if rows is None or rows.empty:
        return [], []
    if missing := [c for c in REQUIRED if c not in rows.columns]:
        return [], [f"promotions ignored: missing columns {missing}"]
    warnings: list[str] = []
    parsed: list[dict] = []
    for r in rows.to_dict("records"):
        try:
            published = pd.Timestamp(r["published_at"])
            if published.tzinfo is None:
                raise ValueError("published_at has no UTC offset")
            start, end = pd.Timestamp(r["business_date_from"]).date(), pd.Timestamp(r["business_date_to"]).date()
            if end < start:
                raise ValueError("business_date_to before business_date_from")
            if r["status"] not in ("planned", "active", "ended", "cancelled"):
                raise ValueError(f"unknown status {r['status']!r}")
            branches = r.get("branch_ids")
            unit, value = r.get("discount_unit"), r.get("discount_value")
            pct = float(value) if unit == "percent" and value is not None and not pd.isna(value) else None
            parsed.append(
                dict(
                    promotion_id=str(r["promotion_id"]),
                    version=int(r["version"]),
                    branch_ids=None
                    if branches is None or (isinstance(branches, float) and pd.isna(branches))
                    else tuple(str(b) for b in branches),
                    start=start,
                    end=end,
                    status=str(r["status"]),
                    published_at=published.to_pydatetime(),
                    discount_pct=pct,
                )
            )
        except (ValueError, TypeError, KeyError) as exc:
            text = failures.describe("INPUT_ROW_INVALID", exc, f"promotion_id={r.get('promotion_id')}")
            warnings.append(f"promotion {r.get('promotion_id')} v{r.get('version')} ignored: {text}")
    first: dict[str, datetime] = {}
    for p in parsed:
        first[p["promotion_id"]] = min(first.get(p["promotion_id"], p["published_at"]), p["published_at"])
    return [Promotion(**p, first_published_at=first[p["promotion_id"]]) for p in parsed], warnings


def known_at(promotions: list[Promotion], as_of: datetime) -> list[Promotion]:
    """Per promotion, the latest version published at or before as_of; a promotion whose latest known version is
    cancelled is left out. Backfills are handled per day in daily_inputs."""
    latest: dict[str, Promotion] = {}
    for p in promotions:
        if p.published_at <= as_of and (p.promotion_id not in latest or p.version > latest[p.promotion_id].version):
            latest[p.promotion_id] = p
    return [p for p in latest.values() if p.status != "cancelled"]


def horizon_inputs(snapshot: Snapshot, points: list[Any]) -> tuple[pd.DataFrame | None, list[str]]:
    """Per served branch, the promotion inputs on its forecast days as known at the snapshot's end (run only when
    ENABLED). In-process only: no model uses them and nothing is published."""
    table = snapshot.tables.get("promotions")
    if table is None:
        return None, ["promotions switched on but the snapshot has no promotions: not used (unknown, not zero)"]
    parsed, warnings = parse(table)
    branches = snapshot.tables.get("branches")
    zones = (
        {str(b): z for b, z in zip(branches["branch_id"], branches["timezone"], strict=True)}
        if branches is not None and "timezone" in branches.columns
        else {}
    )
    frames = []
    by_branch: dict[str, list[date]] = {}
    for p in points:
        by_branch.setdefault(p.branch_id, []).append(p.date)
    for branch_id, days in sorted(by_branch.items()):
        zone = _zone(zones.get(branch_id))  # the end of the snapshot's last business day, in the branch's zone
        as_of = datetime.combine(snapshot.window[1], time.max, tzinfo=zone)
        # complete only up to the snapshot's last day: no contract declares the promotions complete beyond it yet,
        # so a horizon day without a promotion is unknown, never 0 (CLAUDE.md rule 6; code review, 23 Dec 2026)
        inputs = daily_inputs(parsed, branch_id, min(days), max(days), as_of, snapshot.window[1], zone=zone)
        if inputs is not None:  # only the requested days, not every day between the first and the last (PR #2)
            frames.append(inputs.loc[inputs.index.isin(pd.to_datetime(sorted(set(days))))].assign(branch_id=branch_id))
    out = pd.concat(frames).rename_axis("date").reset_index() if frames else None
    active = 0 if out is None else int(out["promotion"].fillna(0).sum())
    warnings.append(f"promotions: {active} promotion days in the horizon (inputs only, no model uses them yet)")
    return out, warnings


def _zone(name: str | None) -> ZoneInfo | timezone:
    try:
        return ZoneInfo(name) if name else timezone.utc
    except (ZoneInfoNotFoundError, ValueError):
        return timezone.utc


def daily_inputs(
    promotions: list[Promotion] | None,
    branch_id: str,
    start: date,
    end: date,
    as_of: datetime,
    complete_until: date | None = None,
    zone: ZoneInfo | timezone | None = None,
) -> pd.DataFrame | None:
    """date -> promotion (0/1), discount_pct, for start..end as known at as_of. None without the capability (unknown).
    A promotion is used for a day only if it was published before that day began (never forecast with a backfill);
    days after complete_until with no promotion are NaN (unknown), not 0."""
    if promotions is None:
        return None
    days = pd.date_range(start, end, freq="D")
    out = pd.DataFrame({"promotion": 0.0, "discount_pct": 0.0}, index=days)
    if complete_until is not None:
        out.loc[out.index > pd.Timestamp(complete_until), ["promotion", "discount_pct"]] = float("nan")
    for p in known_at(promotions, as_of):
        if p.branch_ids is not None and branch_id not in p.branch_ids:
            continue
        for d in days:
            first = p.first_published_at.astimezone(zone or timezone.utc).date()  # in the branch's zone
            if p.start <= d.date() <= p.end and first < d.date():
                out.loc[d, "promotion"] = 1.0
                out.loc[d, "discount_pct"] = p.discount_pct if p.discount_pct is not None else float("nan")
    return out
