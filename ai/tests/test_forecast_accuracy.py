"""Step 10: live accuracy of published forecasts (engines/forecast/accuracy.py, BE_FORECAST_ACCURACY=1, off).

SYNTHETIC published forecasts and actuals: these check the scoring rules, an independent recomputation and the
drift alert, not accuracy."""

from __future__ import annotations

from datetime import date

import numpy as np
import pandas as pd
import pytest

from engines.forecast import accuracy as acc
from engines.forecast.closures import BranchMeta, Closure

WEEKLY = np.array([1.0, 0.95, 1.0, 1.1, 1.4, 1.3, 0.9])


def _frame(start: str = "2024-01-01", end: str = "2024-04-30", level: float = 100.0) -> pd.DataFrame:
    days = pd.date_range(start, end)
    y = level * WEEKLY[days.day_of_week]
    return pd.DataFrame(
        {"value": y, "lines": 10.0, "positive_amount": y, "negative_amount": 0.0, "first_hour": 8.0, "last_hour": 20.0},
        index=days,
    )


def _published(cutoff: str, factor: float = 1.1, branch: str = "b1", width: float = 0.2) -> dict:
    c = pd.Timestamp(cutoff)
    pts = []
    for h in range(1, 15):
        d = c + pd.Timedelta(days=h)
        p = 100.0 * WEEKLY[d.day_of_week] * factor
        pts.append({"branch_id": branch, "date": str(d.date()), "horizon_days": h, "point": p,
                    "lower": p * (1 - width), "upper": p * (1 + width)})  # fmt: skip
    return {
        "run": {"run_id": f"run-{cutoff}"},
        "branches": [{"branch_id": branch, "status": "forecast", "model": "auto_ets", "training_cutoff": cutoff}],
        "points": pts,
    }


def test_off_by_default() -> None:
    assert acc.enabled({}) is False and acc.enabled({"BE_FORECAST_ACCURACY": "1"}) is True


def test_rows_score_only_usable_days_up_to_as_of() -> None:
    frames = {"b1": _frame()}
    rows = acc.score_published([_published("2024-03-31")], frames, {}, as_of=date(2024, 4, 7))
    assert rows["date"].max() == pd.Timestamp("2024-04-07") and len(rows) == 7
    assert set(rows["horizon_bucket"]) == {"1-7"}


def test_missing_and_closed_days_are_never_scored() -> None:
    f = _frame()
    f = f.drop(pd.Timestamp("2024-04-02"))  # no data: missing
    meta = BranchMeta(closures=(Closure(date(2024, 4, 3), declared_on=date(2024, 3, 1)),))
    f.loc[pd.Timestamp("2024-04-03"), ["value", "lines", "positive_amount"]] = 0.0
    rows = acc.score_published([_published("2024-03-31")], {"b1": f}, {"b1": meta}, as_of=date(2024, 4, 14))
    assert pd.Timestamp("2024-04-02") not in set(rows["date"])
    assert pd.Timestamp("2024-04-03") not in set(rows["date"])


def test_numbers_equal_an_independent_recomputation() -> None:
    frames = {"b1": _frame()}
    pubs = [_published("2024-03-24", 1.1), _published("2024-03-31", 0.95)]
    rows = acc.score_published(pubs, frames, {}, as_of=date(2024, 4, 14))
    s = acc.summarize(rows).set_index(["branch_id", "horizon_bucket", "segment"])
    actual, point = rows["actual"], rows["point"]
    assert s.loc[("all", "all", "all"), "wape"] == pytest.approx((point - actual).abs().sum() / actual.sum() * 100)
    assert s.loc[("all", "all", "all"), "bias_pct"] == pytest.approx((point - actual).sum() / actual.sum() * 100)
    # perfect weekly shape: seasonal naive (from the history before each issue) is exact, so the scale is the
    # same-weekday change, here 0, which leaves MASE undefined: the rows say so instead of dividing by zero
    assert rows["scale"].isna().all() and np.isnan(s.loc[("all", "all", "all"), "mase"])
    assert s.loc[("all", "all", "all"), "coverage"] == pytest.approx(1.0)


def test_scale_and_reference_come_from_history_before_the_issue() -> None:
    f = _frame()
    rng = np.random.default_rng(1)
    f["value"] = f["value"] * rng.normal(1, 0.05, len(f))
    f.loc[f.index > "2024-03-31", "value"] *= 3  # a jump after the issue cannot change scale or reference
    rows = acc.score_published([_published("2024-03-31")], {"b1": f}, {}, as_of=date(2024, 4, 14))
    g = _frame()
    g["value"] = _frame()["value"] * np.random.default_rng(1).normal(1, 0.05, len(g))
    rows2 = acc.score_published([_published("2024-03-31")], {"b1": g}, {}, as_of=date(2024, 4, 14))
    np.testing.assert_allclose(rows["scale"], rows2["scale"])
    np.testing.assert_allclose(rows["seasonal_naive"], rows2["seasonal_naive"])


