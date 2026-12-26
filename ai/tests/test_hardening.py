"""Regression tests for the defects found in the December 2026 audit. Each test failed before its fix."""

from datetime import date

import pandas as pd
import pytest

from agent.tool_gateway import ToolGateway
from app.settings import Settings
from connect.orchestrator import Orchestrator
from connect.signal_store import SignalStore
from contracts.common import Period, Scope
from contracts.signals import Signal
from contracts.tools import ToolCall, UserContext
from data.quality import run_quality
from data.snapshot import load_snapshot, save_snapshot
from engines.base import Engine, EngineOutput


def _sig(snapshot, day: date, engine="anomaly") -> Signal:
    return Signal(
        type="waste_spike",
        engine=engine,
        engine_version="1",
        tenant_id=snapshot.tenant_id,
        input_snapshot_id=snapshot.snapshot_id,
        scope=Scope(branch_id="8"),
        period=Period(start=day, end=day),
    )


# P3/P4 -- a finding the engine no longer reports must disappear
def test_engine_run_replaces_its_stale_signals(snapshot):
    store = SignalStore(tenant_id=snapshot.tenant_id)
    june = date(2023, 6, 10)

    class Anomaly(Engine):
        name, requires = "anomaly", ("sales",)
        found: list = []

        def run(self, ctx):
            return EngineOutput(signals=list(self.found))

    eng = Anomaly()
    eng.found = [_sig(snapshot, june)]
    Orchestrator([eng], store).run(snapshot)
    assert len(store.query(snapshot.tenant_id)) == 1
    eng.found = []  # next night: the problem is fixed
    Orchestrator([eng], store).run(snapshot)
    assert store.query(snapshot.tenant_id) == []


def test_failed_engine_keeps_previous_signals(snapshot):
    store = SignalStore(tenant_id=snapshot.tenant_id)
    store.replace(snapshot.tenant_id, "anomaly", snapshot.window, [_sig(snapshot, date(2023, 6, 10))])

    class Broken(Engine):
        name, requires = "anomaly", ("sales",)

        def run(self, ctx):
            raise RuntimeError("bug")

    Orchestrator([Broken()], store).run(snapshot)
    assert len(store.query(snapshot.tenant_id)) == 1  # a crash must not wipe yesterday's findings


def test_replace_keeps_history_outside_the_window_and_other_engines(snapshot):
    store = SignalStore(tenant_id=snapshot.tenant_id)
    old = _sig(snapshot, date(2022, 6, 1))  # before this snapshot's window
    other = _sig(snapshot, date(2023, 6, 10), engine="inventory")
    store.add([old, other])
    store.replace(snapshot.tenant_id, "anomaly", snapshot.window, [])
    assert {s.signal_id for s in store.query(snapshot.tenant_id)} == {old.signal_id, other.signal_id}


def test_replace_rejects_signals_of_another_engine(snapshot):
    with pytest.raises(ValueError):
        SignalStore().replace(
            snapshot.tenant_id, "anomaly", snapshot.window, [_sig(snapshot, date(2023, 6, 1), engine="forecast")]
        )


# P2 -- a bad value anywhere is a reported data error, never a crash
def test_bad_value_deep_in_the_file_is_reported_not_crashing(snapshot):
    t = {k: v.copy() for k, v in snapshot.tables.items()}
    t["sales-lines"] = t["sales-lines"].astype({"qty": object})
    t["sales-lines"].loc[5000, "qty"] = "two"  # far beyond the 200-row Pydantic sample
    r = run_quality(t, snapshot.capabilities)
    assert not r.passed and any("sales-lines.qty: 1 rows are not float" in e for e in r.errors)


def test_bad_date_and_time_are_reported(snapshot):
    t = {k: v.copy() for k, v in snapshot.tables.items()}
    t["sales-lines"] = t["sales-lines"].astype({"business_date": object, "time": object})
    t["sales-lines"].loc[100000, "business_date"] = "31/02/2023"
    t["sales-lines"].loc[100001, "time"] = "noon"
    errors = " ".join(run_quality(t, snapshot.capabilities).errors)
    assert "business_date" in errors and "sales-lines.time" in errors


