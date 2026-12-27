"""The signal contract: the one shape every engine writes to the Signal Store.

Because every engine speaks this shape, the Insight Builder can join any two signals (e.g. a waste spike
and an over-ordering signal for the same branch and month) without knowing which engine made them.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import Field, model_validator

from contracts.common import Contract, Period, Scope
from contracts.results import EngineRun

Severity = Literal["info", "low", "medium", "high", "critical"]


class Signal(Contract):
    signal_id: str = ""  # derived from the natural key when empty (see natural_key)
    type: str  # e.g. "waste_spike", "item_price_change", "forecast"
    engine: str
    engine_version: str
    tenant_id: str
    scope: Scope
    period: Period
    metric: str | None = None
    observed: float | None = None
    expected: float | None = None
    severity: Severity = "info"
    confidence: float = Field(default=1.0, ge=0, le=1)
    evidence_refs: list[str] = []
    details: dict[str, Any] = {}
    input_snapshot_id: str
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    def natural_key(self) -> dict[str, Any]:
        """What the signal is about. Re-running an engine on new data REPLACES the signal with the same key,
        so the Signal Store never fills up with duplicates. Snapshot and engine version are deliberately
        not part of the key: the newest run wins, and input_snapshot_id says which data it used."""
        return {
            "tenant": self.tenant_id,
            "engine": self.engine,
            "type": self.type,
            "metric": self.metric,
            "scope": self.scope.model_dump(),
            "period": [self.period.start.isoformat(), self.period.end.isoformat()],
        }

    def model_post_init(self, context: Any, /) -> None:
        if not self.signal_id:
            self.signal_id = "sig_" + _digest(self.natural_key())


def _digest(key: dict[str, Any]) -> str:
    # An id, not a security control; SHA-1 kept so stored ids never change (tests/test_signals.py).
    return hashlib.sha1(json.dumps(key, sort_keys=True, default=str).encode(), usedforsecurity=False).hexdigest()[:16]


class Insight(Contract):
    """What the Insight Builder produces from several related signals. Shown on the Insights screen."""

    insight_id: str = ""  # derived from tenant + kind + title + scope + period when empty
    tenant_id: str  # in the id too: two tenants' identical findings never share an id (C-023)
    kind: Literal["opportunity", "risk", "observation"]
    title_key: str  # i18n key; the frontend/agent renders the text (ar / en)
    params: dict[str, Any] = {}  # numbers for the text, all computed by engines
    scope: Scope
    period: Period
    expected_impact: float | None = None
    signal_ids: list[str]
    confidence: float = Field(default=1.0, ge=0, le=1)

    def model_post_init(self, context: Any, /) -> None:
        if not self.insight_id:
            self.insight_id = "ins_" + _digest(
                {
                    "tenant": self.tenant_id,
                    "kind": self.kind,
                    "title": self.title_key,
                    "scope": self.scope.model_dump(),
                    "period": [self.period.start.isoformat(), self.period.end.isoformat()],
                }
            )


class InsightsResult(Contract):
    """POST /ai/results/insights (C-023): the run envelope, like every result, and the run's insights. Every insight
    belongs to the run's tenant: a mixed document is refused before it is sent."""

    run: EngineRun
    items: list[Insight] = []

    @model_validator(mode="after")
    def _one_tenant(self) -> InsightsResult:
        if other := sorted({i.tenant_id for i in self.items} - {self.run.tenant_id}):
            raise ValueError(f"insights of another tenant in tenant {self.run.tenant_id}'s result ({len(other)})")
        return self
