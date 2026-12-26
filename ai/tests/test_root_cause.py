"""Root cause engine (C-042). SYNTHETIC data (the multi-POS mock with planted events): checks the mechanics only."""

from __future__ import annotations

import pandas as pd
import pytest

from connect import i18n
from contracts.results import DRIVERS, Alert, RootCausesResult
from engines.anomaly.engine import AnomalyEngine
from engines.base import EngineOutput, RunContext
from engines.root_cause import engine as rc
from tests import test_alerts as t
from tests.test_anomaly import _snapshot as planted_snapshot

RECENT = [("fdx:RUH-01", "2024-08-24", 2, 0.35), ("fdx:JED-02", "2024-08-26", 1, 2.5),
          ("sq:DXB-07", "2024-08-25", 1, 0.3)]  # fmt: skip
LOW = [{"alert_type": "food_cost_pct_high", "branch_id": None, "threshold": 20.0, "enabled": True},
       {"alert_type": "waste_pct_high", "branch_id": None, "threshold": 1.0, "enabled": True}]  # fmt: skip


def _run(snap, alerts: EngineOutput, **outputs) -> tuple[RunContext, EngineOutput]:
    ctx = RunContext(run_id="r", snapshot=snap, outputs={"alerts": alerts, **outputs})
    return ctx, rc.RootCauseEngine().run(ctx)


@pytest.fixture(scope="module")
def planted():
    snap = planted_snapshot(RECENT)
    anomaly = AnomalyEngine().run(RunContext(run_id="r", snapshot=snap, outputs={}))
    alerts = t._run(snap, {"anomaly": anomaly})
    ctx, out = _run(snap, alerts)
    return snap, alerts, ctx, out


@pytest.fixture(scope="module")
def costs():
    snap = t._snap(LOW)
    alerts = t._run(snap)
    return snap, alerts, *_run(snap, alerts)


def _by(out: EngineOutput, kind: str, branch: str):
    return next(i for i in out.data["root_causes"] if i.alert_type == kind and i.branch_id == branch)


# ---------------------------------------------------------------- sales drops and spikes
def test_a_sales_drop_is_split_into_orders_and_order_value(planted) -> None:
    snap, alerts, ctx, out = planted
    res = RootCausesResult.model_validate(out.result)
    assert res.label == "hypothesis" and res.alerts_run_id == alerts.result["run"]["run_id"]
    ruh = _by(out, "sales_drop", "fdx:RUH-01")
    first = ruh.drivers[0]
    assert first.driver == "order_value_change" and first.share_pct > 80 and first.evidence_strength == "high"
    assert [d.rank for d in ruh.drivers] == list(range(1, len(ruh.drivers) + 1))
    dxb = {d.driver: d for d in _by(out, "sales_drop", "sq:DXB-07").drivers}
    shares = [dxb[k].share_pct for k in ("orders_change", "order_value_change") if k in dxb]
    assert len(shares) == 2 and sum(shares) == pytest.approx(100.0, abs=0.2)  # the two effects add up to the change
    assert {i.alert_id for i in out.data["root_causes"]} == {a.alert_id for a in alerts.data["alerts"]
                                                           if a.type in ("sales_drop", "sales_spike")}  # fmt: skip


def test_every_driver_is_labelled_rendered_and_never_uses_later_data(planted) -> None:
    snap, alerts, ctx, out = planted
    by_id = {a.alert_id: a for a in alerts.data["alerts"]}
    for item in out.data["root_causes"]:
        assert item.label == "hypothesis"
        end = by_id[item.alert_id].period.end
        for d in item.drivers:
            assert d.driver in DRIVERS and d.evidence_strength in ("low", "medium", "high")
            assert i18n.render(d.text_key, d.params, "en") and i18n.render(d.text_key, d.params, "ar")
            for ev in d.evidence:  # no leakage: nothing after the alert's last day, the baseline before its first
                assert ev.period.end <= end
                assert ev.baseline_period is None or ev.baseline_period.end < ev.period.start


