"""SaaS: many tenants, and one tenant with several POS systems in different places.

Isolation tests prove one tenant can never read, write or run on another tenant's data.
Multi-POS tests use the demo-multi-pos tenant (Foodics KSA + Square UAE + Odoo ERP, SAR/AED).
"""

from datetime import date

import pandas as pd
import pytest
from fastapi.testclient import TestClient

import app.main as service
from app.settings import Settings, get_settings
from app.tenancy import TenantBusy, TenantError, check_tenant_id, tenant_run_lock
from clients.dotnet_client import DotNetClient
from connect.signal_store import SignalStore
from contracts.common import Period, Scope
from contracts.signals import Signal
from data.marts import Marts
from data.quality import run_quality
from data.snapshot import TenantMismatch, build_snapshot
from tests.runs_helper import run_and_wait

COFFEE, MULTI = "demo-coffee-chain", "demo-multi-pos"


@pytest.fixture(scope="module")
def multi_snapshot(mock_http):
    return build_snapshot(
        DotNetClient("http://mock", "multi-pos-token", page_size=20000, http=mock_http, tenant_id=MULTI)
    )


@pytest.fixture(scope="module")
def multi(multi_snapshot):
    return Marts(multi_snapshot)


# ---------------------------------------------------------------- isolation
def test_dotnet_rejects_a_token_used_for_another_tenant(mock_http):
    r = mock_http.get("/ai/data/branches", headers={"Authorization": "Bearer multi-pos-token", "X-Tenant-Id": COFFEE})
    assert r.status_code == 403
    assert mock_http.get("/ai/data/branches", headers={"Authorization": "Bearer stolen"}).status_code == 401


def test_each_tenant_only_sees_its_own_data(snapshot, multi_snapshot):
    coffee = set(snapshot.table("branches")["branch_id"])
    other = set(multi_snapshot.table("branches")["branch_id"])
    assert coffee == {"3", "5", "8"} and other == {"fdx:RUH-01", "fdx:JED-02", "sq:DXB-07"}
    assert snapshot.snapshot_id != multi_snapshot.snapshot_id


def test_results_are_stored_per_tenant(mock_http):
    coffee = {"Authorization": "Bearer test-token"}
    mock_http.post("/ai/results/isolation-check", json={"run": {"tenant_id": COFFEE}, "x": 1}, headers=coffee)
    other = mock_http.get("/ai/results/isolation-check", headers={"Authorization": "Bearer multi-pos-token"})
    assert other.json()["items"] == []
    wrong = mock_http.post("/ai/results/isolation-check", json={"run": {"tenant_id": MULTI}}, headers=coffee)
    assert wrong.status_code == 403


def test_snapshot_refuses_data_of_another_tenant(mock_http):
    client = DotNetClient("http://mock", "multi-pos-token", page_size=20000, http=mock_http)  # no tenant header
    with pytest.raises(TenantMismatch):
        build_snapshot(client, expected_tenant=COFFEE)


def test_signal_store_bound_to_one_tenant():
    store = SignalStore(tenant_id=COFFEE)
    other = Signal(
        type="waste_spike",
        engine="t",
        engine_version="0",
        tenant_id=MULTI,
        input_snapshot_id="s",
        scope=Scope(branch_id="fdx:RUH-01"),
        period=Period(start=date(2024, 3, 1), end=date(2024, 3, 2)),
    )
    with pytest.raises(PermissionError):
        store.add([other])
    with pytest.raises(PermissionError):
        store.query(MULTI)


@pytest.mark.parametrize("bad", ["", "../etc", "a/b", "x" * 80, "tenant id"])
def test_unsafe_tenant_ids_are_rejected(bad):
    with pytest.raises(TenantError):
        check_tenant_id(bad)


def test_one_run_per_tenant_at_a_time():
    with tenant_run_lock("t-lock"):
        with pytest.raises(TenantBusy):
            with tenant_run_lock("t-lock"):
                pass
        with tenant_run_lock("another-tenant"):  # other tenants are not blocked
            pass


def test_tool_calls_carry_the_users_tenant():
    from agent.tool_gateway import ToolGateway
    from contracts.tools import ToolCall, UserContext

    class Fake:
        def call_tool(self, method, endpoint, args, user_token, tenant_id=None, timeout=None):
            self.tenant = tenant_id
            return {}

    fake = Fake()
    user = UserContext(
        tenant_id=MULTI,
        user_id="u",
        role="manager",
        branch_ids=["fdx:RUH-01"],
        permissions=["analytics.read"],
        user_token="jwt",
    )
    ToolGateway(fake, user).execute(ToolCall(id="1", name="get_kpis", arguments={"period": "this_month"}))
    assert fake.tenant == MULTI


# ---------------------------------------------------------------- the run API
@pytest.fixture()
def api(tmp_path, mock_http, monkeypatch):
    settings = Settings(cache_dir=str(tmp_path))
    service.app.dependency_overrides[get_settings] = lambda: settings
    monkeypatch.setattr(
        service,
        "tenant_client",
        lambda s, tenant, token=None: DotNetClient(
            "http://mock", token or s.dotnet_service_token, page_size=20000, http=mock_http, tenant_id=tenant
        ),
    )
    yield TestClient(service.app), tmp_path
    service.app.dependency_overrides.clear()


