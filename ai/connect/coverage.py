"""What a result was built from, and what it could not be built from (C-052).

Composite results (weekly summary, strategic assessment) read other engines' documents. Absence of a document, or of an
alert, is never evidence that nothing is wrong: these helpers say what is missing so the composite can say "partial".
"""

from __future__ import annotations

from typing import Any

from contracts.results import SourceMissing, SummarySource
from engines.base import RunContext

FULL = ("no_alerts", "alerts_found")  # every applicable alert type was evaluated for the branch


def missing_sources(ctx: RunContext, sources: dict[str, str]) -> list[SourceMissing]:
    """The engines in `sources` (engine -> result kind) whose document is not among the inputs, and why."""
    out: list[SourceMissing] = []
    for engine, kind in sources.items():
        got = ctx.outputs.get(engine)
        if engine in ctx.unpublished:
            reason = "not_delivered"
        elif engine in ctx.rejected:  # built from another snapshot or period: never combined (C-055)
            reason = ctx.rejected[engine]
        elif got is None:
            reason = "not_run"
        elif got.status != "completed" or got.result is None:
            reason = got.status if got.status in ("skipped", "failed") else "skipped"
        else:
            continue
        out.append(SourceMissing(kind=kind, reason=reason))
    return out


def branch_alert_status(alerts_doc: dict[str, Any], branch: str) -> str:
    """The alerts document's coverage of one branch; `not_evaluated` when the document says nothing about it (an older
    document without coverage): unknown is never "no alerts"."""
    for c in alerts_doc.get("branch_coverage") or []:
        if str(c.get("branch_id")) == branch:
            return str(c["status"])
    return "not_evaluated"


def tenant_alert_status(alerts_doc: dict[str, Any], branches: list[str]) -> str:
    """Across branches: `alerts_found` / `no_alerts` only when every branch was fully evaluated; `partial` when some
    were; `not_evaluated` when none was or there is no coverage at all."""
    statuses = [branch_alert_status(alerts_doc, b) for b in branches]
    if not statuses:
        return "not_evaluated"
    if all(s in FULL for s in statuses):
        return "alerts_found" if any(s == "alerts_found" for s in statuses) or alerts_doc.get("items") else "no_alerts"
    return "partial" if any(s in (*FULL, "partial") for s in statuses) else "not_evaluated"


def not_checked_count(alerts_doc: dict[str, Any], branch: str | None) -> int:
    """How many alert types were not evaluated for the branch (tenant-wide when branch is None)."""
    if branch is None:
        return len(alerts_doc.get("types_not_evaluated") or []) or sum(
            len(c.get("types_not_evaluated") or []) for c in alerts_doc.get("branch_coverage") or []
        )
    for c in alerts_doc.get("branch_coverage") or []:
        if str(c.get("branch_id")) == branch:
            return len(c.get("types_not_evaluated") or [])
    return 0


def source_ref(kind: str, doc: dict[str, Any]) -> SummarySource:
    """The input a composite result was built from, with its own date and versions (best-available mode shows them)."""
    run = doc.get("run") or {}
    return SummarySource(
        kind=kind, run_id=str(run.get("run_id")), input_snapshot_id=run.get("input_snapshot_id"),
        data_as_of=run.get("data_as_of"), engine_version=run.get("engine_version"),
        contract_version=run.get("contract_version") or doc.get("contract_version"),
    )  # fmt: skip