def test_a_gap_in_the_sales_is_the_first_driver(planted) -> None:
    snap, alerts, ctx, out = planted
    gone = pd.Timestamp("2024-08-27")
    d = ctx.marts.branch_daily
    shifted = d.assign(
        is_missing_day=d["is_missing_day"] | ((d["branch_id"] == "fdx:RUH-01") & (d["business_date"] == gone))
    )
    ctx.marts.__dict__["branch_daily"] = shifted  # cached_property: one day of RUH-01 has no sales
    try:
        alert = next(a for a in alerts.data["alerts"] if a.branch_id == "fdx:RUH-01" and a.type == "sales_drop")
        moved = alert.model_copy(update={"period": alert.period.model_copy(update={"end": gone.date()})})
        (gap,) = rc.RootCauseEngine()._gap(ctx, moved)
    finally:
        ctx.marts.__dict__["branch_daily"] = d
    assert gap.driver == "data_gap" and gap.evidence_strength == "high" and gap.params["count"] == 1
    assert gap.params["dates"] == "2024-08-27" and i18n.render(gap.text_key, gap.params, "ar")


# ---------------------------------------------------------------- cost and waste
def test_a_cost_level_that_did_not_change_is_said_to_be_standing(costs) -> None:
    snap, alerts, ctx, out = costs
    food = _by(out, "food_cost_pct_high", "fdx:JED-02")
    assert [d.driver for d in food.drivers] == ["persistent_level"]  # not a made-up cause
    assert food.drivers[0].share_pct is None and food.drivers[0].evidence[0].metric == "food_cost_pct"
    assert "supplier_invoices" in food.not_checked


def test_waste_that_rose_names_the_item_and_the_reason(costs) -> None:
    snap, alerts, ctx, out = costs
    waste = _by(out, "waste_pct_high", "fdx:RUH-01")  # 14.29 -> 17.14 a day in the mock
    kinds = [d.driver for d in waste.drivers]
    assert "waste_item" in kinds and "waste_reason" in kinds and "persistent_level" not in kinds
    item = next(d for d in waste.drivers if d.driver == "waste_item")
    assert item.params["key"] == "fdx:I-CRS" and item.evidence[0].source == "waste"
    assert item.evidence[0].item_id == "fdx:I-CRS" and item.evidence[0].value > item.evidence[0].baseline


def _craft(ctx: RunContext, rows: list[dict]) -> None:
    ctx.marts.__dict__["product_daily"] = pd.DataFrame(rows)


def test_a_unit_cost_rise_and_a_mix_shift_are_told_apart(costs) -> None:
    snap, alerts, _, _ = costs
    alert = next(a for a in alerts.data["alerts"] if a.type == "food_cost_pct_high" and a.branch_id == "fdx:RUH-01")
    ctx = RunContext(run_id="r", snapshot=snap, outputs={"alerts": alerts})
    start, end = pd.Timestamp(alert.period.start), pd.Timestamp(alert.period.end)
    base = pd.date_range(start - pd.Timedelta(days=28), start - pd.Timedelta(days=1))
    now = pd.date_range(start, end)

    def rows(days, cost_a: float, qty_a: float, qty_b: float) -> list[dict]:
        a = {
            "branch_id": alert.branch_id,
            "product_id": "A",
            "qty": qty_a,
            "net_sales": qty_a * 10.0,
            "cost": qty_a * cost_a,
        }
        b = {
            "branch_id": alert.branch_id,
            "product_id": "B",
            "qty": qty_b,
            "net_sales": qty_b * 10.0,
            "cost": qty_b * 5.0,
        }
        return [{**r, "business_date": d} for d in days for r in (a, b)]

    _craft(ctx, rows(base, 3.0, 10, 10) + rows(now, 5.0, 10, 10))  # A's unit cost 3 -> 5, same quantities
    drivers, _ = rc.RootCauseEngine()._food_cost(ctx, alert)
    cost = next(d for d in drivers if d.driver == "unit_cost_up")
    assert cost.params["product_id"] == "A" and cost.share_pct == pytest.approx(100.0, abs=0.1)
    assert (
        cost.evidence[0].value == 5.0
        and cost.evidence[0].baseline == 3.0
        and not any(d.driver == "mix_shift" for d in drivers)
    )

    _craft(ctx, rows(base, 3.0, 10, 10) + rows(now, 3.0, 10, 30))  # B (costlier) sells 3x: only the mix moves
    drivers, _ = rc.RootCauseEngine()._food_cost(ctx, alert)
    mix = next(d for d in drivers if d.driver == "mix_shift")
    assert mix.params["product_id"] == "B" and mix.share_pct == pytest.approx(100.0, abs=0.1)
    assert not any(d.driver in ("unit_cost_up", "unit_price_down") for d in drivers)


