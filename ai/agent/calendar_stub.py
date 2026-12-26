"""Stand-in for the forecast track's Calendar Context Service (`calendar_context.v1`; data/calendar_context.py on the
branch fix/pre-launch-hardening, read at b303152). Same function names, argument names, output keys and error codes:
`calendar_context` takes structured `branches` (BranchCalendarProfile); its tool entry `run_tool` takes `branch_ids`
and the session's profiles as `allowed`.

It fills only what the contract derives from the branch profile alone (local time and business date, computed as the
service does) and reports coverage "none": no Hijri dates, weekends, holidays or events. Replace it with the real
module when that branch merges (agent/calendar_tool.py's import); never add calendar logic here.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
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


def run_tool(
    arguments: Mapping[str, Any],
    *,
    allowed: Sequence[BranchCalendarProfile],
    now: datetime,
    custom_events: Sequence[Any] = (),
) -> dict[str, Any]:
    """The service's tool entry: validate, call calendar_context, drop `days` when include_days is false. Errors come
    back as {"error": {"code", "message"}}."""

    def error(code: str, message: str) -> dict[str, Any]:
        return {"error": {"code": code, "message": message}}

    if unknown := set(arguments) - {"branch_ids", "start_date", "end_date", "include_days"}:
        return error("invalid_arguments", f"unknown arguments: {sorted(unknown)}")
    try:
        start = date.fromisoformat(str(arguments["start_date"]))
        end = date.fromisoformat(str(arguments["end_date"]))
    except (KeyError, ValueError):
        return error("invalid_arguments", "start_date and end_date must be YYYY-MM-DD dates")
    if end < start or (end - start).days > MAX_RANGE_DAYS:
        return error("invalid_range", f"end_date must be on or after start_date, at most {MAX_RANGE_DAYS} days later")
    by_id = {b.branch_id: b for b in allowed}
    wanted = arguments.get("branch_ids")
    if wanted is not None:
        if not isinstance(wanted, list) or not all(isinstance(b, str) for b in wanted) or len(wanted) > 50:
            return error("invalid_arguments", "branch_ids must be a list of at most 50 branch ids")
        if missing := [b for b in wanted if b not in by_id]:
            return error("unknown_branch", f"not one of your branches: {missing}")
    selected = [by_id[b] for b in wanted] if wanted is not None else list(allowed)
    include_days = arguments.get("include_days", True)
    if not isinstance(include_days, bool):
        return error("invalid_arguments", "include_days must be true or false")
    try:
        result = calendar_context(selected, start, end, now, custom_events)
    except ValueError as exc:
        if "tenant" in str(exc):
            return error("tenant_mismatch", "the session's branches belong to more than one tenant")
        return error("invalid_request", str(exc))
    if not include_days:
        for b in result["branches"]:
            b.pop("days")
    return result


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
