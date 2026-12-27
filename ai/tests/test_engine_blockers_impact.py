"""P0-2 (C-053): the Expected Impact (money) is off by default, experimental and validated when on. SYNTHETIC."""

from __future__ import annotations

import pandas as pd
import pytest

from contracts.results import PriceElasticityResult
from engines.base import RunContext
from engines.price_elasticity import engine as pe
from engines.strategic_assessment import engine as sa
from tests import test_alerts as t
from tests.test_price_elasticity import _series
from tests.test_strategic_assessment import MARGIN, _docs, _lines


def _run(true_e=-0.5, days=None, levels=(10.0, 11.0, 12.0), noise=0.05, on=False, monkeypatch=None):
    snap = t._snap(None)
    ctx = RunContext(run_id="r", snapshot=snap, outputs={})
    p = ctx.marts.product_daily
    last = pd.Timestamp(snap.window[1])
    n = days or pe.WINDOW_DAYS
    dates = pd.date_range(last - pd.Timedelta(days=n - 1), last)
    s = _series(true_e, days=n, levels=levels, noise=noise).assign(date=dates)
    mine = p[(p["branch_id"].astype(str) == "fdx:RUH-01") & (p["product_id"].astype(str) == "fdx:P1")]
    planted = pd.DataFrame({"business_date": dates, "branch_id": "fdx:RUH-01", "product_id": "fdx:P1",
                            "qty": s["qty"].to_numpy(), "net_sales": (s["qty"] * s["price"]).to_numpy(),
                            "cost": (s["qty"] * 6.0).to_numpy()})  # fmt: skip
    ctx.marts.__dict__["product_daily"] = pd.concat([p[~p.index.isin(mine.index)], planted], ignore_index=True)
    monkeypatch.setattr(pe, "EXPECTED_IMPACT", on)
    return PriceElasticityResult.model_validate(pe.PriceElasticityEngine().run(ctx).result)


def _item(res):
    return next(i for i in res.items if i.branch_id == "fdx:RUH-01" and i.product_id == "fdx:P1")


def test_the_flag_is_off_by_default() -> None:
    assert pe.EXPECTED_IMPACT is False


def test_flag_off_publishes_no_money_figure(monkeypatch) -> None:
    res = _run(on=False, monkeypatch=monkeypatch)
    item = _item(res)
    assert item.status == "estimated" and item.elasticity is not None  # the estimate itself is still shown
    assert item.suggestion is None and item.impact_checks_failed == []
    assert res.expected_impact.status == "off" and res.expected_impact.conditions is None
    assert res.summary.suggestions == 0 and res.summary.expected_impact is None
    assert res.summary.expected_impact_revenue_only is None
    assert all(i.suggestion is None for i in res.items)


def test_flag_on_and_validated_publishes_a_labelled_experimental_figure(monkeypatch) -> None:
    res = _run(on=True, monkeypatch=monkeypatch)
    sg = _item(res).suggestion
    assert sg is not None and res.expected_impact.status == "on" and res.expected_impact.label == "experimental"
    assert sg.label == "experimental" and sg.measure == "gross_profit" and sg.impact_basis == "margin"
    assert sg.currency == res.currency and sg.period is not None
    assert (sg.period.end - sg.period.start).days == sg.impact_days - 1
    assert "other_factors_unchanged" in sg.assumptions and "net_price_before_tax" in sg.assumptions
    c = res.expected_impact.conditions
    assert c and c.min_days == pe.IMPACT_MIN_DAYS and c.max_interval_width == pe.MAX_HIGH_WIDTH


def test_flag_on_but_a_short_history_fails_validation(monkeypatch) -> None:
    res = _run(days=80, on=True, monkeypatch=monkeypatch)  # estimable (56+ days) but below IMPACT_MIN_DAYS
    item = _item(res)
    assert item.status == "estimated" and item.suggestion is None and "sample" in item.impact_checks_failed
    assert res.summary.suggestions == 0 and res.summary.expected_impact is None


def test_flag_on_but_no_real_price_change_fails_validation(monkeypatch) -> None:
    res = _run(levels=(10.0, 10.6), on=True, monkeypatch=monkeypatch)  # a 6% step: an estimate, not an experiment
    item = _item(res)
    assert item.suggestion is None
    assert item.status != "estimated" or "price_change" in item.impact_checks_failed


def test_flag_on_but_a_range_that_touches_zero_fails_validation(monkeypatch) -> None:
    res = _run(true_e=-0.05, noise=0.25, on=True, monkeypatch=monkeypatch)  # almost inelastic and noisy
    item = _item(res)
    assert item.suggestion is None
    assert item.status != "estimated" or "interval" in item.impact_checks_failed


def test_the_strategic_assessment_never_shows_the_figure_unless_it_is_on() -> None:
    docs = _docs(
        **{"price-elasticity": {"items": [{"branch_id": "b1", "suggestion": {"expected_impact": 9.0, **MARGIN}}]}}
    )
    eng = sa.StrategicAssessmentEngine()
    assert not [x for x in _lines(eng._scope(None, [], docs), "opportunities") if x.kind == "price_suggestions"]
    docs["price-elasticity"]["expected_impact"] = {"status": "off"}
    assert not [x for x in _lines(eng._scope("b1", [], docs), "opportunities") if x.kind == "price_suggestions"]
    docs["price-elasticity"]["expected_impact"] = {"status": "on"}
    assert [x for x in _lines(eng._scope("b1", [], docs), "opportunities") if x.kind == "price_suggestions"]


def test_an_off_run_flows_to_no_strategic_line(monkeypatch) -> None:
    res = _run(on=False, monkeypatch=monkeypatch)
    docs = _docs(**{"price-elasticity": res.model_dump(mode="json")})
    for branch in (None, "fdx:RUH-01"):
        assert not [x for x in _lines(sa.StrategicAssessmentEngine()._scope(branch, [], docs), "opportunities")
                    if x.kind == "price_suggestions"]  # fmt: skip


@pytest.mark.parametrize("lang", ["en", "ar"])
def test_the_text_says_experimental(lang) -> None:
    from connect import i18n

    for key in ("assessment.price_suggestions", "assessment.price_suggestions_count"):
        text = i18n.render(key, {"count": 2, "impact": 5.0, "currency": "SAR", "days": 28}, lang)
        assert ("experimental" in text) if lang == "en" else ("تجريبي" in text)


def test_the_validation_conditions_one_by_one() -> None:
    d = _series(-0.5, days=120)  # 120 days, 10-day blocks at 10 / 11 / 12: a real price change
    assert pe.impact_checks(d, -0.7, -0.3) == []
    assert pe.impact_checks(d, -0.7, 0.1) == ["interval"]  # the range reaches zero
    assert pe.impact_checks(d, -2.5, -0.3) == ["interval"]  # wider than MAX_HIGH_WIDTH
    assert pe.impact_checks(d.head(60), -0.7, -0.3) == ["sample"]
    flat = _series(-0.5, days=120, levels=(10.0, 10.3))
    assert pe.impact_checks(flat, -0.7, -0.3) == ["price_change"]
