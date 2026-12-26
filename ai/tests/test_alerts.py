"""Alerts engine (C-040). SYNTHETIC data (the multi-POS mock with planted events): checks the mechanics only."""

from __future__ import annotations

from datetime import date, timedelta

import pandas as pd
import pytest

from connect import i18n
from connect.orchestrator import Orchestrator
from contracts.common import Period, Scope
from contracts.data import Capabilities
from contracts.results import AlertsResult
from contracts.signals import Signal
from data.quality import run_quality
from data.snapshot import Snapshot
from engines.alerts import engine as al
from engines.anomaly.engine import AnomalyEngine
from engines.anomaly import engine as anomaly_engine
from engines.base import EngineOutput, RunContext
from engines.metrics.engine import MetricsEngine
from mock_dotnet import multi_pos
from tests.test_anomaly import _snapshot as planted_snapshot


def _snap(thresholds: list[dict] | None = None, days: int = 26 * 7, drop_cost: str | None = None) -> Snapshot:
    tables = {k: v.copy() for k, v in multi_pos.load_tables(days).items()}
    caps = multi_pos.capabilities(days)
    if thresholds is None:
        tables.pop("alert-thresholds")
        caps["available"] = [c for c in caps["available"] if c != "alert_thresholds"]
    else:
        tables["alert-thresholds"] = pd.DataFrame(thresholds)
    if drop_cost:
        p = tables["products"]
        p.loc[p["product_id"] == drop_cost, "unit_cost"] = None
    c = Capabilities(**caps)
    return Snapshot(snapshot_id="s", capabilities=c, tables=tables, quality=run_quality(tables, c))


def _run(snap: Snapshot, outputs: dict | None = None) -> EngineOutput:
    return al.AlertsEngine().run(RunContext(run_id="r", snapshot=snap, outputs=outputs or {}))


def _sig(kind: str, engine: str, **kw) -> Signal:
    base = dict(type=kind, engine=engine, engine_version="9", tenant_id="demo-multi-pos",
                scope=Scope(branch_id="fdx:RUH-01"), period=Period(start=date(2024, 6, 1), end=date(2024, 6, 28)),
                input_snapshot_id="s")  # fmt: skip
    return Signal(**{**base, **kw})


# ---------------------------------------------------------------- thresholds
def test_thresholds_branch_row_over_tenant_row_over_default() -> None:
    th = al.Thresholds(pd.DataFrame([
        {"alert_type": "sales_drop", "branch_id": None, "threshold": -10.0, "enabled": True},
        {"alert_type": "sales_drop", "branch_id": "B", "threshold": -25.0, "enabled": True},
        {"alert_type": "waste_pct_high", "branch_id": "B", "threshold": 9.0, "enabled": False},
        {"alert_type": "sales_spike", "branch_id": float("nan"), "threshold": 40.0, "enabled": None},
    ]))  # fmt: skip
    assert th.get("sales_drop", "A") == (-10.0, "below", "tenant")
    assert th.get("sales_drop", "B") == (-25.0, "below", "tenant")
    assert th.get("waste_pct_high", "B") is None  # switched off for B
    assert th.get("waste_pct_high", "A") == (5.0, "above", "default")
    assert th.get("sales_spike", "A") == (40.0, "above", "tenant")  # NaN branch = tenant-wide, None enabled = on
    assert al.Thresholds(None).get("food_cost_pct_high", "A") == (35.0, "above", "default")


def test_passes_and_severity() -> None:
    assert al.passes(-20, -15, "below") and not al.passes(-10, -15, "below")
    assert al.passes(36, 35, "above") and not al.passes(30, 35, "above")
    assert al.severity(-22.5, -15) == "high" and al.severity(-20, -15) == "medium"
    assert al.severity(-16, -15, signal_high=True) == "high"
    assert al.severity(52.5, 35) == "high" and al.severity(40, 35) == "medium"
    assert al.severity(0.3, 0.8) == "high"  # far below a positive level is high too


