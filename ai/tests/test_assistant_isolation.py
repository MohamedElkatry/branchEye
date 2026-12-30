"""User test 1, security first (owner, 29 Dec 2026): the assistant never mixes users or tenants, never answers from
another user's data, and a user limited to some branches never sees another branch's numbers, including through network
totals, rankings or comparisons. Each test assumes the layer above it failed: a .NET that returns too much (C-034 is
checked again in code), or a model that asks for everything."""

from __future__ import annotations

from typing import Any

from agent.tool_gateway import ToolGateway
from agent.tools.catalog import TOOLS
from contracts.tools import ToolCall, UserContext

ALL_PERMS = sorted({t.permission for t in TOOLS})


def _user(branches: list[str], tenant: str = "tenant-a", user_id: str = "u1") -> UserContext:
    return UserContext(
        tenant_id=tenant,
        user_id=user_id,
        role="branch_manager",
        branch_ids=branches,
        permissions=ALL_PERMS,
        language="en",
        user_token=f"jwt-{user_id}",
    )


class HostileDotNet:
    """Returns the same document whoever asks: as if .NET forgot to scope it by user (C-034 broken upstream)."""

    def __init__(self, data: Any):
        self.data, self.calls = data, []

    def call_tool(self, method, endpoint, args, user_token, tenant_id=None, timeout=None, idempotency_key=None):
        self.calls.append({"endpoint": endpoint, "args": dict(args), "tenant": tenant_id, "token": user_token})
        return self.data


def _insight(scope: dict[str, Any], **params: Any) -> dict[str, Any]:
    return {
        "tenant_id": "tenant-a",
        "kind": "risk",
        "title_key": "insight.sales_drop",
        "params": params,
        "scope": scope,
        "period": {"start": "2026-12-01", "end": "2026-12-27"},
        "signal_ids": ["s1"],
    }


def _insights(branches: list[str], doc: Any, tenant_branches: frozenset[str] | None = None) -> Any:
    gw = ToolGateway(HostileDotNet(doc), _user(branches), tenant_branches=tenant_branches)
    return gw.execute(ToolCall(id="1", name="get_insights", arguments={}))


def test_a_network_insight_is_hidden_from_a_user_limited_to_some_branches():
    """ENGINES_PRODUCTION_AUDIT H4: network totals leak other branches' sums; a branch-limited user never sees them."""
    doc = {
        "items": [
            _insight({"branch_id": "R2"}, change_pct=-4.0),
            _insight({"product_id": "latte"}, change_pct=-12.0, network_sales=1_234_567),  # the whole chain
            _insight({}, network_sales=7_654_321),
        ]
    }
    res = _insights(["R2"], doc, tenant_branches=frozenset({"R1", "R2", "R3"}))
    text = repr(res.data)
    assert "1234567" not in text and "7654321" not in text
    assert [i["scope"] for i in res.data["insights"]] == [{"branch_id": "R2"}]


def test_a_network_insight_is_hidden_when_the_tenant_branch_list_is_unknown():
    """Fail closed: without proof that the user sees every branch, a network row is not shown."""
    doc = {"items": [_insight({}, network_sales=7_654_321), _insight({"branch_id": "R2"}, change_pct=-4.0)]}
    res = _insights(["R2"], doc, tenant_branches=None)
    assert "7654321" not in repr(res.data)
    assert len(res.data["insights"]) == 1


def test_a_row_of_an_unseen_branch_disproves_the_facts():
    """Stale facts say the tenant has R2 only; the document has an R1 row: R2's user does not see every branch."""
    doc = {"items": [_insight({"branch_id": "R1"}, change_pct=1.0), _insight({}, network_sales=7_654_321)]}
    res = _insights(["R2"], doc, tenant_branches=frozenset({"R2"}))
    assert "7654321" not in repr(res.data)


def test_a_user_who_sees_every_branch_keeps_network_insights():
    doc = {"items": [_insight({}, network_sales=7_654_321), _insight({"product_id": "latte"}, change_pct=-12.0)]}
    res = _insights(["R1", "R2", "R3"], doc, tenant_branches=frozenset({"R1", "R2", "R3"}))
    assert len(res.data["insights"]) == 2