def test_drift_fires_after_two_weeks_worse_than_seasonal_naive() -> None:
    frames = {"b1": _frame(end="2024-06-30")}
    f = frames["b1"]
    f["value"] = f["value"] * np.random.default_rng(2).normal(1, 0.03, len(f))
    pubs = [_published(str(c.date()), 1.4) for c in pd.date_range("2024-03-03", "2024-06-16", freq="7D")]
    rows = acc.score_published(pubs, frames, {}, as_of=date(2024, 6, 30))
    alerts = acc.drift(rows, as_of=date(2024, 6, 30))
    rel = [a for a in alerts if a["metric"] == "relative_mase"]  # (its +-20% intervals miss too: coverage alert)
    assert len(rel) == 1 and rel[0]["i18n_key"] == "forecast.drift.relative_mase" and rel[0]["branch_id"] == "b1"
    good = [_published(str(c.date()), 1.0) for c in pd.date_range("2024-03-03", "2024-06-16", freq="7D")]
    calm = acc.drift(acc.score_published(good, frames, {}, as_of=date(2024, 6, 30)), as_of=date(2024, 6, 30))
    assert "relative_mase" not in [a["metric"] for a in calm]


def test_drift_on_coverage_outside_the_band() -> None:
    frames = {"b1": _frame(end="2024-06-30")}
    frames["b1"]["value"] = frames["b1"]["value"] * np.random.default_rng(3).normal(1, 0.03, len(frames["b1"]))
    pubs = [_published(str(c.date()), 1.0, width=0.001) for c in pd.date_range("2024-03-03", "2024-06-16", freq="7D")]
    alerts = acc.drift(acc.score_published(pubs, frames, {}, as_of=date(2024, 6, 30)), as_of=date(2024, 6, 30))
    assert "interval_coverage" in [a["metric"] for a in alerts]


def test_engine_scores_forecasts_published_to_the_mock(mock_http, monkeypatch) -> None:
    """Mock .NET (proves the code, not accuracy): a forecast published earlier is read back through the client
    (C-006), scored against the snapshot's actuals, kept in the engine's data and published as its own result
    (C-005, a valid ForecastAccuracyResult)."""
    pytest.importorskip("statsmodels")
    from clients.dotnet_client import DotNetClient
    from connect.orchestrator import Orchestrator
    from data.snapshot import build_snapshot
    from engines.forecast.engine import ForecastEngine
    from engines.registry import all_engines

    client = DotNetClient("http://mock", "multi-pos-token", page_size=20000, http=mock_http, tenant_id="demo-multi-pos")
    snap = build_snapshot(client)
    first = Orchestrator(all_engines(), publisher=client).run(snap, only=["forecast"], publish=False)
    old = first.outputs["forecast"].result
    assert old is not None
    # re-date it as if issued 14 days earlier, so its days are inside the snapshot and have actuals
    shift = pd.Timedelta(days=14)
    for b in old["branches"]:
        b["training_cutoff"] = str((pd.Timestamp(b["training_cutoff"]) - shift).date())
    for p in old["points"]:
        p["date"] = str((pd.Timestamp(p["date"]) - shift).date())
    client.post_result("forecasts", old)

    monkeypatch.setattr(ForecastEngine, "use_accuracy", True)
    posted: dict[str, list[dict]] = {}
    monkeypatch.setattr(client, "post_result", lambda kind, payload: posted.setdefault(kind, []).append(payload))
    report = Orchestrator(all_engines(), publisher=client).run(snap, only=["forecast"], publish=True)
    out = report.outputs["forecast"]
    assert out.status == "completed" and "forecasts" in posted
    from contracts.results import ForecastAccuracyResult

    (acc,) = posted["forecast-accuracy"]
    res = ForecastAccuracyResult.model_validate(acc)
    assert res.target == "net_sales" and res.published_runs >= 1 and res.scored_days > 0
    assert res.summary[0].branch_id == "all" and res.run.run_id == report.run_id
    summary = out.data["accuracy"]
    assert not summary.empty and summary.iloc[0]["branch_id"] == "all" and summary.iloc[0]["n"] > 0
    assert any("live accuracy:" in w for w in out.warnings)


def test_switch_off_never_reads_past_forecasts(snapshot) -> None:
    from engines.base import RunContext
    from engines.forecast.engine import ForecastEngine

    class Reader:
        def published_results(self, kind, **filters):
            raise AssertionError("read with the switch off")

    out = ForecastEngine().run(RunContext(run_id="r", snapshot=snapshot, outputs={}, results_reader=Reader()))
    assert "accuracy" not in out.data


def test_a_forecast_published_twice_is_scored_once() -> None:
    """Review: a retry that publishes the same forecast again must not double its weight."""
    frames = {"b1": _frame()}
    once = acc.score_published([_published("2024-03-31")], frames, {}, as_of=date(2024, 4, 14))
    twice = acc.score_published([_published("2024-03-31"), _published("2024-03-31")], frames, {}, date(2024, 4, 14))
    assert len(twice) == len(once)
