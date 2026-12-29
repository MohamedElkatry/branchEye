"""G2: tool RESULTS are checked against the user's tenant and branches in code (second layer after .NET, C-034).

Reproduces the Phase 0 finding (docs/review/evidence/assistant-phase-0/scope.txt): the mock's C-006 read returns
whole payloads, so a branch-3 user received branches 5 and 8 and every stored run.
"""

from typing import Any

import pytest
from fastapi.testclient import TestClient

from agent.errors import ErrorCode
from agent.tool_gateway import ToolGateway
from clients.dotnet_client import DotNetClient
from contracts.tools import ToolCall, UserContext
from mock_dotnet.main import _RESULTS, app

TENANT = "demo-coffee-chain"
SERVICE = {"Authorization": "Bearer dev-service-token", "X-Tenant-Id": TENANT}


def forecast(day: str, branches: list[str], tenant: str = TENANT) -> dict[str, Any]:
    points = [
        {
            "branch_id": b,
            "date": f"2026-12-{23 + h % 7:02d}",
            "horizon_days": h,
            "target": "net_sales",
            "point": 1000.0 * int(b) + h + int(day),
            "method": "model",
        }
        for b in branches
        for h in range(1, 15)
    ]
    return {
        "run": {"tenant_id": tenant, "created_at": f"2026-12-{day}T02:00:00+00:00"},
        "target": "net_sales",
        "currency": "SAR",
        "horizon_days": 14,
        "branches": [{"branch_id": b, "status": "forecast"} for b in branches],
        "points": points,
    }


@pytest.fixture()
def gateway():
    _RESULTS.pop((TENANT, "forecasts"), None)
    tc = TestClient(app)
    for day in ("20", "21"):
        assert tc.post("/ai/results/forecasts", json=forecast(day, ["3", "5", "8"]), headers=SERVICE).is_success
    client = DotNetClient(base_url="http://testserver", service_token="unused", tenant_id=TENANT, http=tc)
    scoped = UserContext(
        tenant_id=TENANT,
        user_id="u3",
        role="branch_manager",
        branch_ids=["3"],
        permissions=["forecast.read", "alerts.read"],
        user_token="dev-service-token",
    )
    yield ToolGateway(client, scoped)
    _RESULTS.pop((TENANT, "forecasts"), None)


@pytest.mark.parametrize("args", [{}, {"branch_id": "3", "horizon_days": 7}])
def test_forecast_holds_only_the_users_branches_and_the_latest_run(gateway, args):
    out = gateway.execute_detailed(ToolCall(id="f", name="get_forecast", arguments=args))
    assert out.result.ok, out.code
    points = out.result.data["points"]
    assert {p["branch_id"] for p in points} == {"3"}
    assert out.result.data["issued_at"].startswith("2026-12-21")  # the newest run only
    assert {p["point"] for p in points} == {3000.0 + h + 21 for h in range(1, args.get("horizon_days", 14) + 1)}
    assert out.scope_dropped > 0  # the other branches' rows were present and removed (logged for C-034)


def test_any_other_tool_with_an_out_of_scope_row_is_refused():
    class Leaky:
        def call_tool(self, method, endpoint, args, user_token, tenant_id=None, timeout=None):
            return {"alerts": [{"branch_id": "3", "value": 1.0}, {"branch_id": "8", "value": 2.0}]}

    u = UserContext(
        tenant_id="t", user_id="u", role="r", branch_ids=["3"], permissions=["alerts.read"], user_token="jwt"
    )
    out = ToolGateway(Leaky(), u).execute_detailed(ToolCall(id="a", name="get_alerts", arguments={}))
    assert not out.result.ok and out.code == ErrorCode.SCOPE_VIOLATION and out.result.data is None


def test_a_result_of_another_tenant_is_refused():
    class OtherTenant:
        def call_tool(self, method, endpoint, args, user_token, tenant_id=None, timeout=None):
            return {"run": {"tenant_id": "competitor"}, "alerts": [{"branch_id": "3"}]}

    u = UserContext(
        tenant_id="t", user_id="u", role="r", branch_ids=["3"], permissions=["alerts.read"], user_token="jwt"
    )
    out = ToolGateway(OtherTenant(), u).execute_detailed(ToolCall(id="a", name="get_alerts", arguments={}))
    assert not out.result.ok and out.code == ErrorCode.SCOPE_VIOLATION


def insight(branch, title, period_end):
    return {
        "insight_id": f"ins-{title}",
        "kind": "risk",
        "title_key": title,
        "params": {"branch_id": branch} if branch else {},
        "scope": {"branch_id": branch},
        "period": {"start": "2026-12-01", "end": period_end},
        "signal_ids": ["sig_1"],
        "confidence": 0.9,
    }


def test_insights_keep_the_latest_run_and_only_the_users_branches():
    old = {"run_id": "r1", "items": [insight("3", "insight.old", "2026-12-13")]}
    new = {
        "run_id": "r2",
        "items": [
            insight("3", "insight.mine", "2026-12-20"),
            insight("8", "insight.theirs", "2026-12-20"),
            insight(None, "insight.tenant_wide", "2026-12-20"),
        ],
    }

    class Mock:  # like the mock's read: whole payloads, oldest first, every branch
        def call_tool(self, method, endpoint, args, user_token, tenant_id=None, timeout=None):
            return {"kind": "insights", "items": [old, new]}

    u = UserContext(
        tenant_id="t", user_id="u", role="r", branch_ids=["3"], permissions=["insights.read"], user_token="jwt"
    )
    out = ToolGateway(Mock(), u).execute_detailed(ToolCall(id="i", name="get_insights", arguments={}))
    assert out.result.ok, out.code
    # 29 Dec 2026: the tenant-wide row is no longer kept for this user. It sums branch 8 too, which they may not see
    # (ENGINES_PRODUCTION_AUDIT H4), and nothing proves they see every branch. Until then it was kept.
    assert [i["title_key"] for i in out.result.data["insights"]] == ["insight.mine"]
    assert out.scope_dropped == 2 and out.status == "ok"
    # the facts may claim the tenant has branch 3 only: the document's branch 8 row still disproves it
    claimed = ToolGateway(Mock(), u, tenant_branches=frozenset({"3"})).execute_detailed(
        ToolCall(id="i", name="get_insights", arguments={})
    )
    assert [i["title_key"] for i in claimed.result.data["insights"]] == ["insight.mine"]