def test_bad_threshold_rows_fall_back_to_defaults_with_a_warning() -> None:
    th = al.Thresholds(pd.DataFrame([
        {"alert_type": "sales_drop", "branch_id": None, "threshold": 15.0},  # wrong sign: drops are negative
        {"alert_type": "food_cost_pct_high", "branch_id": None, "threshold": -5.0},
        {"alert_type": "waste_pct_high", "branch_id": None, "threshold": None},
        {"alert_type": "sales_spike", "branch_id": None, "threshold": "abc"},
        {"alert_type": "nonsense", "branch_id": None, "threshold": 3.0},
    ]))  # fmt: skip
    assert th.rows == {} and th.warnings == ["alerts: 5 threshold rows left out (unknown type, empty or wrong sign)"]
    assert th.get("sales_drop", "A") == (-15.0, "below", "default")


def test_a_bad_threshold_row_never_blocks_the_engines() -> None:
    snap = _snap([{"alert_type": "sales_drop", "branch_id": None, "threshold": None}], days=30)
    assert snap.quality.passed and any("a setting" in w for w in snap.quality.warnings)


# ---------------------------------------------------------------- sales alerts from the anomaly engine
@pytest.fixture(scope="module")
def planted():
    # recent events: only those ending in a branch's last RECENT_DAYS final days are current alerts
    recent = [("fdx:RUH-01", "2024-08-24", 2, 0.35), ("fdx:JED-02", "2024-08-26", 1, 2.5),
              ("sq:DXB-07", "2024-08-25", 1, 0.3), ("fdx:RUH-01", "2024-07-10", 1, 2.2)]  # fmt: skip
    snap = planted_snapshot(recent)
    anomaly = AnomalyEngine().run(RunContext(run_id="r", snapshot=snap, outputs={}))
    return snap, anomaly, _run(snap, {"anomaly": anomaly})


def test_sales_alerts_carry_value_threshold_impact_and_provenance(planted) -> None:
    snap, anomaly, out = planted
    res = AlertsResult.model_validate(out.result)
    sales = [a for a in res.items if a.type in ("sales_drop", "sales_spike")]
    assert sales, "planted events must raise sales alerts"
    by_id = {s.signal_id: s for s in anomaly.signals}
    for a in sales:
        sig = by_id[a.provenance.signal_ids[0]]
        assert a.value == round(sig.details["pct_vs_expected"], 2)
        assert a.impact_estimate == round(sig.observed - sig.expected, 2)
        assert a.impact_basis == ("lost_sales_vs_expected" if a.type == "sales_drop" else "extra_sales_vs_expected")
        # the mock serves the tenant's sales_drop rows; no sales_spike row, so the default applies
        assert a.provenance.threshold_source == ("tenant" if a.type == "sales_drop" else "default")
        assert a.provenance.engine == "anomaly" and a.provenance.input_snapshot_id == snap.snapshot_id
        assert a.notify == (a.severity == "high")
        if a.type == "sales_drop":
            assert a.threshold == (-20.0 if a.branch_id == "sq:DXB-07" else -15.0)  # Dubai's own row
            assert a.value <= a.threshold
    assert res.currency == "SAR" and res.impact_label == "estimate" and res.data_origin == "demo"
    assert res.summary.total == len(res.items)
    assert sum(res.summary.by_severity.values()) == len(res.items)
    assert res.summary.notify == sum(a.notify for a in res.items)


def test_alert_ids_are_deterministic(planted) -> None:
    snap, anomaly, out = planted
    again = _run(snap, {"anomaly": anomaly})
    assert [a["alert_id"] for a in again.result["items"]] == [a["alert_id"] for a in out.result["items"]]


def test_tenant_can_switch_a_type_off() -> None:
    snap = planted_snapshot()
    snap.tables["alert-thresholds"] = pd.DataFrame(
        [
            {"alert_type": t, "branch_id": None, "threshold": spec.default, "enabled": False}
            for t, spec in al.TYPES.items()
            if spec.default is not None
        ]
    )
    anomaly = AnomalyEngine().run(RunContext(run_id="r", snapshot=snap, outputs={}))
    assert anomaly.signals
    assert _run(snap, {"anomaly": anomaly}).result["items"] == []


def test_every_alert_renders_in_both_languages(planted) -> None:
    for a in planted[2].result["items"]:
        for lang in ("en", "ar"):
            assert i18n.render(a["reason_key"], a["params"], lang)