def test_run_api_runs_one_tenant_in_its_own_folder(api):
    client, cache = api
    r, state = run_and_wait(
        client,
        {"X-Internal-Key": "dev-internal-key"},
        {"tenant_id": MULTI, "service_token": "multi-pos-token", "engines": ["metrics"], "publish": False},
    )
    assert r.status_code == 202 and state["status"] == "finished", (r.text, state)
    body = state["result"]
    assert body["tenant_id"] == MULTI and body["status"]["metrics"] == "completed"
    assert any("sq:DXB-07" in w for w in body["quality_warnings"])  # Dubai POS syncs late
    assert (cache / "tenants" / MULTI / "signals.db").exists()
    assert list((cache / "tenants" / MULTI / "snapshots").glob("*/snapshot.json"))
    assert not (cache / "tenants" / COFFEE).exists()


def test_run_api_refuses_a_token_of_another_tenant(api):
    client, _ = api
    r, state = run_and_wait(
        client,
        {"X-Internal-Key": "dev-internal-key"},
        {"tenant_id": COFFEE, "service_token": "multi-pos-token", "publish": False},
    )
    assert r.status_code == 202 and state["status"] == "failed"
    assert state["error"]["code"] == "dotnet_error" and state["error"]["http_status"] == 502
    assert "403" in state["error"]["detail"] and "result" not in state


def test_run_api_requires_a_valid_tenant(api):
    client, _ = api
    h = {"X-Internal-Key": "dev-internal-key"}
    assert client.post("/internal/runs", headers=h, json={"publish": False}).status_code == 422
    assert client.post("/internal/runs", headers=h, json={"tenant_id": "../x"}).status_code == 400


# ---------------------------------------------------------------- one tenant, several POS systems
def test_capabilities_are_per_branch(multi):
    assert multi.branches_with("waste") == ["fdx:JED-02", "fdx:RUH-01"]
    assert multi.branches_with("expenses") == ["fdx:JED-02", "fdx:RUH-01"]
    assert "sales" in multi.branch_capabilities["sq:DXB-07"]


def test_untracked_waste_is_unknown_not_zero(multi):
    d = multi.branch_daily
    dubai = d[d["branch_id"] == "sq:DXB-07"]
    assert dubai["waste_cost"].isna().all() and not dubai["waste_tracked"].any()
    riyadh = d[(d["branch_id"] == "fdx:RUH-01") & ~d["is_missing_day"]]
    assert (riyadh["waste_cost"] > 0).all()


def test_profit_is_unknown_without_an_expenses_source(multi):
    m = multi.branch_month.set_index("branch_id")
    assert pd.isna(m.loc["sq:DXB-07", "operating_profit"])
    assert m.loc["fdx:RUH-01", "operating_profit"] > 0
    assert m.loc["sq:DXB-07", "net_sales"] > 0  # sales are still known


def test_same_product_in_two_pos_systems_is_compared_by_master_id(multi):
    p = multi.product_daily.groupby(["master_product_id", "branch_id"])["qty"].sum().unstack()
    assert {"fdx:RUH-01", "fdx:JED-02", "sq:DXB-07"} <= set(p.loc["latte"].dropna().index)
    assert pd.isna(p.loc["fdx:P3", "sq:DXB-07"])  # Karak tea: Foodics only


def test_late_pos_sync_is_a_missing_day_not_a_sales_drop(multi, multi_snapshot):
    d = multi.branch_daily
    last = d[d["branch_id"] == "sq:DXB-07"].tail(2)
    assert last["is_missing_day"].all() and last["net_sales"].isna().all()
    checks = {c["check"]: c for c in multi_snapshot.quality.checks}
    assert checks["every branch has data up to the same day"]["status"] == "warning"
    assert checks["every branch is covered by a data source"]["status"] == "passed"


def test_colliding_ids_between_pos_systems_block_the_run(multi_snapshot):
    t = {k: v.copy() for k, v in multi_snapshot.tables.items()}
    t["products"].loc[t["products"]["product_id"] == "sq:9001", "product_id"] = "fdx:P1"
    r = run_quality(t, multi_snapshot.capabilities)
    assert not r.passed and any("prefix them with the source" in e for e in r.errors)


def test_mixed_currencies_need_a_reporting_currency(multi_snapshot):
    caps = multi_snapshot.capabilities.model_copy(update={"reporting_currency": None})
    r = run_quality(multi_snapshot.tables, caps)
    assert not r.passed and any("reporting_currency" in e for e in r.errors)


def test_metrics_publish_no_value_for_untracked_data(multi_snapshot):
    from connect.orchestrator import Orchestrator
    from engines.metrics.engine import MetricsEngine

    report = Orchestrator([MetricsEngine()]).run(multi_snapshot)
    rows = report.outputs["metrics"].result["rows"]
    dubai = {r["metric"] for r in rows if r["branch_id"] == "sq:DXB-07" and r["grain"] == "month"}
    assert "net_sales" in dubai and "waste_cost" not in dubai and "operating_profit" not in dubai


def test_weekend_is_per_branch_country(multi):
    """F-06: Riyadh and Jeddah have a Fri-Sat weekend, Dubai Sat-Sun (data/calendar.py)."""
    d = multi.branch_daily.set_index(["branch_id", "business_date"])["is_weekend"]
    fri = next(t for t in multi.dates if t.day_of_week == 4)
    sun = fri + pd.Timedelta(days=2)
    assert d[("fdx:RUH-01", fri)] and not d[("fdx:RUH-01", sun)] and d[("fdx:JED-02", fri)]
    assert not d[("sq:DXB-07", fri)] and d[("sq:DXB-07", sun)]
