"""P1-6 (30 Dec 2026 review), every other tool path: a part of a result that covers every branch (a network row, a
tenant-wide summary, a map keyed by branch) is never shown to a user limited to some branches. 6fe6cd8 closed this for
insights; these tests hold the same rule (ENGINES_PRODUCTION_AUDIT H4) for the results read through the generic shape:
alerts, root causes, products, inventory, waste, labour, KPIs, rankings, breakdowns and investigations. Each test
assumes .NET did not filter (C-034 broken upstream)."""

from __future__ import annotations

from typing import Any

import pytest

from agent.errors import ErrorCode, message
from agent.tool_gateway import ToolGateway
from agent.tools.shaping import shape
from contracts.tools import ToolCall, UserContext
from tests.test_assistant_isolation import ALL_PERMS, HostileDotNet

TENANT = frozenset({"R1", "R2", "R3"})
GENERIC_TOOLS = {
    "get_alerts": {},
    "get_root_causes": {"metric": "net_sales", "period": "last_week"},
    "get_product_matrix": {},
    "get_inventory_status": {},
    "get_waste_summary": {},
    "get_staffing_plan": {},
    "get_kpis": {"metrics": ["net_sales"], "period": "last_week"},
    "get_branch_ranking": {"metric": "net_sales", "period": "last_week"},
}


def _user(branches: list[str]) -> UserContext:
    return UserContext(
        tenant_id="tenant-a",
        user_id="u1",
        role="branch_manager",
        branch_ids=branches,
        permissions=ALL_PERMS,
        language="en",
        user_token="jwt-u1",
    )


def _alerts(summary_branches: dict[str, int]) -> dict[str, Any]:
    """An alerts document whose items .NET trimmed to R2 but whose summary it left tenant-wide."""
    return {
        "items": [
            {
                "items": [{"alert_id": "a1", "branch_id": "R2", "type": "sales_drop", "severity": "high"}],
                "summary": {"total": sum(summary_branches.values()), "notify": 1, "by_branch": summary_branches},
            }
        ]
    }


NETWORK_SHAPES = {
    "explicit null branch": {
        "items": [{"branch_id": "R2", "net_sales": 10.0}, {"branch_id": None, "net_sales": 7_654_321}]
    },
    "network screen scope": {"scopes": [{"scope": "network", "branch_id": None, "net_sales": 7_654_321}]},
    "scope without branch": {"items": [{"scope": {"product_id": "latte"}, "network_sales": 7_654_321}]},
    "summary keyed by branch": _alerts({"R1": 4, "R2": 1, "R3": 2}),
}


@pytest.mark.parametrize("tool", sorted(GENERIC_TOOLS))
@pytest.mark.parametrize("case", sorted(NETWORK_SHAPES))
def test_a_tenant_wide_part_is_refused_for_a_branch_limited_user(tool: str, case: str):
    gw = ToolGateway(HostileDotNet(NETWORK_SHAPES[case]), _user(["R2"]), tenant_branches=TENANT)
    res = gw.execute(ToolCall(id="1", name=tool, arguments=dict(GENERIC_TOOLS[tool])))
    assert not res.ok and res.error == message(ErrorCode.SCOPE_VIOLATION), case
    assert "7654321" not in repr(res.data) and "R1" not in repr(res.data)


@pytest.mark.parametrize("case", sorted(NETWORK_SHAPES))
def test_a_tenant_wide_part_is_refused_when_the_tenant_branch_list_is_unknown(case: str):
    """Fail closed: unknown is not proof that the user sees every branch."""
    out = shape("get_alerts", {}, NETWORK_SHAPES[case], _user(["R1", "R2", "R3"]), tenant_branches=None)
    if case == "summary keyed by branch":  # every key is the user's: nothing tenant-wide is visible here
        assert out.error is None
    else:
        assert out.error == ErrorCode.SCOPE_VIOLATION


@pytest.mark.parametrize("case", sorted(NETWORK_SHAPES))
def test_a_user_who_sees_every_branch_keeps_tenant_wide_parts(case: str):
    out = shape("get_alerts", {}, NETWORK_SHAPES[case], _user(["R1", "R2", "R3"]), tenant_branches=TENANT)
    assert out.error is None and out.data == NETWORK_SHAPES[case]


def test_a_summary_that_names_only_the_users_branches_is_kept():
    doc = _alerts({"R2": 1})
    out = shape("get_alerts", {}, doc, _user(["R2"]), tenant_branches=TENANT)
    assert out.error is None and out.data == doc


def test_a_by_branch_key_outside_scope_is_counted_as_dropped():
    out = shape("get_alerts", {}, _alerts({"R1": 4, "R2": 1}), _user(["R2"]), tenant_branches=TENANT)
    assert out.error == ErrorCode.SCOPE_VIOLATION and out.dropped == 1


def test_rows_of_the_users_own_branches_still_pass():
    doc = {"items": [{"branch_id": "R2", "net_sales": 10.0}], "currency": "SAR"}
    out = shape("get_kpis", {}, doc, _user(["R2"]), tenant_branches=TENANT)
    assert out.error is None and out.data == doc


def test_the_calendar_refuses_a_network_row_for_a_branch_limited_user():
    doc = {"branches": [{"branch_id": "R2", "coverage": {"status": "full"}}, {"branch_id": None, "events": ["x"]}]}
    out = shape("get_calendar_context", {}, doc, _user(["R2"]), tenant_branches=TENANT)
    assert out.error == ErrorCode.SCOPE_VIOLATION


# code-review of this change (30 Dec): the marks are read generally, not as fixed strings
MORE_SHAPES = {
    "scope in capitals": {"scopes": [{"scope": "Network", "net_sales": 7_654_321}]},
    "another open scope": {"scopes": [{"scope": "region", "net_sales": 7_654_321}]},
    "network with nulls left out": {"scopes": [{"scope": "network", "net_sales": 7_654_321}]},
    "branch scope without a branch": {"scopes": [{"scope": "branch", "net_sales": 7_654_321}]},
}


@pytest.mark.parametrize("case", sorted(MORE_SHAPES))
def test_any_scope_other_than_one_branch_is_tenant_wide(case: str):
    out = shape("get_product_matrix", {}, MORE_SHAPES[case], _user(["R2"]), tenant_branches=TENANT)
    assert out.error == ErrorCode.SCOPE_VIOLATION, case


def test_a_branch_scope_with_the_users_branch_passes():
    doc = {"scopes": [{"scope": "Branch", "branch_id": "R2", "net_sales": 10.0}]}
    out = shape("get_product_matrix", {}, doc, _user(["R2"]), tenant_branches=TENANT)
    assert out.error is None