# ---------------------------------------------------------------- KPI thresholds
def test_food_cost_and_waste_alerts_count_cost_above_threshold() -> None:
    snap = _snap([{"alert_type": "food_cost_pct_high", "branch_id": None, "threshold": 1.0},
                  {"alert_type": "waste_pct_high", "branch_id": None, "threshold": 0.01}])  # fmt: skip
    out = _run(snap)
    items = AlertsResult.model_validate(out.result).items
    food = {a.branch_id: a for a in items if a.type == "food_cost_pct_high"}
    waste = {a.branch_id: a for a in items if a.type == "waste_pct_high"}
    assert set(food) == {"fdx:RUH-01", "fdx:JED-02", "sq:DXB-07"}
    assert "sq:DXB-07" not in waste and waste  # Square tracks no waste: unknown, never an alert
    for a in food.values():
        cost, sales = a.params["cost"], a.params["net_sales"]
        assert a.value == pytest.approx(cost / sales * 100, abs=0.01)
        assert a.impact_estimate == pytest.approx((cost / sales * 100 - 1.0) / 100 * sales, abs=0.05)
        assert a.impact_basis == "cost_above_threshold" and a.provenance.engine == "alerts"
        assert (a.period.end - a.period.start).days == al.KPI_DAYS - 1
    assert [w for w in out.warnings if "no result" not in w] == []  # sources did not run here


def test_no_cost_alert_on_an_unknown_cost_and_defaults_are_said() -> None:
    snap = _snap(None, drop_cost="fdx:P1")  # a best seller without a cost: coverage < 95% at the Foodics branches
    out = _run(snap)
    assert not [a for a in out.result["items"] if a["type"] == "food_cost_pct_high" and a["branch_id"] != "sq:DXB-07"]
    assert any("default thresholds" in w for w in out.warnings)
    assert out.result["run"]["warnings"] == out.warnings


def test_kpi_window_needs_enough_trading_days() -> None:
    snap = _snap([{"alert_type": "food_cost_pct_high", "branch_id": None, "threshold": 0.01}], days=4)
    assert not [a for a in _run(snap).result["items"] if a["type"] == "food_cost_pct_high"]


# ---------------------------------------------------------------- products and forecast drift
def test_product_decline_impact_is_missing_units_times_price() -> None:
    snap = _snap(None, days=60)
    w = Period(start=date(2024, 1, 2), end=date(2024, 2, 29))
    details = {"pct_change": -40.0, "window_days": 28, "net_sales_now": 600.0, "net_sales_before": 0.0}
    sig = _sig("product_decline", "product_performance", scope=Scope(branch_id="fdx:RUH-01", product_id="fdx:P1"),
               period=w, observed=60.0, expected=100.0, details=details)  # fmt: skip
    weak = _sig("product_decline", "product_performance", scope=Scope(branch_id="fdx:RUH-01", product_id="fdx:P2"),
                period=w, observed=80.0, expected=100.0, details={"pct_change": -20.0})  # fmt: skip
    items = _run(snap, {"product_performance": EngineOutput(signals=[sig, weak])}).result["items"]
    prod = [a for a in items if a["type"] == "product_decline"]
    assert len(prod) == 1  # -20% does not pass the default -30%
    assert prod[0]["product_id"] == "fdx:P1" and prod[0]["severity"] == "medium"
    assert prod[0]["impact_estimate"] == pytest.approx(-40 * 10.0)  # 600 / 60 units = 10 per unit
    assert prod[0]["impact_basis"] == "lost_sales_units_x_price"


def test_unit_price_falls_back_to_the_earlier_window_and_unknown() -> None:
    assert al.AlertsEngine.unit_price({"net_sales_now": 50.0}, 5.0) == 10.0
    assert al.AlertsEngine.unit_price({"net_sales_now": 0.0, "net_sales_before": 20.0, "qty_before": 4.0}, 0.0) == 5.0
    assert al.AlertsEngine.unit_price({}, 0.0) is None


def test_product_decline_without_a_price_has_no_impact() -> None:
    sig = _sig("product_decline", "product_performance", scope=Scope(branch_id="fdx:RUH-01", product_id="fdx:P1"),
               observed=0.0, expected=100.0, details={"pct_change": -100.0})  # fmt: skip
    a = next(a for a in _run(_snap(None, days=30), {"product_performance": EngineOutput(signals=[sig])}).result["items"]
             if a["type"] == "product_decline")  # fmt: skip
    assert a["impact_estimate"] is None and a["impact_basis"] is None


