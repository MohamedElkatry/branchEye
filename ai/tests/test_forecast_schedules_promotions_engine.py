"""Tasks 10 and 11 through the engine: with the switches OFF the output is numerically identical even when the snapshot
carries the proposed tables; ON, a declared weekly closing day is forecast as 0 (`declared_closed`) instead of a normal
day, and promotions are inputs only (no forecast number moves). SYNTHETIC data (eval/runtime_scale.py: br000 has no
sales on Fridays, undeclared); baselines only. The weekly inflation measured here reproduces the review's mechanism
(an undeclared closing day gets a normal day's forecast), not its 17% figure on public data."""

from __future__ import annotations

import pandas as pd
import pytest

from engines.forecast import promotions as pr
from engines.forecast import schedules as sc

pytest.importorskip("statsmodels")
MODELS = ("naive", "seasonal_naive", "weekday_mean_4w")
FRIDAY = 4


@pytest.fixture(scope="module")
def base():
    from eval.runtime_scale import synthetic_snapshot

    return synthetic_snapshot(branches=1, days=140)


def _with(snap, **tables):
    from data.snapshot import Snapshot

    return Snapshot(snap.snapshot_id, snap.capabilities, {**snap.tables, **tables}, snap.quality)


def _run(snap):
    from engines.base import RunContext
    from engines.forecast.engine import ForecastEngine
    from engines.forecast.models import CANDIDATES

    engine = ForecastEngine()
    engine.evaluated_models = tuple(CANDIDATES[n] for n in MODELS)
    return engine.run(RunContext(run_id="r", snapshot=snap, outputs={}))


def _schedule(first: str) -> pd.DataFrame:
    return pd.DataFrame([dict(branch_id="br000", schedule_version="v1", effective_from=first, effective_to=None,
                              published_at="2026-01-01T00:00:00+03:00", weekday=w, open=w != FRIDAY)
                         for w in range(7)])  # fmt: skip


def _promotion(start: str, end: str) -> pd.DataFrame:
    return pd.DataFrame([dict(promotion_id="p1", version=1, branch_ids=None, business_date_from=start,
                              business_date_to=end, status="planned", published_at="2026-11-01T09:00:00+03:00",
                              discount_value=15.0, discount_unit="percent")])  # fmt: skip


def test_with_the_switches_off_the_tables_change_nothing(base):
    first = str(base.tables["sales-lines"]["business_date"].min())[:10]
    plain = _run(base)
    loaded = _run(_with(base, schedules=_schedule(first), promotions=_promotion("2026-12-02", "2026-12-04")))
    assert loaded.result["output_hash"] == plain.result["output_hash"]
    assert loaded.result["provenance"]["config_hash"] == plain.result["provenance"]["config_hash"]
    assert "promotions" not in loaded.data


def test_a_declared_closing_day_is_forecast_as_closed_and_stops_inflating_the_week(base, monkeypatch):
    first = str(base.tables["sales-lines"]["business_date"].min())[:10]
    off = _run(base)
    monkeypatch.setattr(sc, "ENABLED", True)
    on = _run(_with(base, schedules=_schedule(first)))
    fridays_off = [p for p in off.result["points"] if pd.Timestamp(p["date"]).weekday() == FRIDAY]
    fridays_on = [p for p in on.result["points"] if pd.Timestamp(p["date"]).weekday() == FRIDAY]
    assert fridays_off and all(p["day_status"] == "suspected_closure" and p["point"] > 0 for p in fridays_off)
    assert all(p["day_status"] == "declared_closed" and p["point"] == 0 for p in fridays_on)
    week_off = sum(p["point"] for p in off.result["points"])
    week_on = sum(p["point"] for p in on.result["points"])
    inflation = week_off / week_on - 1
    assert 0.05 < inflation < 0.35  # one undeclared closed day in seven, forecast as a normal day
    assert any("declared closure days read" in w for w in on.warnings)
    assert on.result["provenance"]["config_hash"] != off.result["provenance"]["config_hash"]  # on: in the hash


def test_promotions_on_are_inputs_only(base, monkeypatch):
    plain = _run(base)
    monkeypatch.setattr(pr, "ENABLED", True)
    out = _run(_with(base, promotions=_promotion("2026-12-02", "2026-12-04")))
    assert [p["point"] for p in out.result["points"]] == [p["point"] for p in plain.result["points"]]
    promo = out.data["promotions"]
    on_days = set(promo.loc[promo["promotion"] == 1, "date"].dt.strftime("%Y-%m-%d"))
    assert on_days == {"2026-12-02", "2026-12-03", "2026-12-04"}
    assert any("inputs only, no model uses them yet" in w for w in out.warnings)
    missing = _run(base)  # switched on, no table: unknown, said so
    assert "promotions" not in missing.data