def test_a_declining_product_names_the_price_and_the_substitute(planted) -> None:
    snap, alerts, ctx, _ = planted
    ruh = "fdx:RUH-01"
    start, end = pd.Timestamp("2024-08-02"), pd.Timestamp("2024-08-29")
    base = pd.date_range(start - pd.Timedelta(days=28), start - pd.Timedelta(days=1))
    now = pd.date_range(start, end)
    cats = (
        snap.tables["products"]
        .assign(product_id=lambda d: d["product_id"].astype(str))
        .set_index("product_id")["category"]
    )
    same = [p for p in cats.index[cats == cats["fdx:P1"]] if p != "fdx:P1"]
    assert same, "the mock needs a second product in P1's category"
    other = same[0]

    def rows(days, price: float, qty: float, other_qty: float) -> list[dict]:
        a = {"branch_id": ruh, "product_id": "fdx:P1", "qty": qty, "net_sales": qty * price, "cost": qty * 3}
        o = {"branch_id": ruh, "product_id": other, "qty": other_qty, "net_sales": other_qty * 8, "cost": other_qty * 3}
        return [{**r, "business_date": d} for d in days for r in (a, o)]

    _craft(ctx, rows(base, 10.0, 20, 10) + rows(now, 12.0, 10, 20))
    base_alert = next(a for a in alerts.data["alerts"] if a.type == "sales_drop")
    period = base_alert.period.model_copy(update={"start": start.date(), "end": end.date()})
    alert = base_alert.model_copy(
        update={"type": "product_decline", "branch_id": ruh, "product_id": "fdx:P1", "period": period}
    )
    drivers, not_checked = rc.RootCauseEngine()._product(ctx, alert)
    kinds = {d.driver: d for d in drivers}
    assert kinds["price_change"].params["pct"] == 20.0 and kinds["price_change"].evidence[0].product_id == "fdx:P1"
    assert kinds["substitution"].params["other_id"] == other and "stock_outs" in not_checked
    ctx.marts.__dict__.pop("product_daily", None)


# ---------------------------------------------------------------- forecast drift, switches, isolation
def test_forecast_drift_reads_the_live_bias(planted) -> None:
    snap, alerts, ctx, _ = planted
    summary = pd.DataFrame([{"branch_id": "fdx:RUH-01", "horizon_bucket": "1-7", "segment": "all", "bias_pct": 12.34}])
    forecast = EngineOutput(data={"accuracy": summary})
    ctx2 = RunContext(run_id="r", snapshot=snap, outputs={"alerts": alerts, "forecast": forecast})
    base = next(a for a in alerts.data["alerts"] if a.branch_id == "fdx:RUH-01")
    alert = base.model_copy(update={"type": "forecast_drift", "metric": "relative_mase"})
    drivers, _ = rc.RootCauseEngine()._drift(ctx2, alert)
    over = next(d for d in drivers if d.driver == "forecast_over")
    assert over.params["pct"] == 12.3 and over.evidence[0].source == "forecast-accuracy"
    assert i18n.render(over.text_key, over.params, "ar")


