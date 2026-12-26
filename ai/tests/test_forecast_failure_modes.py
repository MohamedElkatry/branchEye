"""Production readiness (step 3): failure modes and the day-one ladder, with the 0.14.0 defaults.

SYNTHETIC data. Each failure mode must end in a safe, labelled outcome: a forecast from another model with the reason
written down, or no forecast with the reason, never a crash and never an unlabelled number."""

from __future__ import annotations

from datetime import date
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest
from pydantic import ValidationError

from contracts.data import SalesLine
from engines.forecast import foundation
from engines.forecast.closures import BranchMeta
from engines.forecast.data_checks import MIN_DAYS_FOR_MODELS, MIN_OBSERVED_DAYS, branch_frame
from engines.forecast.foundation import FoundationForecasts

pytest.importorskip("statsmodels")

END = pd.Timestamp("2024-06-30")


def _daily(n: int, value=lambda i: 100.0 + 10 * (i % 7) + (i % 5)) -> pd.DataFrame:
    days = pd.date_range(end=END, periods=n)
    return pd.DataFrame({"business_date": days, "branch_id": "b", "net_sales": [float(value(i)) for i in range(n)]})


def _branch(daily: pd.DataFrame, pools=()):
    from engines.forecast.engine import ForecastEngine

    start = daily["business_date"].min().date() if len(daily) else END.date()
    ctx = SimpleNamespace(
        marts=SimpleNamespace(branch_daily=daily, sales=None), snapshot=SimpleNamespace(window=(start, END.date()))
    )
    return ForecastEngine().forecast_branch(ctx, "b", BranchMeta(), pools=pools)  # type: ignore[arg-type]


def _failing_member(daily: pd.DataFrame, monkeypatch: pytest.MonkeyPatch, where: str) -> FoundationForecasts:
    def broken_loader():
        raise OSError("model.safetensors not found in the offline cache")

    def broken_predict(contexts, horizon):
        raise RuntimeError("out of memory")

    if where == "load":
        monkeypatch.setitem(foundation.LOADERS, "chronos3", broken_loader)
        predictor = None
    else:
        predictor = broken_predict
    frames = {"b": branch_frame(daily, None, "b", "net_sales", BranchMeta())}
    return FoundationForecasts("chronos3", frames, {"b": BranchMeta()}, predictor=predictor)


@pytest.mark.parametrize("where", ["load", "predict"])
def test_foundation_weights_missing_or_failing_fall_back_cleanly(monkeypatch: pytest.MonkeyPatch, where: str) -> None:
    daily = _daily(200)
    member = _failing_member(daily, monkeypatch, where)
    branch, points, _ = _branch(daily, pools=[member])
    assert branch.status == "forecast" and branch.model != "chronos3" and len(points) == 14
    eligible = {c.method for c in branch.selection.candidates if c.eligible}
    assert "chronos3" not in eligible  # a model failing at every origin never reaches selection; the run warns
    assert member.error is not None and "chronos3" in member.error
    calls = []
    member._predictor = lambda c, h: calls.append(1) or [np.ones(h)] * len(c)  # a later origin never retries
    with pytest.raises(foundation.ModelError):
        member.points("b", END)
    assert not calls


def test_the_engine_warns_when_a_foundation_model_cannot_load(
    snapshot, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    from engines.base import RunContext
    from engines.forecast.engine import ForecastEngine

    def broken_loader():
        raise OSError("weights missing")

    monkeypatch.setattr(ForecastEngine, "use_foundation", True)
    monkeypatch.setattr(foundation, "available", lambda: True)
    monkeypatch.setitem(foundation.LOADERS, "chronos3", broken_loader)
    monkeypatch.setitem(foundation.LOADERS, "tirex2", broken_loader)
    out = ForecastEngine().run(RunContext(run_id="run_x", snapshot=snapshot, outputs={}))
    assert out.result is not None and out.result["points"]
    assert {b["model"] for b in out.result["branches"]}.isdisjoint({"chronos3", "tirex2"})
    # pre-launch 3 (A): the warning carries the code and type; the message goes to the internal log only
    assert any("chronos3 not used" in w and "FOUNDATION_FAILED: OSError" in w for w in out.warnings)
    assert not any("weights missing" in w for w in out.warnings)
    assert any("weights missing" in r.getMessage() for r in caplog.records if r.name == "brancheye.failures")


@pytest.mark.parametrize("days", [1, 7, MIN_OBSERVED_DAYS - 1])
def test_day_one_ladder_too_young_is_excluded_with_the_reason(days: int) -> None:
    branch, points, warnings = _branch(_daily(days))
    assert branch.status == "excluded" and not points
    assert any(f"only {days} usable days" in r for r in branch.reasons)
    assert any("not forecast" in w for w in warnings)


@pytest.mark.parametrize("days", [MIN_OBSERVED_DAYS, 30, MIN_DAYS_FOR_MODELS - 1, MIN_DAYS_FOR_MODELS, 120])
def test_day_one_ladder_young_branches_get_a_safe_labelled_forecast(days: int) -> None:
    branch, points, _ = _branch(_daily(days))
    assert branch.status == ("short_history" if days < MIN_DAYS_FOR_MODELS else "forecast")
    assert len(points) == 14 and all(np.isfinite(p.point) and p.point >= 0 for p in points)
    assert branch.model and branch.selection is not None and branch.selection.reason
    assert branch.intervals is not None and branch.intervals.reason  # published or not, the reason is written
    for p in points:
        assert (p.lower is None) == (p.upper is None)
        if p.lower is not None:
            assert 0 <= p.lower <= p.point <= p.upper


def test_a_branch_with_only_unconfirmed_zeros_is_excluded_not_forecast_as_zero() -> None:
    branch, points, _ = _branch(_daily(120, value=lambda i: 0.0))
    assert branch.status == "excluded" and not points
    assert any("usable days" in r for r in branch.reasons)


def test_duplicate_dates_never_crash_and_give_finite_points() -> None:
    d = _daily(120)
    branch, points, _ = _branch(pd.concat([d, d.tail(5)], ignore_index=True))
    assert branch.status == "forecast" and len(points) == 14
    assert all(np.isfinite(p.point) for p in points)


def test_gaps_and_a_closed_weekday_stay_safe() -> None:
    d = _daily(150)
    d = d[d["business_date"].dt.day_of_week != 4]  # never trades on Fridays
    d = d.drop(d.index[40:52])  # a 12-day gap
    branch, points, _ = _branch(d)
    assert branch.status == "forecast" and len(points) == 14
    assert all(np.isfinite(p.point) and p.point >= 0 for p in points)


@pytest.mark.parametrize("value", ["2024-06-30T23:30:00+03:00", "2024-06-30T00:30:00Z", "2024-06-30T12:00:00"])
def test_a_business_date_with_a_time_or_offset_is_rejected_at_the_contract(value: str) -> None:
    """Timezone edges: business_date is the local business day (the tenant's `timezone`), never an instant, so a
    timestamp cannot reach the engine and shift a sale to another day."""
    row = dict(line_id="l", order_id="o", branch_id="b", time="23:30:00", product_id="p", qty=1, unit_price=5,
               net_amount=5)  # fmt: skip
    assert SalesLine(**row, business_date="2024-06-30").business_date == date(2024, 6, 30)
    with pytest.raises(ValidationError):
        SalesLine(**row, business_date=value)
