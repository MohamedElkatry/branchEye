"""Price elasticity and Expected Impact (C-050). SYNTHETIC demand with a known elasticity; mechanics only."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from contracts.results import PriceElasticityResult
from engines.base import RunContext
from engines.price_elasticity import engine as pe
from tests import test_alerts as t


def _series(
    true_e: float, days: int = 150, noise: float = 0.05, seed: int = 7, levels=(10.0, 11.0, 12.0)
) -> pd.DataFrame:
    """Daily units for a product whose price steps through `levels` for 10-day blocks, demand = k * price^e * noise."""
    rng = np.random.default_rng(seed)
    dates = pd.date_range("2024-01-01", periods=days)
    price = np.array([levels[(i // 10) % len(levels)] for i in range(days)])
    qty = 100 * (price / 10.0) ** true_e * np.exp(rng.normal(0, noise, days))
    return pd.DataFrame({"date": dates, "qty": qty, "price": price})


def test_the_estimator_recovers_a_known_elasticity_and_says_when_it_cannot() -> None:
    est = pe.estimate(_series(-1.5))
    assert not isinstance(est, str)
    e, se, tval, n = est
    assert abs(e - (-1.5)) < 2 * se and abs(tval) > 3 and n == 150
    assert pe.estimate(_series(-1.5).head(20)) == "few_days"
    assert pe.estimate(_series(-1.5, levels=(10.0,))) == "no_price_change"
    assert pe.estimate(_series(-1.5, levels=(10.0, 10.2))) == "no_price_change"  # a 2% spread is no experiment


def test_impact_formula_is_margin_after_the_units_respond() -> None:
    # price 10, cost 6, 1000 units, +5% with elasticity -0.5: units 1000*1.05^-0.5, margin (10.5-6)*q1 - (10-6)*1000
    q1 = 1000 * 1.05**-0.5
    assert pe.impact(10.0, 6.0, 1000.0, -0.5, 0.05) == pytest.approx((10.5 - 6) * q1 - 4000)
    assert pe.impact(10.0, None, 1000.0, -0.5, 0.05) == pytest.approx(
        10.5 * q1 - 10000
    )  # revenue when the cost is unknown
    assert pe.PriceElasticityEngine._suggest(10.0, 6.0, 1000.0, -0.5, -0.9, -0.1).change_pct == 5.0  # inelastic: raise
    assert (
        pe.PriceElasticityEngine._suggest(10.0, 6.0, 1000.0, -3.0, -3.2, -2.8).change_pct == -5.0
    )  # elastic with a margin: lower
    assert (
        pe.PriceElasticityEngine._suggest(10.0, 6.0, 1000.0, -1.0, -3.0, 1.0) is None
    )  # the range crosses zero impact: no suggestion


@pytest.fixture(scope="module")
def run():
    snap = t._snap(None)
    ctx = RunContext(run_id="r", snapshot=snap, outputs={})
    p = ctx.marts.product_daily
    last = pd.Timestamp(snap.window[1])
    days = pd.date_range(last - pd.Timedelta(days=pe.WINDOW_DAYS - 1), last)
    s = _series(-0.5, days=len(days)).assign(date=days)
    mine = p[(p["branch_id"].astype(str) == "fdx:RUH-01") & (p["product_id"].astype(str) == "fdx:P1")]
    planted = pd.DataFrame(
        {
            "business_date": days,
            "branch_id": "fdx:RUH-01",
            "product_id": "fdx:P1",
            "qty": s["qty"].to_numpy(),
            "net_sales": (s["qty"] * s["price"]).to_numpy(),
            "cost": (s["qty"] * 6.0).to_numpy(),
        }
    )
    ctx.marts.__dict__["product_daily"] = pd.concat([p[~p.index.isin(mine.index)], planted], ignore_index=True)
    pe.EXPECTED_IMPACT = True  # the money figure is off by default (C-053); these tests cover it when switched on
    try:
        out = pe.PriceElasticityEngine().run(ctx)
    finally:
        pe.EXPECTED_IMPACT = False
    return snap, ctx, PriceElasticityResult.model_validate(out.result)


def test_an_estimate_with_a_range_confidence_and_a_supported_suggestion(run) -> None:
    _, _, res = run
    item = next(i for i in res.items if i.branch_id == "fdx:RUH-01" and i.product_id == "fdx:P1")
    assert item.status == "estimated" and item.label == "estimate" and item.confidence in ("medium", "high")
    assert item.ci_low < item.elasticity < item.ci_high and abs(item.elasticity - (-0.5)) < 0.25
    assert item.unit_cost == pytest.approx(6.0, abs=0.01) and item.price_min == 10.0 and item.price_max == 12.0
    sg = item.suggestion
    assert sg is not None and sg.change_pct == 5.0 and sg.impact_basis == "margin" and sg.impact_days == pe.IMPACT_DAYS
    assert sg.impact_low > 0 and sg.impact_low <= sg.expected_impact <= sg.impact_high
    assert sg.suggested_price == pytest.approx(item.current_price * 1.05, abs=0.01)
    assert res.summary.suggestions == 1 and res.summary.expected_impact == sg.expected_impact


def test_products_without_a_price_signal_say_not_enough_data_never_a_number(run) -> None:
    _, _, res = run
    others = [i for i in res.items if not (i.branch_id == "fdx:RUH-01" and i.product_id == "fdx:P1")]
    assert others and all(
        i.status == "not_enough_data" and i.elasticity is None and i.suggestion is None for i in others
    )
    assert {i.reason for i in others} <= {"no_price_change", "few_days", "unreliable_estimate", "no_sales"}
    assert res.summary.items == len(res.items) and res.summary.estimated == 1


def test_a_positive_slope_is_not_demand_and_the_switch(run, monkeypatch) -> None:
    snap, ctx, _ = run
    s = _series(+1.0)  # sales rise with the price: a promotion or a season, not elasticity
    est = pe.estimate(s)
    assert not isinstance(est, str) and est[0] > 0
    item = pe.PriceElasticityEngine()._item("b", "p", None, s.rename(columns={"date": "business_date"}).assign(
        net_sales=lambda d: d["qty"] * d["price"], cost=float("nan")), s["date"].max())  # fmt: skip
    assert item.status == "not_enough_data" and item.reason == "unreliable_estimate" and item.elasticity is None
    monkeypatch.setattr(pe, "ENABLED", False)
    assert pe.PriceElasticityEngine().run(ctx).status == "skipped"


def test_benjamini_hochberg_adjusted_p_values_match_the_textbook_values() -> None:
    """P2-5 (C-065): the adjustment is the standard one (monotone, capped at 1, order independent)."""
    p = {"a": 0.001, "b": 0.008, "c": 0.039, "d": 0.041, "e": 0.042, "f": 0.60}
    q = pe.bh_q_values(p)
    # q_k = min over j >= k of p_j * m / j, with m = 6
    assert q["f"] == pytest.approx(0.60) and q["e"] == pytest.approx(0.042 * 6 / 5)
    assert q["d"] == pytest.approx(min(0.041 * 6 / 4, q["e"])) and q["c"] == pytest.approx(min(0.039 * 6 / 3, q["d"]))
    assert q["b"] == pytest.approx(0.008 * 6 / 2) and q["a"] == pytest.approx(0.001 * 6 / 1)
    assert all(0 <= v <= 1 for v in q.values()) and pe.bh_q_values({}) == {}
    assert pe.bh_q_values({"x": 0.03}) == {"x": pytest.approx(0.03)}  # one test: no adjustment
    assert pe.p_value(0.0) == pytest.approx(1.0) and pe.p_value(-2.5) == pytest.approx(pe.p_value(2.5), abs=1e-12)


def test_an_estimate_that_does_not_survive_the_multiple_testing_control_is_not_published(run) -> None:
    """With hundreds of products one clears |t| >= 2.5 by chance: kept only when its q-value is within FDR_Q."""
    _, _, res = run
    kept = [i for i in res.items if i.status == "estimated"]
    assert res.summary.fdr_q == pe.FDR_Q and res.summary.tests_run >= len(kept)
    assert all(i.q_value is not None and i.q_value <= pe.FDR_Q for i in kept)


def test_a_strict_false_discovery_rate_demotes_the_estimate_with_its_reason(run, monkeypatch) -> None:
    _, ctx, res = run
    assert any(i.status == "estimated" for i in res.items)  # control: it is kept at the default rate
    monkeypatch.setattr(pe, "FDR_Q", -1.0)  # nothing can pass
    out = PriceElasticityResult.model_validate(pe.PriceElasticityEngine().run(ctx).result)
    assert not any(i.status == "estimated" for i in out.items)
    demoted = [i for i in out.items if i.reason == "multiple_testing"]
    assert demoted and all(i.elasticity is None and i.suggestion is None and i.q_value is not None for i in demoted)
    assert out.summary.estimated == 0 and out.summary.suggestions == 0