# P1 -- the LLM cannot add undeclared arguments (e.g. another tenant or branch filter)
def test_gateway_drops_undeclared_arguments():
    class Fake:
        def call_tool(self, method, endpoint, args, user_token, tenant_id=None, timeout=None):
            self.args = args
            return {}

    fake = Fake()
    user = UserContext(
        tenant_id="t", user_id="u", role="manager", branch_ids=["3"], permissions=["analytics.read"], user_token="jwt"
    )
    ToolGateway(fake, user).execute(
        ToolCall(
            id="1",
            name="get_kpis",
            arguments={"period": "this_month", "tenant": "other", "branch_ids": "8", "sql": "drop table"},
        )
    )
    assert fake.args == {"period": "this_month", "branch_ids": "3"}


# P5 -- production refuses default or weak secrets
def test_prod_refuses_default_internal_key():
    with pytest.raises(ValueError):
        Settings(environment="prod")
    with pytest.raises(ValueError):
        Settings(environment="prod", internal_api_key="short")
    assert Settings(environment="prod", internal_api_key="x" * 40).environment == "prod"


# P6 -- snapshots are Parquet (safe to load, smaller) and old ones are deleted
def test_snapshot_roundtrip_and_retention(snapshot, tmp_path):
    path = save_snapshot(snapshot, tmp_path, keep=2)
    back = load_snapshot(path)
    assert back.snapshot_id == snapshot.snapshot_id and back.tenant_id == snapshot.tenant_id
    assert len(back.table("sales-lines")) == len(snapshot.table("sales-lines"))
    assert back.quality.passed == snapshot.quality.passed
    for i in range(3):  # three more runs, keep only the newest 2
        snapshot.snapshot_id, original = f"snap_test_{i}", snapshot.snapshot_id
        try:
            save_snapshot(snapshot, tmp_path, keep=2)
        finally:
            snapshot.snapshot_id = original
    kept = [d for d in path.parent.iterdir() if d.is_dir()]
    assert len(kept) == 2
    size_mb = sum(f.stat().st_size for f in path.parent.rglob("*") if f.is_file()) / 1e6 / 2
    assert size_mb < 10  # was 22.7 MB per run as pickle


# ---------------------------------------------------------------- ponytail audit, findings 1-4
# 1 -- a bad date from .NET is reported by the quality gate and must not crash the snapshot afterwards
def test_bad_date_from_dotnet_does_not_crash_the_run(mock_http, monkeypatch):
    import mock_dotnet.main as mock
    from clients.dotnet_client import DotNetClient
    from data.snapshot import build_snapshot

    real = mock.load_tables

    def with_bad_date(*args):
        t = {k: v.copy() for k, v in real(*args).items()}
        t["sales-lines"].loc[10, "business_date"] = "31/02/2023"
        return t

    monkeypatch.setattr(mock, "load_tables", with_bad_date)
    snap = build_snapshot(
        DotNetClient("http://mock", "test-token", page_size=20000, http=mock_http, tenant_id="demo-coffee-chain")
    )
    assert not snap.quality.passed and any("business_date" in e for e in snap.quality.errors)
    assert snap.table("sales-lines")["business_date"].isna().sum() == 1  # NaT, engines are skipped


# 2 -- an unknown engine name is a clear 400, not a KeyError / 500
def test_unknown_engine_is_a_request_error(mock_http, monkeypatch, tmp_path):
    from fastapi.testclient import TestClient

    import app.main as service
    from app.settings import get_settings
    from clients.dotnet_client import DotNetClient
    from connect.orchestrator import UnknownEngine
    from engines.registry import all_engines

    with pytest.raises(UnknownEngine, match="forcast"):
        Orchestrator(all_engines()).plan(["forcast"])
    service.app.dependency_overrides[get_settings] = lambda: Settings(cache_dir=str(tmp_path))
    monkeypatch.setattr(
        service,
        "tenant_client",
        lambda s, tenant, token=None: DotNetClient(
            "http://mock", token or s.dotnet_service_token, page_size=20000, http=mock_http, tenant_id=tenant
        ),
    )
    try:
        r = TestClient(service.app).post(
            "/internal/runs",
            headers={"X-Internal-Key": "dev-internal-key"},
            json={"tenant_id": "demo-coffee-chain", "engines": ["forcast"]},
        )
    finally:
        service.app.dependency_overrides.clear()
    assert r.status_code == 400 and "forcast" in r.json()["detail"]


