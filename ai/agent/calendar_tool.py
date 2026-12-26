"""get_calendar_context (D5): the trusted branch scope mapped to the Calendar Context Service's exact input.

In the service (data/calendar_context.py, forecast branch, read at b303152) `branches` are structured
BranchCalendarProfile objects; its tool entry `run_tool` takes `branch_ids` (ids) and the session's profiles as
`allowed`. Nothing is renamed: UserContext.branch_ids stays the authorization scope, and this adapter turns it into
profiles. The LLM never sets branch ids: it may name one branch (`branch_id`, checked by the Tool Gateway and again
here) or omit it for all of the user's branches. The service's answer is returned unchanged.

Until the forecast branch merges, the service is agent/calendar_stub.py (same names); then import data.calendar_context
instead and take get_calendar_context out of NO_BACKEND (agent/tools/availability.py).
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from agent import calendar_stub
from agent.context import BranchFacts, TenantFacts
from contracts.tools import UserContext

ARGUMENTS = ("start_date", "end_date", "include_days")  # everything else comes from trusted context


def _error(code: str, message: str) -> dict[str, Any]:
    return {"error": {"code": code, "message": message}}


def run_calendar(
    args: dict[str, Any], user: UserContext, facts: TenantFacts, now: datetime, service: Any = calendar_stub
) -> dict[str, Any]:
    scope = sorted(set(user.branch_ids))  # sorted: the order of the user's branches never changes the answer
    if not scope:
        return _error("unknown_branch", "this user has no branches in scope")
    wanted = str(args["branch_id"]) if args.get("branch_id") else None
    if wanted is not None and wanted not in scope:
        return _error("unknown_branch", "not one of your branches")
    profiles = []
    for branch in scope:
        f = facts.branches.get(branch) or BranchFacts(branch_id=branch)
        profiles.append(
            service.BranchCalendarProfile(
                tenant_id=user.tenant_id,
                branch_id=branch,
                country=f.country,
                jurisdiction=f.jurisdiction,
                city=f.city,
                timezone=f.timezone,
                business_day_cutoff=f.business_day_cutoff,
            )
        )
    arguments = {k: args[k] for k in ARGUMENTS if k in args}
    if wanted is not None:
        arguments["branch_ids"] = [wanted]
    result: dict[str, Any] = service.run_tool(arguments, allowed=profiles, now=now)
    return result
