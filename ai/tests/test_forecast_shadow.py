"""Chronos-3 in shadow (engines/forecast_shadow): off by default; it scores every eligible branch without touching the
published incumbent; a timeout, an exhausted budget or a model that cannot load stops only the candidate, with the
reason; the production forecast is published before the shadow starts. The model is a fake loaded in the shadow's
own process (tests/shadow_fakes.py), so no weights are needed."""

from __future__ import annotations

import json

import pandas as pd
import pytest

from engines.base import RunContext
from engines.forecast_shadow.engine import ForecastShadowEngine, enabled, engines_when_enabled

pytest.importorskip("statsmodels")
FAKES = "tests.shadow_fakes"


def _snapshot(short_branch: bool = False):
    from eval.runtime_scale import synthetic_snapshot

    snap = synthetic_snapshot(branches=3, days=120)
    if short_branch:  # br002 sells only in the last 40 days: under the 56 usable days Chronos-3 needs
        lines = snap.tables["sales-lines"]
        keep = (lines["branch_id"] != "br002") | (
            pd.to_datetime(lines["business_date"]) > pd.Timestamp(snap.window[1]) - pd.Timedelta(days=40)
        )
        snap.tables["sales-lines"] = lines[keep].reset_index(drop=True)
    return snap


def _forecast_engine():
    from engines.forecast.engine import ForecastEngine
    from engines.forecast.models import CANDIDATES

    engine = ForecastEngine()
    engine.evaluated_models = tuple(CANDIDATES[n] for n in ("naive", "seasonal_naive", "weekday_mean_4w"))
    return engine


def _shadow(snap, **kw):
    forecast = _forecast_engine().run(RunContext(run_id="r", snapshot=snap, outputs={}))
    before = json.dumps(forecast.result, sort_keys=True, default=str)
    out = ForecastShadowEngine(**kw).run(RunContext(run_id="r", snapshot=snap, outputs={"forecast": forecast}))
    assert json.dumps(forecast.result, sort_keys=True, default=str) == before  # the incumbent is never touched
    return out, out.data["chronos3_shadow"]


def test_the_shadow_is_off_by_default_and_registered_only_when_on():
    from engines.registry import all_engines

    assert not enabled({}) and engines_when_enabled({}) == []
    assert enabled({"BE_FORECAST_CHRONOS3_SHADOW": "1"})
    assert [e.name for e in engines_when_enabled({"BE_FORECAST_CHRONOS3_SHADOW": "1"})] == ["forecast_shadow"]
    assert "forecast_shadow" not in [e.name for e in all_engines()]
    assert ForecastShadowEngine.result_kind is None  # nothing is published until C-021


def test_every_eligible_branch_is_scored_and_a_short_branch_is_not_eligible():
    out, payload = _shadow(_snapshot(short_branch=True), factory=f"{FAKES}:constant")
    by_id = {b["branch_id"]: b for b in payload["branches"]}
    assert out.status == "completed" and payload["runtime"]["outcome"] == "completed"
    assert payload["coverage"] == {"eligible": 2, "scored": 2, "timed_out": 0, "failed": 0, "not_eligible": 1,
                                   "scored_share": 1.0}  # fmt: skip
    assert by_id["br002"]["status"] == "not_eligible" and "56 usable days" in by_id["br002"]["reason"]
    points = by_id["br000"]["points"]
    assert len(points) == 14 and len(points[0]["quantiles"]) == 9
    assert (
        points[0]["date"] == (pd.Timestamp(by_id["br000"]["training_cutoff"]) + pd.Timedelta(days=1)).date().isoformat()
    )
    assert payload["contract_version"] == "forecast_shadow.v1" and payload["candidate"]["model"] == "chronos3"
    assert any("2/2 eligible branches scored (100%)" in w for w in out.warnings)


def test_a_hard_timeout_stops_only_the_candidate_and_keeps_the_reason():
    out, payload = _shadow(_snapshot(), factory=f"{FAKES}:sleepy", budget_s=1, timeout_s=3)
    assert out.status == "completed"  # the engine completes: the timeout is a result, not a failure
    assert payload["runtime"]["outcome"] == "timeout" and payload["runtime"]["wall_s"] < 15
    assert {b["status"] for b in payload["branches"]} == {"timeout"}
    assert all("hard timeout after 3 s" in b["reason"] for b in payload["branches"])
    assert payload["coverage"]["scored_share"] == 0.0


def test_the_budget_stops_new_batches_and_keeps_what_finished():
    out, payload = _shadow(_snapshot(), factory=f"{FAKES}:slow_batches", budget_s=2, timeout_s=60, batch_size=1)
    cov = payload["coverage"]
    assert payload["runtime"]["outcome"] == "budget_exceeded" and "2 s budget" in payload["runtime"]["reason"]
    assert cov["scored"] >= 1 and cov["timed_out"] >= 1 and cov["scored"] + cov["timed_out"] == 3


def test_a_model_that_cannot_load_fails_only_the_candidate():
    out, payload = _shadow(_snapshot(), factory=f"{FAKES}:broken")
    assert out.status == "completed" and payload["runtime"]["outcome"] == "failed"
    assert "weights missing" in payload["runtime"]["reason"]
    assert {b["status"] for b in payload["branches"]} == {"failed"}


def test_the_production_forecast_is_published_before_the_shadow_starts():
    """The orchestrator publishes each engine's result when it completes; the shadow runs after the forecast engine,
    so it can never delay the production publication, and it publishes nothing itself."""
    from connect.orchestrator import Orchestrator
    from engines.metrics.engine import MetricsEngine

    class Publisher:
        def __init__(self) -> None:
            self.calls: list[str] = []

        def post_result(self, kind: str, payload: dict) -> None:
            self.calls.append(kind)

    pub = Publisher()
    seen: list[str] = []

    class Spy(ForecastShadowEngine):
        def run(self, ctx):
            seen.extend(pub.calls)
            return super().run(ctx)

    forecast = _forecast_engine()
    engines = [MetricsEngine(), forecast, Spy(factory=f"{FAKES}:constant")]  # the forecast depends on metrics
    report = Orchestrator(engines, publisher=pub).run(_snapshot(), publish=True)
    assert report.status["forecast"] == "completed" and report.status["forecast_shadow"] == "completed"
    assert forecast.result_kind in seen  # already published when the shadow started
    assert set(pub.calls) <= {
        MetricsEngine.result_kind,
        forecast.result_kind,
        "forecast-accuracy",
    }  # none by the shadow
