"""Code review of everything since 0.13.0 (step 4): one test per real finding, written before its fix."""

from __future__ import annotations

from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from engines.forecast import foundation
from engines.forecast.closures import BranchMeta
from engines.forecast.data_checks import branch_frame
from engines.forecast.foundation import FoundationForecasts

pytest.importorskip("statsmodels")

END = pd.Timestamp("2024-06-30")


def test_every_failed_extra_result_is_kept_in_the_run_warnings(snapshot) -> None:
    from connect.orchestrator import Orchestrator
    from engines.base import Engine, EngineOutput

    class Many(Engine):
        name = "many"
        result_kind = "main"

        def run(self, ctx):
            return EngineOutput(result={"a": 1}, extra_results=[("x", {}), ("y", {}), ("z", {})])

    class Publisher:
        def post_result(self, kind, payload):
            if kind in ("x", "y"):
                raise RuntimeError("404")

    report = Orchestrator([Many()], publisher=Publisher()).run(snapshot, publish=True)  # type: ignore[arg-type]
    text = " ".join(report.warnings["many"])
    assert "x result not published" in text and "y result not published" in text


def test_get_forecast_asks_for_net_sales_unless_told_otherwise() -> None:
    from tests.test_tool_gateway_security import run

    res, fake = run("get_forecast", {"branch_id": "3"})
    assert res.ok and fake.calls[0]["args"]["target"] == "net_sales"
    res, fake = run("get_forecast", {"branch_id": "3", "target": "orders"})
    assert res.ok and fake.calls[0]["args"]["target"] == "orders"
    res, _ = run("get_forecast", {"branch_id": "3", "target": "covers"})
    assert not res.ok


def _daily(n: int, branch: str, offset: int = 0) -> pd.DataFrame:
    days = pd.date_range(end=END - pd.Timedelta(days=offset), periods=n)
    v = [100.0 + 10 * (i % 7) + (i % 5) for i in range(n)]
    return pd.DataFrame({"business_date": days, "branch_id": branch, "net_sales": v})


def test_a_foundation_model_failing_partway_is_served_by_no_branch(monkeypatch: pytest.MonkeyPatch) -> None:
    """The first branch fits every origin; the second branch lags 3 days, needs new origins, and the model fails
    there. After the run no branch may serve it, so the warning 'not used in this run' is true."""
    from engines.forecast.engine import ForecastEngine

    daily = pd.concat([_daily(200, "a"), _daily(197, "b", offset=3)], ignore_index=True)
    metas = {"a": BranchMeta(), "b": BranchMeta()}
    frames = {b: branch_frame(daily, None, b, "net_sales", metas[b]) for b in metas}
    monkeypatch.setattr(foundation, "available", lambda: True)
    ctx = SimpleNamespace(
        marts=SimpleNamespace(branch_daily=daily, sales=None),
        snapshot=SimpleNamespace(window=(daily["business_date"].min().date(), END.date())),
    )
    calls: list[int] = []

    def fine(contexts, horizon):
        calls.append(1)
        return [np.asarray(c[-35 : -35 + horizon], dtype=float) for c in contexts]  # exact: a 35-day cycle

    engine = ForecastEngine()
    alone, _, _ = engine._forecast_branches(
        ctx,
        ["a"],
        metas,
        [FoundationForecasts("chronos3", frames, metas, predictor=fine)],  # type: ignore[arg-type]
    )
    assert alone[0].model == "chronos3"  # without the failure, branch a serves it
    first_branch_calls = len(calls)
    calls.clear()

    def flaky(contexts, horizon):  # works for every origin branch a needs, fails on the first new one
        if len(calls) >= first_branch_calls:
            raise RuntimeError("worker died")
        return fine(contexts, horizon)

    member = FoundationForecasts("chronos3", frames, metas, predictor=flaky)
    branches, _, notes = engine._forecast_branches(ctx, ["a", "b"], metas, [member])  # type: ignore[arg-type]
    assert member.error is not None
    assert all(b.model != "chronos3" for b in branches)
    assert any("chronos3 not used in this run" in n for n in notes)


def test_fit_origin_never_retries_a_failed_model() -> None:
    calls: list[int] = []

    def broken(contexts, horizon):
        calls.append(1)
        raise RuntimeError("bad weights")

    d = _daily(120, "a")
    frames = {"a": branch_frame(d, None, "a", "net_sales", BranchMeta())}
    m = FoundationForecasts("tirex2", frames, {}, predictor=broken)
    with pytest.raises(foundation.ModelError):
        m.fit_origin(END)
    with pytest.raises(foundation.ModelError):
        m.fit_origin(END - pd.Timedelta(days=7))
    assert len(calls) == 1


def test_aov_branches_do_not_claim_a_backtested_selection() -> None:
    from contracts.results import ForecastBranch, ForecastSelection
    from engines.forecast import targets as tg

    sel = ForecastSelection.model_construct(served="pooled_lightgbm", decision="selected", reason="won")
    b = ForecastBranch.model_construct(branch_id="x", status="forecast", model="pooled_lightgbm", reasons=[],
                                       selection=sel, model_version=None)  # fmt: skip
    o = ForecastBranch.model_construct(branch_id="x", status="forecast", model="theta", reasons=[], selection=sel)
    (a,), _ = tg.aov([b], [], [o], [], version="0.14.0")
    assert a.model == tg.AOV_MODEL and a.model_version == f"{tg.AOV_MODEL}@0.14.0"
    assert a.selection.served == tg.AOV_MODEL and a.selection.decision == "not_backtested"


def test_a_broken_accuracy_result_is_a_warning_not_a_failed_forecast(snapshot, monkeypatch) -> None:
    from engines.base import RunContext
    from engines.forecast.engine import ForecastEngine

    def boom(*a, **k):
        raise ValueError("unexpected column")

    monkeypatch.setattr(ForecastEngine, "use_accuracy", True)
    scored = (pd.DataFrame([{"x": 1}]), [], [], 1, set())
    monkeypatch.setattr(ForecastEngine, "live_accuracy", lambda self, *a, **k: scored)
    monkeypatch.setattr(ForecastEngine, "_accuracy_result", boom)
    out = ForecastEngine().run(RunContext(run_id="r", snapshot=snapshot, outputs={}))
    assert out.status == "completed" and out.result is not None
    assert not [k for k, _ in out.extra_results if k == "forecast-accuracy"]
    assert any("accuracy result not built" in w for w in out.warnings)
