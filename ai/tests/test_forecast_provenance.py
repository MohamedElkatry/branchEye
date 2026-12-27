"""Task 9 (pre-launch hardening): every forecast result carries complete, internally consistent provenance, and live
accuracy scores the forecast ORIGINALLY issued, never a replacement. Where each provenance item lives:
docs/handoff/FORECAST_PERSISTENCE.md §3. SYNTHETIC data (eval/runtime_scale.py, seeded)."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import pandas as pd
import pytest

from contracts.results import DAY_STATUSES, ForecastResult

pytest.importorskip("statsmodels")
MODELS = ("naive", "seasonal_naive", "weekday_mean_4w")


@pytest.fixture(scope="module")
def run():
    from engines.base import RunContext
    from engines.forecast.engine import ForecastEngine
    from engines.forecast.models import CANDIDATES
    from eval.runtime_scale import synthetic_snapshot

    snap = synthetic_snapshot(branches=3, days=120)
    engine = ForecastEngine()
    engine.evaluated_models = tuple(CANDIDATES[n] for n in MODELS)
    return snap, engine, engine.run(RunContext(run_id="run-prov-1", snapshot=snap, outputs={}))


def test_every_result_carries_complete_consistent_provenance(run):
    from data import calendar as cal
    from engines.forecast import versioning

    snap, engine, out = run
    res = out.result
    ForecastResult.model_validate(res)  # the contract itself
    assert res["contract_version"] == "forecast.v1"
    r, prov = res["run"], res["provenance"]
    assert r["run_id"] == "run-prov-1" and r["engine_name"] == engine.name and r["engine_version"] == engine.version
    assert r["tenant_id"] == prov["tenant_id"] == snap.tenant_id
    assert r["input_snapshot_id"] == prov["input_snapshot_id"] == snap.snapshot_id
    issued = datetime.fromisoformat(r["created_at"])
    assert issued.tzinfo is not None and issued.utcoffset() == timedelta(0)  # issue time: UTC with its offset
    assert prov["config_hash"] == versioning.config_hash()
    assert prov["calendar_version"] == cal.calendar_version()  # C-020
    assert {"numpy", "pandas", "statsmodels", "scikit-learn", "lightgbm"} <= set(prov["libraries"])
    assert res["output_hash"] == versioning.output_hash(res)
    assert pd.Timestamp(prov["data_window"]["end"]).date() == snap.window[1]

    served = {b["branch_id"]: b for b in res["branches"] if b["status"] != "excluded"}
    assert served
    for b in served.values():
        assert b["model_version"] == f"{b['model']}@{engine.version}"
        assert b["selection"]["reason"] and b["checks"]["quality_status"] in ("ok", "warning", "stale")
        assert b["training_data_hash"]
    by_branch: dict[str, list[dict]] = {}
    for p in res["points"]:
        assert p["branch_id"] in served  # an excluded branch publishes no number
        assert p["day_status"] in DAY_STATUSES
        by_branch.setdefault(p["branch_id"], []).append(p)
    for branch_id, pts in by_branch.items():
        cutoff = date.fromisoformat(served[branch_id]["training_cutoff"])
        assert [p["horizon_days"] for p in pts] == list(range(1, res["horizon_days"] + 1))
        assert [date.fromisoformat(p["date"]) for p in pts] == [cutoff + timedelta(days=h) for h in range(1, 15)]


def test_foundation_library_versions_are_recorded_when_the_foundation_models_are_on(monkeypatch):
    """F13: the versions the foundation models ran on are part of what reproduces a forecast."""
    from engines.forecast import foundation, versioning

    monkeypatch.setattr(foundation, "ENABLED", False)
    off = versioning.library_versions()
    assert "torch" not in off and "chronos-forecasting" not in off
    monkeypatch.setattr(foundation, "ENABLED", True)
    on = versioning.library_versions()
    assert {"torch", "chronos-forecasting", "tirex-2"} <= set(on)  # "not installed" where absent (CI)


# ---------------------------------------------------------------- accuracy: the original issue, never a replacement
def _frame(end: date, days: int = 120) -> pd.DataFrame:
    idx = pd.date_range(end=pd.Timestamp(end), periods=days)
    f = pd.DataFrame({"value": 1000.0 + 50.0 * idx.day_of_week, "first_hour": 8.0, "last_hour": 20.0}, index=idx)
    f["lines"] = 10.0
    f["positive_amount"], f["negative_amount"] = f["value"], 0.0
    return f


def _published(run_id: str, issued: datetime, cutoff: date, point: float) -> dict:
    return {
        "run": {"run_id": run_id, "created_at": issued.isoformat()},
        "branches": [{"branch_id": "b1", "training_cutoff": cutoff.isoformat(), "model": "m"}],
        "points": [
            {"branch_id": "b1", "date": (cutoff + timedelta(days=h)).isoformat(), "horizon_days": h, "point": point}
            for h in range(1, 15)
        ],
    }


def test_live_accuracy_scores_the_originally_issued_forecast_whatever_the_store_order():
    from engines.forecast import accuracy as acc

    cutoff, as_of = date(2024, 3, 31), date(2024, 4, 14)
    frames = {"b1": _frame(as_of)}
    original = _published("run-A", datetime(2024, 3, 31, 22, 0, tzinfo=timezone.utc), cutoff, 900.0)
    replacement = _published("run-B", datetime(2024, 4, 2, 9, 0, tzinfo=timezone.utc), cutoff, 1100.0)
    for order in ([original, replacement], [replacement, original]):
        rows = acc.score_published(order, frames, {}, as_of)
        assert len(rows) == 14 and set(rows["run_id"]) == {"run-A"}  # the forecast issued first, once
        assert set(rows["point"]) == {900.0}
