"""Accuracy round 1: fresher lags for days 1-7 (BE_FORECAST_POOLED_HGROUPS), rolling features
(BE_FORECAST_POOLED_ROLLING) and the pooled x foundation blend (BE_FORECAST_BLEND), all off by default.

SYNTHETIC data: these check the mechanics (point in time, the anchor rule, the default config unchanged), not
accuracy."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from engines.forecast import blend as bl
from engines.forecast import pooled as pl
from engines.forecast.baselines import InsufficientHistory
from engines.forecast.foundation import FoundationForecasts
from tests.test_forecast_pooled import SA, _pool

pytest.importorskip("lightgbm")

ORIGIN = pd.Timestamp("2024-05-01")
BOTH = pl.PooledOptions(tweedie=False, hgroups=True, rolling=True)


def test_off_by_default_and_the_default_config_is_unchanged() -> None:
    from engines.forecast import versioning

    o = pl.options_from({})
    assert not o.hgroups and not o.rolling and bl.enabled({}) is False
    on = pl.options_from({"BE_FORECAST_POOLED_HGROUPS": "1", "BE_FORECAST_POOLED_ROLLING": "1"})
    assert on.hgroups and on.rolling
    s = pl.settings()
    assert set(pl.ROUND1).isdisjoint(s["options"]) and "SHORT_LAGS" not in s and "ROLL_DAYS" not in s
    assert "blend" not in versioning.config()


def test_hgroups_changes_days_1_to_7_only_and_sees_no_future() -> None:
    base, frames = _pool(options=pl.PooledOptions())
    near, _ = _pool(options=pl.PooledOptions(hgroups=True))
    a, b = base.points("b0", ORIGIN), near.points("b0", ORIGIN)
    np.testing.assert_allclose(a[pl.SHORT_HORIZON :], b[pl.SHORT_HORIZON :])
    assert not np.allclose(a[: pl.SHORT_HORIZON], b[: pl.SHORT_HORIZON])
    cut = pl.PooledLightGBM({k: f[f.index <= ORIGIN] for k, f in frames.items()}, near.metas, near.options)
    np.testing.assert_allclose(cut.points("b0", ORIGIN), b)


def test_rolling_adds_four_features_and_still_forecasts() -> None:
    pool, _ = _pool(options=pl.PooledOptions(rolling=True))
    base, _ = _pool()
    assert pool._matrix(ORIGIN)[0].shape[1] == base._matrix(ORIGIN)[0].shape[1] + 4
    assert np.isfinite(pool.points("b0", ORIGIN)).all()


@pytest.mark.parametrize("h,short", [(1, True), (5, True), (7, True), (1, False), (9, False), (14, False)])
def test_every_training_row_uses_only_values_up_to_its_anchor(h: int, short: bool) -> None:
    """A training row (day t, horizon h) of a later fit has the same value features as the forecast row for t made
    at its anchor t - h from data cut there: nothing after the anchor reaches it."""
    pool, frames = _pool(options=BOTH)
    anchor = pd.Timestamp("2024-03-01")
    day = anchor + pd.Timedelta(days=h)
    later = pool._design(frames["b2"], SA, ORIGIN)
    cut = pl.PooledLightGBM({k: f[f.index <= anchor] for k, f in frames.items()}, pool.metas, pool.options)
    at = cut._design(cut.frames["b2"], SA, anchor)
    assert later is not None and at is not None
    i, j = later.days.get_loc(day), at.days.get_loc(day)
    row_l = pool._rows(later, np.array([i]), np.array([later.scale[i - h]]), h, short)
    row_a = pool._rows(at, np.array([j]), np.array([at.scale[at.origin_pos]]), h, short)
    plain = 1 + later.plain_features.shape[1]  # horizon + calendar (as known at each fit's origin): not data
    np.testing.assert_allclose(row_l[:, plain:], row_a[:, plain:], equal_nan=True, rtol=1e-6)
    assert np.isfinite(row_l[:, plain:]).all()


def _members(frames, metas, values=(100.0, 300.0)):
    def fixed(v):
        return lambda contexts, horizon: [np.full(horizon, v) for _ in contexts]

    return [FoundationForecasts(f"m{k}", frames, metas, predictor=fixed(v)) for k, v in enumerate(values)]


def test_blend_is_the_fixed_half_and_half_of_pooled_and_the_foundation_mean() -> None:
    pool, frames = _pool()
    b = bl.BlendForecasts(pool, _members(frames, pool.metas))
    np.testing.assert_allclose(b.points("b1", ORIGIN), 0.5 * pool.points("b1", ORIGIN) + 0.5 * 200.0)
    f = b.model_for("b1", until=ORIGIN).forecast(frames["b1"]["value"], [], ORIGIN, 14)
    assert len(f) == 14 and (f["point"] >= 0).all()
    with pytest.raises(AssertionError):
        b.model_for("b1", until=ORIGIN).forecast(frames["b1"]["value"], [], ORIGIN + pd.Timedelta(days=7), 14)


def test_blend_skips_a_branch_a_member_cannot_forecast() -> None:
    pool, frames = _pool()
    members = _members(frames, pool.metas)
    members[0].load = False  # not preloaded: a miss, never a model load
    b = bl.BlendForecasts(pool, members)
    with pytest.raises(InsufficientHistory):
        b.points("b1", ORIGIN)
    assert b.misses == 1


def test_engine_adds_the_blend_as_one_candidate(snapshot, monkeypatch: pytest.MonkeyPatch) -> None:
    pytest.importorskip("statsmodels")
    from engines.base import RunContext
    from engines.forecast import foundation
    from engines.forecast.engine import ForecastEngine

    monkeypatch.setattr(ForecastEngine, "use_blend", True)
    monkeypatch.setattr(ForecastEngine, "use_pool", True)  # conftest turns it off for the other engine tests
    monkeypatch.setattr(foundation, "available", lambda: True)
    monkeypatch.setitem(foundation.LOADERS, "chronos3", lambda: lambda c, h: [np.full(h, 50.0) for _ in c])
    monkeypatch.setitem(foundation.LOADERS, "tirex2", lambda: lambda c, h: [np.full(h, 70.0) for _ in c])
    out = ForecastEngine().run(RunContext(run_id="run_x", snapshot=snapshot, outputs={}))
    assert out.result is not None
    methods = {bt["method"] for b in out.result["branches"] for bt in b.get("backtests") or []}
    assert bl.NAME in methods and "chronos3" not in methods  # the members are candidates only with their own switch
