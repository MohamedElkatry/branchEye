"""training_cutoff is the last day a model actually learned from. A branch whose data lags the snapshot is
forecast from its own last known day: horizon 1 is the first day it has not seen, and the trailing days that have
not arrived are forecast, never filled in from earlier weeks, nor counted in the training data hash."""

from datetime import date

import pandas as pd
import pytest

from clients.dotnet_client import DotNetClient
from contracts.results import ForecastResult
from data.snapshot import build_snapshot
from engines.base import RunContext
from engines.forecast import models as M
from engines.forecast.closures import branch_meta
from engines.forecast.data_checks import branch_frame, check_branch, history_hash, trained_cutoff
from engines.forecast.engine import TARGET, ForecastEngine
from engines.forecast.models import SEASONAL_NAIVE

DUBAI = "sq:DXB-07"


@pytest.fixture(scope="module", autouse=True)
def _fast_engine():
    saved = ForecastEngine.evaluated_models
    ForecastEngine.evaluated_models = (SEASONAL_NAIVE,)
    yield
    ForecastEngine.evaluated_models = saved


@pytest.fixture(scope="module")
def multi(mock_http):
    return build_snapshot(
        DotNetClient("http://mock", "multi-pos-token", page_size=20000, http=mock_http, tenant_id="demo-multi-pos")
    )


def _classes(*names: str) -> pd.Series:
    return pd.Series(list(names), index=pd.date_range("2024-01-01", periods=len(names)), dtype=object)


@pytest.mark.parametrize(
    ("classes", "expected"),
    [
        (("normal", "normal", "normal"), date(2024, 1, 3)),
        (("normal", "zero_sales", "missing", "missing"), date(2024, 1, 2)),  # data not arrived yet
        (("normal", "normal", "partial"), date(2024, 1, 2)),  # day not finished
        (("normal", "normal", "negative_net_sales"), date(2024, 1, 2)),
        (("normal", "normal", "closed"), date(2024, 1, 3)),  # declared closed: known (0)
        (("missing", "missing"), date(2024, 1, 31)),  # nothing known: fallback
    ],
)
def test_trained_cutoff_is_the_last_known_day(classes, expected):
    assert trained_cutoff(_classes(*classes), date(2024, 1, 31)) == expected


def test_a_lagging_branch_is_forecast_from_its_last_known_day(multi):
    out = ForecastEngine().run(RunContext("r", multi, {}))
    res = ForecastResult.model_validate(out.result)
    end = multi.window[1]
    for b in res.branches:
        pts = [p for p in res.points if p.branch_id == b.branch_id]
        assert pts[0].horizon_days == 1 and len(pts) == 14
        assert all((p.date - b.training_cutoff).days == p.horizon_days for p in pts)
        if b.branch_id == DUBAI:
            assert b.training_cutoff == b.data_until < end  # 2 days behind the snapshot
        else:
            assert b.training_cutoff == end
    assert any(f"{DUBAI}: last known day" in w for w in out.warnings)


def test_the_final_fit_sees_nothing_after_training_cutoff(multi, monkeypatch):
    seen: list[tuple[pd.Timestamp, pd.Timestamp]] = []
    real = M.SEASONAL_NAIVE.forecaster

    def spy(usable, closed, cutoff, horizon):
        seen.append((cutoff, usable.index.max()))
        return real(usable, closed, cutoff, horizon)

    monkeypatch.setitem(M.CANDIDATES, "seasonal_naive", M.ForecastModel("seasonal_naive", spy))  # frozen model
    res = ForecastResult.model_validate(ForecastEngine().run(RunContext("r", multi, {})).result)
    dubai = next(b for b in res.branches if b.branch_id == DUBAI)
    final = [s for s in seen if s[0] == pd.Timestamp(dubai.training_cutoff)]
    assert final and all(last <= cut for cut, last in seen)


def test_the_hash_covers_exactly_the_days_up_to_the_cutoff(multi):
    meta = branch_meta(multi)[DUBAI]
    ctx = RunContext("r", multi, {})
    frame = branch_frame(ctx.marts.branch_daily, ctx.marts.sales, DUBAI, TARGET, meta)
    check = check_branch(frame, multi.window[1], meta)
    cut = trained_cutoff(check.day_class, multi.window[1])
    later = frame.copy()
    later.loc[pd.Timestamp(multi.window[1]), "value"] = 12345.0  # an unseen day changes: hash does not
    assert history_hash(later, check.day_class, cut) == history_hash(frame, check.day_class, cut)
    earlier = frame.copy()
    earlier.loc[pd.Timestamp(cut), "value"] = 12345.0  # a trained day changes: hash does
    assert history_hash(earlier, check.day_class, cut) != history_hash(frame, check.day_class, cut)