# 3 -- every tool call carries the user's branch scope, also tools without a branch_id argument
def test_branch_ranking_is_scoped_to_the_users_branches():
    class Fake:
        def call_tool(self, method, endpoint, args, user_token, tenant_id=None, timeout=None):
            self.args = args
            return {}

    fake = Fake()
    user = UserContext(
        tenant_id="t", user_id="u", role="manager", branch_ids=["3"], permissions=["analytics.read"], user_token="jwt"
    )
    ToolGateway(fake, user).execute(
        ToolCall(id="1", name="get_branch_ranking", arguments={"metric": "net_sales", "period": "this_month"})
    )
    assert fake.args["branch_ids"] == "3"


# 4 -- a branch that opens later has no invented missing days or zero demand before it opened
def test_branch_opened_later_has_no_rows_before_opening(snapshot):
    import copy

    from data.marts import Marts

    later = copy.copy(snapshot)
    sales = snapshot.tables["sales-lines"]
    later.tables = {
        **snapshot.tables,
        "sales-lines": sales[~((sales.branch_id == "8") & (sales.business_date < "2023-04-01"))],
    }
    m = Marts(later)
    b8 = m.branch_daily[m.branch_daily.branch_id == "8"]
    assert b8.business_date.min() == pd.Timestamp("2023-04-01") and not b8.is_missing_day.any()
    p8 = m.product_daily[m.product_daily.branch_id == "8"]
    assert p8.business_date.min() == pd.Timestamp("2023-04-01")
    b3 = m.branch_daily[m.branch_daily.branch_id == "3"]
    assert b3.business_date.min() == pd.Timestamp("2023-01-01")  # other branches untouched


# Paging: a looping cursor must fail, not hang; skipped/repeated rows must fail, not skew metrics
class _Pages:
    """Fake httpx client that serves a fixed list of page bodies."""

    def __init__(self, *bodies):
        self.bodies = list(bodies)

    def get(self, path, params=None, headers=None):
        import httpx

        return httpx.Response(200, json=self.bodies[params["page"] - 1])


def _client(*bodies):
    from clients.dotnet_client import DotNetClient

    return DotNetClient("http://x", "t", http=_Pages(*bodies))


def test_paging_cursor_that_does_not_advance_fails():
    from clients.dotnet_client import DotNetError

    with pytest.raises(DotNetError, match="bad paging"):
        _client({"items": [{"a": 1}], "total": 9, "next_page": 1}).fetch("sales-lines")


def test_paging_empty_page_with_next_fails():
    from clients.dotnet_client import DotNetError

    with pytest.raises(DotNetError, match="bad paging"):
        _client({"items": [{"a": 1}], "next_page": 2}, {"items": [], "next_page": 3}).fetch("sales-lines")


def test_paging_row_count_must_match_total():
    from clients.dotnet_client import DotNetError

    with pytest.raises(DotNetError, match="total says 3"):
        _client(
            {"items": [{"a": 1}], "total": 3, "next_page": 2}, {"items": [{"a": 2}], "total": 3, "next_page": None}
        ).fetch("sales-lines")
    rows = _client(
        {"items": [{"a": 1}], "total": 2, "next_page": 2}, {"items": [{"a": 2}], "total": 2, "next_page": None}
    ).fetch("sales-lines")
    assert rows == [{"a": 1}, {"a": 2}]


# Agent: an LLM that keeps calling tools must stop at the limit with a clear message
def test_agent_stops_at_tool_call_limit():
    from agent.loop import MAX_TOOL_ROUNDS, Agent
    from clients.llm_client import LLMReply, ScriptedLLM
    from contracts.tools import ChatRequest
    from tests.test_agent import FakeDotNet, user

    call = ToolCall(id="c", name="get_kpis", arguments={"period": "this_month"})
    llm = ScriptedLLM([LLMReply(tool_calls=[call])] * (MAX_TOOL_ROUNDS + 5))
    fake = FakeDotNet()
    resp = Agent(llm, fake).chat(ChatRequest(conversation_id="x", message="loop", user=user()))
    assert "tool-call limit" in resp.text
    # the same call each round: the LLM is asked MAX_TOOL_ROUNDS times, .NET only once (reused, G13)
    assert len(llm.seen) == MAX_TOOL_ROUNDS and len(fake.calls) == 1