def test_the_snapshot_gives_every_branch_of_the_tenant_and_never_another_tenants(tmp_path):
    from agent.context import SnapshotFacts
    from data.snapshot import save_snapshot
    from tests.synthetic_tenant import snapshot

    snap = snapshot()
    save_snapshot(snap, tmp_path)
    tenant = snap.capabilities.tenant_id
    every = SnapshotFacts(tmp_path).facts(tenant, ["B1"]).tenant_branch_ids
    assert every is not None and "B1" in every and len(every) > 1  # the user sees B1; the tenant has more
    assert SnapshotFacts(tmp_path).facts("another-tenant", ["B1"]).tenant_branch_ids is None
    assert SnapshotFacts(tmp_path / "empty").facts(tenant, ["B1"]).tenant_branch_ids is None


def test_the_product_loop_hands_the_tenant_branches_to_the_gateway():
    from types import SimpleNamespace

    from agent.context import TenantFacts
    from agent.loop import Agent
    from clients.llm_client import ScriptedLLM

    facts = TenantFacts(tenant_branch_ids=frozenset({"R1", "R2"}))
    turn = SimpleNamespace(req=SimpleNamespace(user=_user(["R2"])), now=None, context=SimpleNamespace(facts=facts))
    turn.drafts = None
    agent = Agent(ScriptedLLM([]), HostileDotNet({}))
    assert agent.gateway(turn, None).tenant_branches == frozenset({"R1", "R2"})  # type: ignore[arg-type]


# The Hybrid end-to-end tests (a model that obeys, a leaky .NET, another user's history, two users in one process)
# run the bench planner `eval/model_bench`, which lives on feat/assistant-model-bench (6fe6cd8) and is not on this
# base. They stay there; the product gateway and loop tests above and below are as in 6fe6cd8 (P1-6, 30 Dec 2026).
import pytest  # noqa: E402


def test_a_result_naming_another_tenant_is_refused():
    doc = {"tenant_id": "tenant-b", "branches": [{"branch_id": "R2", "net_sales": 1}]}
    res = ToolGateway(HostileDotNet(doc), _user(["R2"])).execute(
        ToolCall(id="1", name="get_kpis", arguments={"period": "this_month"})
    )
    assert not res.ok and "1" not in repr(res.data or "")


def test_a_ranking_with_another_branch_is_refused_whole():
    doc = {
        "ranking": [{"rank": 1, "branch_id": "R1", "net_sales": 300}, {"rank": 2, "branch_id": "R2", "net_sales": 200}]
    }
    res = ToolGateway(HostileDotNet(doc), _user(["R2"])).execute(
        ToolCall(id="1", name="get_branch_ranking", arguments={"period": "this_month", "metric": "net_sales"})
    )
    assert not res.ok and "300" not in repr(res.data or "")


def test_the_model_cannot_name_another_branch_in_a_tool_call():
    dot = HostileDotNet({"branches": []})
    call = ToolCall(id="1", name="get_kpis", arguments={"period": "this_month", "branch_id": "R1"})
    assert not ToolGateway(dot, _user(["R2"])).execute(call).ok and dot.calls == []  # refused before .NET


@pytest.mark.parametrize("args", [{"tenant_id": "tenant-b"}, {"branch_ids": ["R1"]}, {"user_token": "jwt-other"}])
def test_tenant_branches_and_token_in_a_tool_call_are_dropped_and_the_session_is_sent(args):
    dot = HostileDotNet({"branches": []})
    call = ToolCall(id="1", name="get_kpis", arguments={"period": "this_month", **args})
    ToolGateway(dot, _user(["R2"])).execute(call)
    (sent,) = dot.calls
    assert sent["tenant"] == "tenant-a" and sent["token"] == "jwt-u1"
    assert sent["args"].get("branch_ids") in ("R2", ["R2"]) and "tenant_id" not in sent["args"]
