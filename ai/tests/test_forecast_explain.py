"""Step 11: an explanation per forecast, from code only (engines/forecast/explain.py, BE_FORECAST_EXPLAIN=1, off).

SYNTHETIC data and the demo tenant: these check the mechanics (drivers learned from history, accuracy source,
texts from keys with code-made numbers), not accuracy."""

from __future__ import annotations

from datetime import date

import numpy as np
import pandas as pd
import pytest

from engines.forecast import explain as ex
from engines.forecast.closures import BranchMeta


def _usable(holidays: list[str], effect: float = -0.3) -> pd.Series:
    days = pd.date_range("2023-01-01", "2024-03-31")
    y = pd.Series(100.0, index=days)
    for h in holidays:
        y[pd.Timestamp(h)] *= 1 + effect
    return y


def test_off_by_default() -> None:
    assert ex.enabled({}) is False and ex.enabled({"BE_FORECAST_EXPLAIN": "1"}) is True


def test_driver_effect_is_learned_from_the_branchs_own_past_events(monkeypatch) -> None:
    from engines.forecast import calendar_features as cfm

    monkeypatch.setattr(cfm, "CALENDAR", True)  # pre-launch 3 (B): drivers read the calendar only behind the gate
    hol = ["2023-05-29", "2023-07-04", "2023-09-04"]
    meta = BranchMeta(country="US", holidays=tuple(pd.Timestamp(h).date() for h in [*hol, "2024-05-27"]))
    d = ex.driver(_usable(hol), meta, "holiday", cutoff=pd.Timestamp("2024-03-31"))
    assert d["i18n_key"] == "forecast.driver.holiday"
    assert d["params"]["past_occurrences"] == 3 and d["params"]["effect_pct"] == pytest.approx(-30.0)


def test_an_event_never_seen_has_no_effect_and_says_so() -> None:
    meta = BranchMeta(country="US", holidays=(date(2024, 5, 27),))
    d = ex.driver(_usable([]), meta, "holiday", cutoff=pd.Timestamp("2024-03-31"))
    assert d["params"]["past_occurrences"] == 0 and d["params"]["effect_pct"] is None


def test_render_fills_numbers_from_code_in_both_languages() -> None:
    params = {"effect_pct": -18.0, "past_occurrences": 2}
    en = ex.render("forecast.driver.ramadan", params, "en")
    ar = ex.render("forecast.driver.ramadan", params, "ar")
    assert "-18" in en and "2" in en and "-18" in ar
    assert set(ex.TEXTS["en"]) == set(ex.TEXTS["ar"])  # every key has both languages


def test_accuracy_prefers_live_and_labels_the_backtest_otherwise() -> None:
    from contracts.results import ForecastBacktest

    bt = [ForecastBacktest(method="auto_ets", folds_selection=8, folds_holdout=5, holdout_wape=12.5, holdout_mase=0.7)]
    a = ex.accuracy_to_date("b1", "auto_ets", bt, live=None)
    assert a["params"]["source"] == "backtest_holdout" and a["params"]["wape"] == 12.5
    live = pd.DataFrame([{"branch_id": "b1", "horizon_bucket": "all", "segment": "all", "wape": 9.0, "n": 30,
                          "relative_mase": 0.8}])  # fmt: skip
    a = ex.accuracy_to_date("b1", "auto_ets", bt, live=live)
    assert a["params"]["source"] == "live" and a["params"]["wape"] == 9.0


def test_engine_keeps_one_explanation_per_branch_in_process(snapshot, monkeypatch) -> None:
    pytest.importorskip("statsmodels")
    from engines.base import RunContext
    from engines.forecast.engine import ForecastEngine

    monkeypatch.setattr(ForecastEngine, "use_explain", True)
    out = ForecastEngine().run(RunContext(run_id="run_x", snapshot=snapshot, outputs={}))
    assert out.result is not None and "explanations" not in out.result  # C-007 pending: not published
    exp = out.data["explanations"]
    served = [b for b in out.result["branches"] if b["status"] != "excluded"]
    assert {e["branch_id"] for e in exp} == {b["branch_id"] for b in served}
    for e in exp:
        assert e["model"]["params"]["model"] and e["accuracy"]["params"]["source"] in ("live", "backtest_holdout")
        assert len(e["points"]) == 14 and all(np.isfinite(p["point"]) for p in e["points"])


def test_applied_only_when_the_served_model_takes_calendar_inputs(monkeypatch) -> None:
    """Review: with the calendar switch on, a baseline was said to apply the calendar drivers."""
    from engines.forecast import calendar_features as cfm

    monkeypatch.setattr(cfm, "CALENDAR", True)
    assert ex.applies_calendar("seasonal_naive") is False
    assert ex.applies_calendar("auto_ets") is True
    assert ex.applies_calendar("pooled_lightgbm") is True
    monkeypatch.setattr(cfm, "CALENDAR", False)  # pre-launch 3 (B): the pooled model no longer bypasses the flag
    assert ex.applies_calendar("auto_ets") is False and ex.applies_calendar("pooled_lightgbm") is False