def test_one_alert_failing_never_drops_the_others_and_warnings_name_no_branch(planted, monkeypatch) -> None:
    snap, alerts, ctx, _ = planted
    real = rc.RootCauseEngine._sales
    calls = {"n": 0}

    def flaky(self, c, a):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError(f"boom at {a.branch_id}")
        return real(self, c, a)

    monkeypatch.setattr(rc.RootCauseEngine, "_sales", flaky)
    out = rc.RootCauseEngine().run(RunContext(run_id="r", snapshot=snap, outputs={"alerts": alerts}))
    assert len(out.data["root_causes"]) == len([a for a in alerts.data["alerts"] if a.type.startswith("sales_")]) - 1
    assert out.warnings and not any(b in w for w in out.warnings for b in ("RUH", "JED", "DXB", "boom"))


def test_switch_off_and_an_alert_with_no_baseline(planted, monkeypatch) -> None:
    snap, alerts, ctx, _ = planted
    alert: Alert = next(a for a in alerts.data["alerts"] if a.type == "sales_drop")
    early = alert.model_copy(
        update={"period": alert.period.model_copy(update={"start": snap.window[0], "end": snap.window[0]})}
    )
    drivers, not_checked = rc.RootCauseEngine()._sales(ctx, early)
    assert drivers == [] and not_checked == ["baseline"]  # no earlier days: nothing is invented
    monkeypatch.setattr(rc, "ENABLED", False)
    assert rc.RootCauseEngine().run(ctx).status == "skipped"


def test_a_period_with_ramadan_or_eid_days_says_the_season_first(planted) -> None:
    snap, alerts, ctx, _ = planted
    base = next(a for a in alerts.data["alerts"] if a.type == "sales_drop")
    for context in ("ramadan", "holiday"):
        (driver,) = rc.RootCauseEngine()._season(base.model_copy(update={"calendar_context": context}))
        assert driver.driver == "calendar_season" and driver.text_key.endswith(context)
        assert i18n.render(driver.text_key, driver.params, "en") and i18n.render(driver.text_key, driver.params, "ar")
    assert rc.RootCauseEngine()._season(base.model_copy(update={"calendar_context": None})) == []
    seasonal = alerts.data["alerts"][0].model_copy(update={"calendar_context": "holiday"})
    out = rc.RootCauseEngine().run(RunContext(run_id="r", snapshot=snap, outputs={"alerts": EngineOutput(
        data={"alerts": [seasonal]}, result=alerts.result)}))  # fmt: skip
    assert out.data["root_causes"][0].drivers[0].driver == "calendar_season"


def test_review_fixes_trend_text_gap_cap_and_short_waste_baseline(costs, planted) -> None:
    snap, alerts, ctx, _ = costs
    for lang in ("en", "ar"):  # the trend is a drop: the text says fewer, the number is positive
        assert "-" not in i18n.render("root_cause.driver.branch_trend", {"pct": 15.0}, lang).split("%")[0][-6:]
    waste = next(a for a in alerts.data["alerts"] if a.type == "waste_pct_high" and a.branch_id == "fdx:RUH-01")
    short = waste.model_copy(update={"period": waste.period.model_copy(update={"start": snap.window[0],
                                                                               "end": snap.window[0]})})  # fmt: skip
    assert rc.RootCauseEngine()._waste(ctx, short) == ([], ["baseline"])  # under 14 baseline days: unknown, not zero
    snap2, alerts2, ctx2, _ = planted
    d = ctx2.marts.branch_daily
    gone = d.assign(is_missing_day=d["is_missing_day"] | (d["branch_id"] == "fdx:RUH-01"))
    ctx2.marts.__dict__["branch_daily"] = gone
    try:
        a = next(x for x in alerts2.data["alerts"] if x.branch_id == "fdx:RUH-01")
        (gap,) = rc.RootCauseEngine()._gap(ctx2, a)
    finally:
        ctx2.marts.__dict__["branch_daily"] = d
    assert gap.params["dates"].count("-") <= 5 * 2 + 1 and "(+" in gap.params["dates"] or gap.params["count"] <= 5
