"""Stand-in for the forecast track's Calendar Context Service (`calendar_context.v1`; data/calendar_context.py on the
branch fix/pre-launch-hardening, read at 10c4de3). Same function name, argument names and output keys.

It fills only what the contract derives from the branch profile alone (local time and business date, computed as the
service does) and reports coverage "none": no Hijri dates, weekends, holidays or events. Replace it with the real
module when that branch merges; never add calendar logic here. The assistant's `get_calendar_context` tool is NOT
wired: blocked on D5 (its `branch_ids` argument clashes with the Tool Gateway's reserved name).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

CONTRACT_VERSION = "calendar_context.v1"
MAX_RANGE_DAYS = 92


@dataclass(frozen=True)
class BranchCalendarProfile:
    """The service's input fields that exist today (schedules, closures and payday arrive with the real module)."""

    tenant_id: str
    branch_id: str
    country: str | None = None
    jurisdiction: str | None = None
    city: str | None = None
    timezone: str | None = None
    business_day_cutoff: time | None = None


def _zone(name: str | None) -> ZoneInfo | None:
    if not name:
        return None
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        return None


def calendar_context(
    branches: Sequence[BranchCalendarProfile],
    start: date,
    end: date,
    as_of: datetime,
    custom_events: Sequence[Any] = (),
) -> dict[str, Any]:
    if as_of.tzinfo is None:
        raise ValueError("as_of must be timezone-aware")
    if end < start or (end - start).days > MAX_RANGE_DAYS:
        raise ValueError(f"invalid_range: {start}..{end} (end on or after start, at most {MAX_RANGE_DAYS} days)")
    if len({b.tenant_id for b in branches}) > 1:
        raise ValueError("one tenant per call")
    out: list[dict[str, Any]] = []
    for profile in branches:
        zone = _zone(profile.timezone)
        local_now = business = None
        if zone is not None:
            local = as_of.astimezone(zone)
            cutoff = profile.business_day_cutoff
            shift = timedelta(hours=cutoff.hour, minutes=cutoff.minute) if cutoff else timedelta(0)
            local_now, business = local.isoformat(), (local - shift).date().isoformat()
        out.append(
            {
                "branch_id": profile.branch_id,
                "country": (profile.country or "").upper() or None,
                "jurisdiction": profile.jurisdiction,
                "city": profile.city,
                "timezone": profile.timezone if zone else None,
                "local_now": local_now,
                "business_date_now": business,
                "coverage": {"status": "none", "missing": ["calendar_service"], "warnings": []},
                "days": [],
                "events": [],
            }
        )
    return {
        "contract_version": CONTRACT_VERSION,
        "calendar_version": "stub",
        "as_of": as_of.isoformat(),
        "branches": out,
    }