def test_forecast_drift_alert_has_no_impact_and_the_engine_threshold() -> None:
    snap = _snap(None, days=30)
    drift = [
        _sig("forecast_drift", "forecast", metric="relative_mase", observed=1.6, expected=1.0),
        _sig("forecast_drift", "forecast", metric="interval_coverage", observed=0.95, expected=0.8,
             scope=Scope(branch_id="fdx:JED-02")),
        _sig("forecast_drift", "forecast", metric="interval_coverage", observed=None, expected=0.8),
    ]  # fmt: skip
    items = [a for a in _run(snap, {"forecast": EngineOutput(signals=drift)}).result["items"]
             if a["type"] == "forecast_drift"]  # fmt: skip
    assert len(items) == 2
    mase = next(a for a in items if a["metric"] == "relative_mase")
    assert mase["impact_estimate"] is None and mase["impact_basis"] is None and mase["severity"] == "high"
    assert mase["provenance"]["threshold_source"] == "engine" and mase["comparison"] == "above"
    cov = next(a for a in items if a["metric"] == "interval_coverage")
    assert cov["comparison"] == "above" and cov["unit"] == "ratio"


def test_switch_off(monkeypatch) -> None:
    monkeypatch.setattr(al, "ENABLED", False)
    assert _run(_snap(None, days=30)).status == "skipped"


# ---------------------------------------------------------------- through the orchestrator
class _Publisher:
    def __init__(self) -> None:
        self.posted: list[tuple[str, dict]] = []

    def post_result(self, kind: str, payload: dict) -> None:
        self.posted.append((kind, payload))


def test_orchestrator_publishes_one_alerts_result() -> None:
    pub = _Publisher()
    snap = _snap([{"alert_type": "food_cost_pct_high", "branch_id": None, "threshold": 1.0}], days=60)
    report = Orchestrator([MetricsEngine(), AnomalyEngine(), al.AlertsEngine()], publisher=pub).run(  # type: ignore[arg-type]
        snap, publish=True
    )
    assert report.status["alerts"] == "completed"
    kinds = [k for k, _ in pub.posted]
    assert kinds.count("alerts") == 1
    AlertsResult.model_validate(dict(pub.posted)["alerts"])


# ---------------------------------------- screen fields and the calendar (Ramadan 1445: 11 Mar - 9 Apr 2024)
def test_screen_fields_title_category_sources_and_severity_labels() -> None:
    snap = _snap([{"alert_type": "food_cost_pct_high", "branch_id": None, "threshold": 1.0}], days=60)
    items = AlertsResult.model_validate(_run(snap).result).items
    a = next(a for a in items if a.branch_id == "fdx:RUH-01")
    assert a.category == "food_cost" and a.title_key == "alert.title.food_cost_pct_high"
    assert a.provenance.data_sources and all(isinstance(n, str) for n in a.provenance.data_sources)
    for lang in ("en", "ar"):
        assert i18n.render(a.title_key, {}, lang)
        assert i18n.render(f"alert.severity.{a.severity}", {}, lang)


def test_kpi_window_over_eid_says_holiday() -> None:
    snap = _snap([{"alert_type": "food_cost_pct_high", "branch_id": None, "threshold": 1.0}], days=45)  # to 14 Apr
    items = [a for a in _run(snap).result["items"] if a["branch_id"] == "fdx:RUH-01"]
    assert items and items[0]["calendar_context"] == "holiday"


