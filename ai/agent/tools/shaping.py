"""What a tool result looks like when the LLM reads it (plan ASSISTANT_AGENTS.md G2, G3, G5, §5.2).

1. Scope, in code, as a second layer after .NET (C-034): a result naming another tenant is refused; a row naming a
   branch outside the user's scope makes a generic result refused (it may also have fed totals). Known shapes are
   trimmed instead: the forecast keeps only the user's branches. Rows that carry no branch_id cannot be attributed;
   .NET's C-034 is the control for those.
2. Size: only the fields the answer needs (one real ForecastResult is ~69 KB, mostly diagnostics).
3. Status: ok, partial, insufficient or no_data, so missing data is said, never read as zero.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any

from agent.errors import ErrorCode
from agent.tools.catalog import FORECAST_HORIZON_DAYS
from contracts.common import branch_id
from contracts.tools import UserContext

FORECAST_NOTES = (
    "Forecast: an internal estimate from the forecast engine, not an official KPI.",
    "Show the validation_label next to forecast numbers.",
    "There is no weekly total; never add days together.",
    "lower/upper appear only where the branch's intervals were validated; elsewhere there is no interval.",
)
AOV_NOTE = "Average order value forecasts have no interval."
# Rows of one get_forecast answer: 5 branches x 14 days. More branches get fewer days each (never fewer than one), and
# the note says so: a 50-branch, 14-day answer would be ~90 KB and be refused as too large instead.
MAX_FORECAST_ROWS = 70


@dataclass
class Shaped:
    data: Any = None
    status: str = "ok"
    notes: list[str] = field(default_factory=list)
    dropped: int = 0  # rows outside the user's scope that .NET sent and the gateway removed
    error: ErrorCode | None = None
    missing: list[str] = field(default_factory=list)  # asked branches with no forecast
    stale_since: str | None = None  # the date old data dates from (forecast issue date, latest insight period)


def _in_scope(bid: Any, allowed: frozenset[str]) -> bool:
    try:
        return branch_id(bid) in allowed
    except ValueError:  # a float, a bool, a list, text with a space...: fail closed
        return False


def scope_scan(obj: Any, allowed: frozenset[str], tenant: str) -> tuple[int, bool]:
    """(rows whose branch_id is outside `allowed`, whether any tenant_id names another tenant)."""
    out_of_scope, foreign = 0, False
    stack = [obj]
    while stack:
        cur = stack.pop()
        if isinstance(cur, dict):
            tid = cur.get("tenant_id")
            if isinstance(tid, str) and tid != tenant:
                foreign = True
            bid = cur.get("branch_id")
            if bid is not None and not _in_scope(bid, allowed):  # an id the gateway cannot read is never the user's
                out_of_scope += 1
            keyed = cur.get("by_branch")  # a map keyed by branch id (AlertsSummary.by_branch): its keys are branches
            if isinstance(keyed, dict):
                out_of_scope += sum(str(k) not in allowed for k in keyed)
            stack.extend(cur.values())
        elif isinstance(cur, list):
            stack.extend(cur)
    return out_of_scope, foreign


def _empty(data: Any) -> bool:
    if data is None:
        return True
    if isinstance(data, list):
        return not data
    if isinstance(data, dict):
        lists = [v for v in data.values() if isinstance(v, list)]
        return bool(lists) and all(not v for v in lists)
    return False


def tenant_wide(obj: Any) -> bool:
    """Whether any part of `obj` may cover more than one branch: an explicit `branch_id: null`; a `scope` word other
    than "branch" (ScreenScope is an open set: "network" today, maybe "region" later; any case); a "branch" scope that
    names no branch (a serializer that leaves nulls out); or a `scope` object without a branch (Scope). Such a part
    can sum branches the user may not see."""
    stack = [obj]
    while stack:
        cur = stack.pop()
        if isinstance(cur, dict):
            scope = cur.get("scope")
            if "branch_id" in cur and cur["branch_id"] is None:
                return True
            if isinstance(scope, str) and (scope.strip().lower() != "branch" or cur.get("branch_id") is None):
                return True
            if isinstance(scope, dict) and scope.get("branch_id") is None:
                return True
            stack.extend(cur.values())
        elif isinstance(cur, list):
            stack.extend(cur)
    return False


def sees_every_branch(user: UserContext, tenant_branches: frozenset[str] | None, others: int) -> bool:
    """Proof that the user sees the whole tenant: its branch list is known and inside the user's, and the result holds
    no row of a branch the user may not see (that would disprove it). Unknown is not proof (H4)."""
    return tenant_branches is not None and tenant_branches <= frozenset(user.branch_ids) and not others


def _generic(data: Any, user: UserContext, tenant_branches: frozenset[str] | None = None) -> Shaped:
    """A result of a shape the gateway does not trim is shown whole or refused whole: refused when it names another
    tenant, holds a row (or a branch-keyed count) of a branch outside the user's scope, or holds a tenant-wide part
    (a network total) for a user who is not proven to see every branch (ENGINES_PRODUCTION_AUDIT H4)."""
    out_of_scope, foreign = scope_scan(data, frozenset(user.branch_ids), user.tenant_id)
    if foreign or out_of_scope:
        return Shaped(error=ErrorCode.SCOPE_VIOLATION, dropped=out_of_scope)
    if tenant_wide(data) and not sees_every_branch(user, tenant_branches, out_of_scope):
        return Shaped(error=ErrorCode.SCOPE_VIOLATION)
    return Shaped(data=data, status="no_data" if _empty(data) else "ok")


def _branch_summary(b: dict[str, Any]) -> dict[str, Any]:
    out = {k: b[k] for k in ("branch_id", "status", "model", "training_cutoff", "data_until") if b.get(k) is not None}
    intervals = b.get("intervals")
    if isinstance(intervals, dict):
        out["intervals"] = {"accepted": intervals.get("accepted"), "level": intervals.get("level")}
    served = (b.get("selection") or {}).get("served") or b.get("model")
    for bt in b.get("backtests") or []:
        if isinstance(bt, dict) and bt.get("method") == served:  # the served model's untouched-holdout error
            out["backtest"] = {"holdout_wape": bt.get("holdout_wape"), "holdout_mase": bt.get("holdout_mase")}
            break
    if b.get("status") != "forecast" and b.get("reasons"):
        out["reasons"] = list(b["reasons"])[:3]
    return out


INSIGHT_FIELDS = ("kind", "title_key", "params", "scope", "period", "expected_impact")


def _insights(
    args: dict[str, Any], data: Any, user: UserContext, tenant_branches: frozenset[str] | None = None
) -> Shaped:
    """Insights are the one channel for anomaly and product findings. A read holds every published run (oldest first,
    like the mock) and every branch: keep the latest run, the user's branches, and the asked branch and kind. A
    tenant-wide row (no branch in its scope) sums every branch, so it is kept only when `tenant_branches` proves the
    user sees them all (ENGINES_PRODUCTION_AUDIT H4); unknown is not proof."""
    items = data.get("items") if isinstance(data, dict) else data
    if not isinstance(items, list) or not all(isinstance(i, dict) for i in items):
        return Shaped(error=ErrorCode.BAD_RESULT)
    if items and all(isinstance(i.get("items"), list) for i in items):  # published runs: {"run_id", "items"}
        items = items[-1]["items"]
    allowed = frozenset(user.branch_ids)
    others, foreign = scope_scan(items, allowed, user.tenant_id)
    if foreign:
        return Shaped(error=ErrorCode.SCOPE_VIOLATION)
    wanted = str(args["branch_id"]) if args.get("branch_id") else None
    # a row of a branch the user may not see disproves "sees every branch", whatever the facts say
    sees_all = tenant_branches is not None and tenant_branches <= allowed and not others
    rows, dropped = [], 0
    for item in items:
        if not isinstance(item, dict):
            return Shaped(error=ErrorCode.BAD_RESULT)
        out_of_scope, _ = scope_scan(item, allowed, user.tenant_id)
        if out_of_scope:
            dropped += 1
            continue
        branch = (item.get("scope") or {}).get("branch_id")
        branch = None if branch is None else branch_id(branch)  # .NET may send ints (C-075); scope_scan passed it
        if branch is None and not sees_all:
            dropped += 1
            continue
        if wanted is not None and branch not in (None, wanted):
            continue
        if args.get("kind") and item.get("kind") != args["kind"]:
            continue
        rows.append({k: item[k] for k in INSIGHT_FIELDS if item.get(k) is not None})
    return Shaped(data={"insights": rows}, status="ok" if rows else "no_data", dropped=dropped)


def _forecast(args: dict[str, Any], data: Any, user: UserContext) -> Shaped:
    items = data.get("items") if isinstance(data, dict) and "items" in data else [data]
    if not isinstance(items, list) or not all(isinstance(i, dict) for i in items):
        return Shaped(error=ErrorCode.BAD_RESULT)
    allowed = frozenset(user.branch_ids)
    out_of_scope, foreign = scope_scan(items, allowed, user.tenant_id)
    if foreign:
        return Shaped(error=ErrorCode.SCOPE_VIOLATION)
    target = str(args.get("target") or "net_sales")
    wanted = frozenset({str(args["branch_id"])}) if args.get("branch_id") else allowed
    horizon = int(args.get("horizon_days") or FORECAST_HORIZON_DAYS)
    notes = list(FORECAST_NOTES) + ([AOV_NOTE] if target == "aov" else [])
    runs = [it for it in items if it.get("target", "net_sales") == target]
    if not runs:
        return Shaped(
            data={"target": target, "branches": [], "points": []}, status="no_data", notes=notes, dropped=out_of_scope
        )
    latest = max(runs, key=lambda it: str((it.get("run") or {}).get("created_at") or ""))
    by_branch: dict[str, list[dict[str, Any]]] = {}
    for p in latest.get("points") or []:
        if not isinstance(p, dict) or str(p.get("branch_id")) not in wanted:
            continue
        h = p.get("horizon_days")
        if not isinstance(h, int) or isinstance(h, bool) or not 1 <= h <= horizon:  # no row past the asked horizon
            continue
        rows = by_branch.setdefault(str(p.get("branch_id")), [])
        if all(r["horizon_days"] != h for r in rows):  # one row per day
            rows.append(p)
    days = max(1, min(horizon, MAX_FORECAST_ROWS // max(1, len(by_branch))))
    cut = any(len(rows) > days for rows in by_branch.values())
    kept = sorted(by_branch)[: MAX_FORECAST_ROWS // days]  # more branches than rows: the first ones, said in a note
    left_out = sorted(set(by_branch) - set(kept))
    points: list[dict[str, Any]] = []
    for p in (p for b in kept for p in sorted(by_branch[b], key=lambda p: p["horizon_days"])):
        if p["horizon_days"] > days:
            continue
        row: dict[str, Any] = {k: p[k] for k in ("branch_id", "date", "horizon_days", "point") if k in p}
        if target != "aov" and p.get("lower") is not None and p.get("upper") is not None:
            row["lower"], row["upper"] = p["lower"], p["upper"]
            if p.get("interval_level") is not None:
                row["interval_level"] = p["interval_level"]
        points.append(row)
    branches = [
        _branch_summary(b)
        for b in latest.get("branches") or []
        if isinstance(b, dict) and str(b.get("branch_id")) in wanted - set(left_out)
    ]
    with_points = {str(p["branch_id"]) for p in points}
    without = sorted(wanted - with_points - set(left_out))
    if cut:
        notes.append(
            f"Only the first {days} days are shown for each branch (row limit): ask for one branch to see "
            f"all {horizon} days."
        )
    if left_out:
        notes.append(f"Row limit: branch(es) {', '.join(left_out)} left out; ask for one branch at a time.")
    if not points:
        status = "no_data"
    elif without or cut or left_out:
        status = "partial"
        if without:
            notes.append(f"No forecast for branch(es) {', '.join(without)}; see their status and reasons.")
    elif (judged := [b for b in branches if b.get("branch_id") in with_points]) and all(
        b.get("status") == "short_history" for b in judged
    ):
        status = "insufficient"
    else:
        status = "ok"
    if any(b.get("status") == "short_history" for b in branches):
        notes.append("short_history branches have little history: their forecasts are less certain.")
    run = latest.get("run") or {}
    head = {
        "target": target,
        "unit": latest.get("unit"),
        "currency": latest.get("currency"),
        "issued_at": run.get("created_at"),
        "horizon_days": min(days, int(latest.get("horizon_days") or horizon)),
        "evaluation_status": latest.get("evaluation_status"),
        "validation_label": latest.get("validation_label"),
        "production_validated": latest.get("production_validated"),
        "data_origin": latest.get("data_origin"),
    }
    shaped = {k: v for k, v in head.items() if v is not None}
    shaped["branches"], shaped["points"] = branches, points
    return Shaped(data=shaped, status=status, notes=notes, dropped=out_of_scope, missing=without)


INSIGHTS_STALE_DAYS = 14


def _issued(value: Any) -> datetime | None:
    try:
        stamp = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return stamp if stamp.tzinfo else None


def size_of(data: Any) -> int:
    return len(json.dumps(data, default=str, ensure_ascii=False))


def _calendar(
    data: Any, user: UserContext, max_bytes: int | None = None, tenant_branches: frozenset[str] | None = None
) -> Shaped:
    """The service's answer with a status from its own coverage, unchanged when it fits in `max_bytes`. A longer one
    first loses its daily rows (one branch and month is about 14 KB), then lists the branches that share one calendar
    together. Each step is said in a note, so the model can ask for less."""
    out = _generic(data, user, tenant_branches)
    branches = data.get("branches") if isinstance(data, dict) else None
    if out.error is not None or not isinstance(branches, list):
        return out
    rows = [b for b in branches if isinstance(b, dict)]
    levels = {str(b.get("branch_id")): (b.get("coverage") or {}).get("status") for b in rows}
    uncovered = [b for b, level in levels.items() if level == "none"]
    if len(uncovered) == len(levels) and not any(b.get("events") for b in rows):
        out.status = "no_data"
    elif any(level != "full" for level in levels.values()):
        out.status, out.missing = "partial", uncovered
    if max_bytes is None or size_of(out.data) <= max_bytes:
        return out
    if any("days" in b for b in rows):
        rows = [{k: v for k, v in b.items() if k != "days"} for b in rows]
        out.data = {**data, "branches": rows}
        out.notes.append("Daily rows left out (too long): ask for one branch or a shorter range to see them.")
    if size_of(out.data) > max_bytes:
        groups: dict[str, dict[str, Any]] = {}
        for b in rows:
            shared = {k: v for k, v in b.items() if k not in ("branch_id", "city")}
            group = groups.setdefault(json.dumps(shared, sort_keys=True, default=str), {"branch_ids": [], **shared})
            group["branch_ids"].append(b.get("branch_id"))
        out.data = {k: v for k, v in out.data.items() if k != "branches"} | {"groups": list(groups.values())}
        out.notes.append("Branches with the same calendar are listed together (branch_ids).")
    return out


def shape(
    tool: str,
    args: dict[str, Any],
    data: Any,
    user: UserContext,
    now: datetime | None = None,
    stale_after_hours: float = 48.0,
    max_bytes: int | None = None,
    tenant_branches: frozenset[str] | None = None,
) -> Shaped:
    if tool == "get_forecast":
        out = _forecast(args, data, user)
        issued = _issued(out.data.get("issued_at")) if isinstance(out.data, dict) else None
        if now is not None and issued is not None and now - issued > timedelta(hours=stale_after_hours):
            out.stale_since = issued.date().isoformat()
            out.notes.append(f"This forecast was issued on {out.stale_since} and may be out of date.")
        return out
    if tool == "get_calendar_context":
        return _calendar(data, user, max_bytes, tenant_branches)
    if tool == "get_insights":
        out = _insights(args, data, user, tenant_branches)
        ends = [
            str(r["period"]["end"])
            for r in (out.data or {}).get("insights", [])
            if isinstance(r.get("period"), dict) and r["period"].get("end")
        ]
        if now is not None and ends and (now.date() - date.fromisoformat(max(ends)[:10])).days > INSIGHTS_STALE_DAYS:
            out.stale_since = max(ends)[:10]
            out.notes.append(f"The latest insights cover up to {out.stale_since}.")
        return out
    return _generic(data, user, tenant_branches)
