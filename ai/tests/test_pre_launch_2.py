"""fix/pre-launch-2 (24 Dec 2026): the remaining launch fix-list items, one section per commit. Each test failed
before its fix. SYNTHETIC inputs only: mechanics, never accuracy."""

from __future__ import annotations

from datetime import date
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from connect.insight_builder import InsightBuilder
from contracts.common import Period, Scope
from contracts.results import EngineRun
from contracts.signals import Insight, InsightsResult, Signal


# ---------------------------------------------------------------- 1. insight ids per tenant, InsightsResult (C-023)
def _unusual_day(tenant: str) -> Signal:
    return Signal(
        type="unusual_day",
        engine="anomaly",
        engine_version="0.1.0",
        tenant_id=tenant,
        scope=Scope(branch_id="br1"),  # branch ids are per tenant: two tenants can both have a "br1"
        period=Period(start=date(2026, 3, 2), end=date(2026, 3, 2)),
        observed=500.0,
        expected=1000.0,
        details={"direction": "drop", "days": 1, "pct_vs_expected": -50.0, "basis": "forecast"},
        input_snapshot_id="snap",
    )


class _Store:
    def __init__(self, signals: list[Signal]) -> None:
        self.signals = signals

    def query(self, tenant_id: str, overlaps: object = None) -> list[Signal]:
        return [s for s in self.signals if s.tenant_id == tenant_id]


def _builder_result(tenant: str, signals: list[Signal]) -> dict:
    snapshot = SimpleNamespace(
        tenant_id=tenant, snapshot_id=f"snap-{tenant}", window=(date(2026, 3, 1), date(2026, 3, 31)), tables={}
    )
    ctx = SimpleNamespace(run_id=f"run-{tenant}", snapshot=snapshot, signal_store=_Store(signals))
    out = InsightBuilder().run(ctx)  # type: ignore[arg-type]
    assert out.result is not None
    return out.result


def test_the_same_finding_in_two_tenants_gets_two_insight_ids():
    """The id hashed kind, title, scope and period only: tenant A's and tenant B's "br1 dropped on 2 March" shared
    one id, so .NET's upsert by id could overwrite one tenant's insight with another's."""
    a = _builder_result("tenant-a", [_unusual_day("tenant-a")])["items"]
    b = _builder_result("tenant-b", [_unusual_day("tenant-b")])["items"]
    assert len(a) == len(b) == 1
    assert a[0]["insight_id"] != b[0]["insight_id"]
    assert (a[0]["tenant_id"], b[0]["tenant_id"]) == ("tenant-a", "tenant-b")
    again = _builder_result("tenant-a", [_unusual_day("tenant-a")])["items"]
    assert again[0]["insight_id"] == a[0]["insight_id"]  # still deterministic within a tenant (upsert by id)


def test_the_insights_result_carries_the_run_envelope():
    """It was {"run_id", "items"}: no tenant, engine, version or snapshot, unlike every other result."""
    result = _builder_result("tenant-a", [_unusual_day("tenant-a")])
    parsed = InsightsResult.model_validate(result)
    assert parsed.run.tenant_id == "tenant-a"
    assert (parsed.run.run_id, parsed.run.input_snapshot_id) == ("run-tenant-a", "snap-tenant-a")
    assert (parsed.run.engine_name, parsed.run.engine_version) == ("insight_builder", InsightBuilder.version)
    assert parsed.run.period == Period(start=date(2026, 3, 1), end=date(2026, 3, 31))


def test_an_insight_of_another_tenant_is_refused_in_a_result():
    run = EngineRun(
        run_id="r", tenant_id="tenant-a", engine_name="insight_builder", engine_version="0", input_snapshot_id="s"
    )
    foreign = Insight(
        tenant_id="tenant-b",
        kind="risk",
        title_key="insight.unusual_day.drop",
        scope=Scope(branch_id="br1"),
        period=Period(start=date(2026, 3, 2), end=date(2026, 3, 2)),
        signal_ids=[],
    )
    with pytest.raises(ValidationError, match="another tenant"):
        InsightsResult(run=run, items=[foreign])
    with pytest.raises(ValidationError):  # and an insight without its tenant is not a valid insight any more
        Insight(kind="risk", title_key="k", scope=Scope(), period=foreign.period, signal_ids=[])  # type: ignore[call-arg]