def test_product_decline_across_ramadan_start_is_medium_off_the_bell_and_says_so() -> None:
    snap = _snap(None, days=60)
    scope = Scope(branch_id="fdx:RUH-01", product_id="fdx:P1")
    shifted = _sig("product_decline", "product_performance", scope=scope, severity="high", observed=40.0,
                   expected=100.0, period=Period(start=date(2024, 3, 12), end=date(2024, 4, 8)),
                   details={"pct_change": -60.0, "window_days": 28, "ramadan_shift": "into"})  # fmt: skip
    out = _run(snap, {"product_performance": EngineOutput(signals=[shifted])})
    a = next(a for a in out.result["items"] if a["type"] == "product_decline")
    assert a["severity"] == "medium" and a["notify"] is False and a["calendar_context"] == "ramadan"
    assert a["reason_key"] == "alert.reason.product_decline_ramadan"
    assert "Ramadan" in i18n.render(a["reason_key"], a["params"], "en")
    assert i18n.render(a["reason_key"], a["params"], "ar")
    # after Eid: the earlier window was Ramadan, the last not; the period itself holds no Ramadan day
    after = shifted.model_copy(update={"period": Period(start=date(2024, 4, 20), end=date(2024, 4, 29)),
                                       "details": {**shifted.details, "ramadan_shift": "out_of"}})  # fmt: skip
    c = next(a for a in _run(snap, {"product_performance": EngineOutput(signals=[after])}).result["items"]
             if a["type"] == "product_decline")  # fmt: skip
    assert c["severity"] == "medium" and c["reason_key"] == "alert.reason.product_decline_after_ramadan"
    assert c["calendar_context"] is None and "end of the Ramadan" in i18n.render(c["reason_key"], c["params"], "en")
    # both windows after Ramadan: the ordinary rule (a -60% decline is high)
    plain = _sig("product_decline", "product_performance", scope=scope, observed=40.0, expected=100.0,
                 period=Period(start=date(2024, 4, 22), end=date(2024, 4, 29)),
                 details={"pct_change": -60.0, "window_days": 8})  # fmt: skip
    b = next(a for a in _run(snap, {"product_performance": EngineOutput(signals=[plain])}).result["items"]
             if a["type"] == "product_decline")  # fmt: skip
    assert b["severity"] == "high" and b["notify"] and b["reason_key"] == "alert.reason.product_decline"


def test_a_broken_calendar_is_a_warning(monkeypatch) -> None:
    def boom(*_a, **_k):
        raise ValueError("bad table")

    monkeypatch.setattr(anomaly_engine, "calendar_info", boom)
    snap = _snap([{"alert_type": "food_cost_pct_high", "branch_id": None, "threshold": 1.0}], days=30)
    out = _run(snap)
    assert out.result["items"] and all(a["calendar_context"] is None for a in out.result["items"])
    assert any("no calendar" in w for w in out.warnings)


def test_alert_ids_differ_across_tenants_and_metrics_and_hold_on_sliding_windows() -> None:
    a = al.alert_id("t1", "sales_drop", "B", None, "net_sales", "2024-01-01")
    assert a != al.alert_id("t2", "sales_drop", "B", None, "net_sales", "2024-01-01")
    assert a != al.alert_id("t1", "sales_drop", "B", None, "net_sales", "2024-01-02")  # a new event
    d = al.alert_id("t1", "forecast_drift", "B", None, "relative_mase", "2024-01-01")
    assert d != al.alert_id("t1", "forecast_drift", "B", None, "interval_coverage", "2024-01-01")
    assert d == al.alert_id("t1", "forecast_drift", "B", None, "relative_mase", "2024-01-02")  # same condition
    k = al.alert_id("t1", "food_cost_pct_high", "B", None, "food_cost_pct", "2024-01-01")
    assert k == al.alert_id("t1", "food_cost_pct_high", "B", None, "food_cost_pct", "2024-01-02")


def test_a_source_that_gave_no_result_keeps_its_types_out_of_the_replacement() -> None:
    snap = _snap(None, days=30)
    done = EngineOutput(status="completed")
    out = _run(snap, {"metrics": done, "anomaly": EngineOutput(status="failed"),
                      "product_performance": EngineOutput(status="skipped"), "forecast": done})  # fmt: skip
    assert out.result["types_evaluated"] == ["food_cost_pct_high", "waste_pct_high"]  # drift: accuracy not scored
    assert any("no result from anomaly" in w for w in out.warnings)
    scored = EngineOutput(status="completed", data={"accuracy": {}})
    all_done = {"metrics": done, "anomaly": done, "product_performance": done, "forecast": scored}
    assert set(_run(snap, all_done).result["types_evaluated"]) == set(al.TYPES)
    # nothing ran: the sales, product and drift types keep their stored alerts; the cost types read the marts (C-055)
    assert _run(snap).result["types_evaluated"] == ["food_cost_pct_high", "waste_pct_high"]


