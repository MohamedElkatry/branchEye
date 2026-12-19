"""Per-branch bias correction (bias.py). SYNTHETIC rows: these check the mechanics (point in time, shrinkage, cap,
served model only, the engine path), not accuracy."""

from __future__ import annotations

import pandas as pd
import pytest

from engines.forecast import bias
from engines.forecast.backtest import COLUMNS


def _rows(forecasts: dict[str, float], origins: int = 10, actual: float = 100.0) -> pd.DataFrame:
    rows = []
    for o in pd.date_range("2024-01-07", periods=origins, freq="7D"):
        for h in range(1, 15):
            for m, fc in forecasts.items():
                rows.append((m, "selection", o, o + pd.Timedelta(days=h), h, actual, fc, abs(actual - fc), 10.0, "n"))
    return pd.DataFrame(rows, columns=COLUMNS)


def test_on_by_default_since_0_14_0() -> None:
    assert bias.enabled({}) is True
    assert bias.enabled({"BE_FORECAST_BIAS": "0"}) is False


def test_factor_is_shrunk_toward_one_and_uses_only_the_served_model() -> None:
    errors = _rows({"chronos3": 97.0, "auto_ets": 120.0})
    c = bias.factor(errors, "chronos3", errors["date"].max())
    n = bias.WINDOW_ORIGINS
    assert c.origins == n
    assert c.raw == pytest.approx(100 / 97)
    assert c.factor == pytest.approx(1 + (100 / 97 - 1) * n / (n + bias.SHRINK_ORIGINS))
    assert 1.0 < c.factor < c.raw  # shrunk, and the other model's +20% bias played no part


def test_factor_is_point_in_time() -> None:
    """Only origins whose whole forecast window ends on or before the cutoff count: later residuals never do."""
    early = _rows({"m": 95.0}, origins=10)
    cutoff = pd.Timestamp("2024-01-07") + pd.Timedelta(days=7 * 2 + 14)  # windows of the first 3 origins are known
    late = early[early["date"] > cutoff].assign(forecast=50.0)  # a huge later error, not known at the cutoff
    errors = pd.concat([early[early["date"] <= cutoff], late])
    c = bias.factor(errors, "m", cutoff)
    assert c.origins == 3
    assert c.raw == pytest.approx(100 / 95)


def test_short_history_gets_no_correction_and_the_cap_holds() -> None:
    one = _rows({"m": 80.0}, origins=1)
    c = bias.factor(one, "m", one["date"].max())
    assert (c.factor, c.raw) == (1.0, None)
    assert "need" in c.describe()
    far = _rows({"m": 50.0})
    assert bias.factor(far, "m", far["date"].max()).factor == pytest.approx(1 + bias.CAP)
    assert bias.factor(_rows({"m": 200.0}), "other", pd.Timestamp("2030-01-01")).factor == 1.0  # no rows


def test_apply_keeps_closures_at_zero() -> None:
    fc = pd.DataFrame({"point": [10.0, 0.0, 20.0]})
    out = bias.apply(fc, bias.Correction(1.05, 8, 1.1))
    assert out["point"].tolist() == pytest.approx([10.5, 0.0, 21.0])
    assert bias.apply(fc, bias.Correction(1.0, 1, None)) is fc


def test_engine_applies_the_factor_to_the_served_point(snapshot, monkeypatch: pytest.MonkeyPatch) -> None:
    pytest.importorskip("statsmodels")
    from engines.base import RunContext
    from engines.forecast.engine import ForecastEngine

    def run() -> dict:
        return ForecastEngine().run(RunContext(run_id="r", snapshot=snapshot, outputs={})).result

    monkeypatch.setattr(bias, "ENABLED", False)
    off = run()
    monkeypatch.setattr(bias, "ENABLED", True)
    on = run()
    changed = 0
    for b_off, b_on in zip(off["branches"], on["branches"], strict=True):
        if not b_on.get("selection") or b_on["status"] == "excluded":
            continue
        assert b_on["model"] == b_off["model"]  # the correction never changes the served model
        assert "bias factor" in b_on["selection"]["reason"]
        pts_off = [p for p in off["points"] if p["branch_id"] == b_off["branch_id"]]
        pts_on = [p for p in on["points"] if p["branch_id"] == b_on["branch_id"]]
        ratios = [a["point"] / b["point"] for a, b in zip(pts_on, pts_off, strict=True) if b["point"] > 0]
        assert max(ratios) - min(ratios) < 1e-4  # one factor per branch (points are published rounded)
        assert 1 - bias.CAP - 1e-4 <= ratios[0] <= 1 + bias.CAP + 1e-4
        assert all(a["point"] == 0 for a, b in zip(pts_on, pts_off, strict=True) if b["point"] == 0)
        changed += abs(ratios[0] - 1) > 1e-4
    assert changed  # the demo chain's served models are biased enough for a factor other than 1.0
