"""Alert lifecycle (C-054): new, active, monitoring_unavailable, resolved, reopened.

The AI keeps no state of its own: the last published alerts result is the memory (`ctx.results_reader`, as the forecast
and the anomaly engine read their earlier results). An open alert that this run could not check (a branch with too little
or too old data, a source engine that did not run) is carried forward as `monitoring_unavailable` with no `resolved_at`;
it is resolved only when an evaluated run no longer finds it. Absence is never resolution.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from contracts.results import Alert, AlertTransition

OPEN = ("new", "active", "monitoring_unavailable", "reopened")
KEEP_RESOLVED_DAYS = 30
DATA_REASONS = ("insufficient_data", "stale_data", "cost_unknown")


def latest(results: list[dict[str, Any]], tenant_id: str) -> dict[str, Any] | None:
    """The newest published alerts result of this tenant (by as_of, then creation time), or None."""
    mine = [r for r in results if (r.get("run") or {}).get("tenant_id") == tenant_id and "items" in r]
    return max(mine, key=lambda r: (str(r.get("as_of")), str(r["run"].get("created_at"))), default=None)


def _step(a: Alert, state: str, on: date, run_id: str, reason: str | None = None) -> list[AlertTransition]:
    last = a.state_history[-1].state if a.state_history else None
    return a.state_history if last == state else [*a.state_history, AlertTransition(state=state, on=on, run_id=run_id,
                                                                                    reason=reason)]  # fmt: skip


def apply(
    current: list[Alert],
    previous: dict[str, Any] | None,
    checks: dict[tuple[str, str], str | None],
    run_id: str,
    as_of: date,
    not_applicable: str,
) -> tuple[list[Alert], list[Alert]]:
    """(alerts to publish as current, alerts resolved), with their states and histories."""
    prev_open: dict[str, Alert] = {}
    prev_resolved: dict[str, Alert] = {}
    for raw in (previous or {}).get("items", []):
        a = Alert.model_validate(raw)
        # an older document without a lifecycle is read as open: it was in the list
        prev_open[a.alert_id] = a
    for raw in (previous or {}).get("resolved_items", []):
        a = Alert.model_validate(raw)
        if a.resolved_at is not None and a.resolved_at >= as_of - timedelta(days=KEEP_RESOLVED_DAYS):
            prev_resolved[a.alert_id] = a

    items: list[Alert] = []
    for a in current:
        before = prev_open.get(a.alert_id)
        if before is not None:
            restored = before.state == "monitoring_unavailable"
            state = "active"
            hist = _step(before, state, as_of, run_id, "monitoring_restored" if restored else None)
            first = before.first_seen or as_of
        elif a.alert_id in prev_resolved:
            before = prev_resolved[a.alert_id]
            state, first = "reopened", before.first_seen or as_of
            hist = [*before.state_history, AlertTransition(state="reopened", on=as_of, run_id=run_id)]
        else:
            state, first, hist = "new", as_of, [AlertTransition(state="new", on=as_of, run_id=run_id)]
        items.append(a.model_copy(update={"state": state, "monitoring_status": "ok", "monitoring_reason": None,
                                          "first_seen": first, "last_seen": as_of, "resolved_at": None,
                                          "state_history": hist}))  # fmt: skip

    seen = {a.alert_id for a in current}
    resolved = [r for i, r in prev_resolved.items() if i not in seen]
    for alert_id, old in prev_open.items():
        if alert_id in seen:
            continue
        # not found this run: resolved ONLY where its type was evaluated for its branch; an unknown branch or type
        # (not in the checks) is not evaluated: unknown is never resolution
        verdict = checks.get((old.branch_id, old.type), "insufficient_data")
        if verdict is None or verdict == not_applicable:
            reason = "no_longer_found" if verdict is None else "no_longer_applicable"
            hist = [*old.state_history, AlertTransition(state="resolved", on=as_of, run_id=run_id, reason=reason)]
            resolved.append(old.model_copy(update={"state": "resolved", "monitoring_status": "ok",
                                                   "monitoring_reason": None, "resolved_at": as_of,
                                                   "state_history": hist}))  # fmt: skip
        else:
            status = "insufficient_data" if verdict in DATA_REASONS else "monitoring_unavailable"
            hist = _step(old, "monitoring_unavailable", as_of, run_id, verdict)
            items.append(old.model_copy(update={"state": "monitoring_unavailable", "monitoring_status": status,
                                                "monitoring_reason": verdict, "resolved_at": None,
                                                "first_seen": old.first_seen or as_of,
                                                "state_history": hist}))  # fmt: skip
    return items, resolved