def test_a_row_that_only_switches_a_type_off_needs_no_threshold() -> None:
    th = al.Thresholds(pd.DataFrame([
        {"alert_type": "waste_pct_high", "branch_id": "B", "threshold": None, "enabled": False},
        {"alert_type": "sales_drop", "branch_id": None, "threshold": 15.0, "enabled": False},  # wrong sign, off
    ]))  # fmt: skip
    assert th.get("waste_pct_high", "B") is None and th.get("sales_drop", "A") is None and not th.warnings
    text = al.Thresholds(pd.DataFrame([
        {"alert_type": "waste_pct_high", "branch_id": None, "threshold": 4.0, "enabled": "false"},
        {"alert_type": "sales_drop", "branch_id": None, "threshold": float("-inf"), "enabled": "true"},
    ]))  # fmt: skip
    assert text.get("waste_pct_high", "A") is None  # the string "false" switches it off
    assert text.get("sales_drop", "A") == (-15.0, "below", "default") and text.warnings  # infinite: left out


def test_engine_types_match_the_contract() -> None:
    from contracts.results import ALERT_CATEGORIES, ALERT_TYPES

    assert set(al.TYPES) == set(ALERT_TYPES)
    assert {s.category for s in al.TYPES.values()} == set(ALERT_CATEGORIES)


def test_a_broken_thresholds_endpoint_never_stops_the_snapshot() -> None:
    from data.snapshot import build_snapshot

    tables = multi_pos.load_tables()

    class Client:
        tenant_id = "demo-multi-pos"

        def capabilities(self) -> Capabilities:
            return Capabilities(**multi_pos.capabilities())

        def fetch_df(self, name: str) -> pd.DataFrame:
            if name == "alert-thresholds":
                raise RuntimeError("404")
            return tables[name].copy()

    snap = build_snapshot(Client(), ["branches", "products", "sales-lines", "alert-thresholds"])  # type: ignore[arg-type]
    assert "alert-thresholds" not in snap.tables and "sales-lines" in snap.tables
    assert any("alert-thresholds: not read" in w for w in snap.quality.warnings)


def test_the_mock_trims_an_alerts_document_to_the_asked_branch(monkeypatch) -> None:
    from mock_dotnet import main as mock

    items = [{"branch_id": "A", "severity": "high", "type": "sales_drop", "notify": True},
             {"branch_id": "B", "severity": "medium", "type": "waste_pct_high", "notify": False}]  # fmt: skip
    monkeypatch.setattr(mock, "_RESULTS", {("t", "alerts"): [{"items": items, "summary": {"total": 2}}]})
    (doc,) = mock.get_results("alerts", tenant="t", branch_id="A")["items"]
    assert [a["branch_id"] for a in doc["items"]] == ["A"]
    assert doc["summary"] == {"total": 1, "notify": 1, "by_severity": {"high": 1}, "by_type": {"sales_drop": 1},
                              "by_branch": {"A": 1}, "monitoring_unavailable": 0}  # fmt: skip
    (empty,) = mock.get_results("alerts", tenant="t", branch_id="C")["items"]  # the document, with no item
    assert empty["items"] == [] and empty["summary"]["total"] == 0


def test_the_mock_never_hides_a_newer_alerts_document_without_the_branch(monkeypatch) -> None:
    """Review finding: run 2 has no alert for A; ?branch_id=A must still return run 2 (empty), not only run 1."""
    from mock_dotnet import main as mock

    one = {"run": {"run_id": "1"}, "items": [{"branch_id": "A", "severity": "high", "type": "sales_drop",
                                               "notify": True}]}  # fmt: skip
    two = {"run": {"run_id": "2"}, "items": [{"branch_id": "B", "severity": "high", "type": "sales_drop",
                                               "notify": True}]}  # fmt: skip
    monkeypatch.setattr(mock, "_RESULTS", {("t", "alerts"): [one, two]})
    docs = mock.get_results("alerts", tenant="t", branch_id="A")["items"]
    assert [d["run"]["run_id"] for d in docs] == ["1", "2"] and docs[-1]["items"] == []


def _client(thresholds: pd.DataFrame):
    tables = multi_pos.load_tables()

    class Client:
        tenant_id = "demo-multi-pos"

        def capabilities(self) -> Capabilities:
            return Capabilities(**multi_pos.capabilities())

        def fetch_df(self, name: str) -> pd.DataFrame:
            return thresholds.copy() if name == "alert-thresholds" else tables[name].copy()

    return Client()


def test_threshold_rows_without_a_branch_column_never_crash_the_gate() -> None:
    """Review finding: .NET leaving the optional branch_id out of every row raised KeyError in the duplicate check."""
    from data.snapshot import build_snapshot

    rows = pd.DataFrame([{"alert_type": "sales_drop", "threshold": -20}])
    snap = build_snapshot(_client(rows), ["branches", "products", "sales-lines", "alert-thresholds"])  # type: ignore[arg-type]
    assert snap.quality.passed
    assert al.Thresholds(snap.tables["alert-thresholds"]).get("sales_drop", "X") == (-20.0, "below", "tenant")


def test_a_malformed_threshold_value_never_stops_the_snapshot_being_saved(tmp_path) -> None:
    """Review finding: a text threshold or enabled value made Parquet refuse the table, so the run failed."""
    from data.snapshot import build_snapshot, save_snapshot

    rows = pd.DataFrame([{"alert_type": "sales_drop", "branch_id": None, "threshold": -20, "enabled": True},
                         {"alert_type": "sales_spike", "branch_id": "B7", "threshold": "abc", "enabled": "false"},
                         {"alert_type": "waste_pct_high", "threshold": 6, "enabled": "no"}])  # fmt: skip
    snap = build_snapshot(_client(rows), ["branches", "products", "sales-lines", "alert-thresholds"])  # type: ignore[arg-type]
    assert save_snapshot(snap, tmp_path).exists()
    th = al.Thresholds(snap.tables["alert-thresholds"])
    assert th.get("sales_drop", "X") == (-20.0, "below", "tenant")
    assert th.get("sales_spike", "B7") is None  # "false": switched off for B7, no threshold needed
    assert th.get("waste_pct_high", "X") is None  # "no" is off, not a truthy string


def test_old_sales_events_are_history_not_current_alerts() -> None:
    """Review finding: every event of the last 91 days rang the bell on a tenant's first run."""
    snap = _snap()
    end = pd.Timestamp(RunContext(run_id="r", snapshot=snap, outputs={}).marts.complete_until["fdx:RUH-01"])

    def sig(days_back: int) -> Signal:
        last = (end - pd.Timedelta(days=days_back)).date()
        return _sig("unusual_day", "anomaly", scope=Scope(branch_id="fdx:RUH-01"), period=Period(start=last, end=last),
                    observed=500.0, expected=1000.0, severity="high",
                    details={"direction": "drop", "pct_vs_expected": -50.0, "days": 1})  # fmt: skip

    anomaly = EngineOutput(signals=[sig(0), sig(6), sig(30)])
    out = _run(snap, {"anomaly": anomaly})
    ends = sorted(a["period"]["end"] for a in out.result["items"] if a["type"] == "sales_drop")
    assert ends == [(end - pd.Timedelta(days=6)).date().isoformat(), end.date().isoformat()]


@pytest.mark.parametrize("year", [2027, 2030])  # any year: the days come from the calendar tables, no date in code
def test_ramadan_and_eid_days_of_any_year_are_normal_trade_not_anomalies(year: int) -> None:
    from data import occasions as occ
    from engines.anomaly.engine import calendar_info

    as_of = date(year - 1, 12, 1)
    frame = occ.occasion_frame(date(year, 1, 1), date(year, 12, 31), "SA", as_of)
    spans = {s.key: s for s in occ.spans(frame)}
    skip, ramadan = calendar_info(date(year, 1, 1), date(year, 12, 31), "SA", as_of)
    assert pd.Timestamp(spans["eid_fitr"].start) in skip and pd.Timestamp(spans["eid_adha"].start) in skip
    assert pd.Timestamp(spans["ramadan"].start) in ramadan and pd.Timestamp(spans["ramadan_last_10"].end) in ramadan
    assert pd.Timestamp(spans["ramadan"].start + timedelta(days=5)) not in skip  # an ordinary Ramadan day is scored
