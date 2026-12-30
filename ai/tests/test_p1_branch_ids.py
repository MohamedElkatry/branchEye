"""P1-2 (30 Dec 2026 review): .NET's Branch.Id is an int (backend Branch.cs), the AI's contracts said `str`, so the
first real `UserContext(branch_ids=[1, 2])` raised. Every branch id that comes in from .NET (the user context, the
page, the data rows, the capabilities' sources) now accepts an int or a str and becomes one canonical string ("7" for
7 and "7"), so scope checks, joins and published results compare like with like. A bool, a float, zero, a negative
number and text outside the tool catalog's branch pattern (empty, spaces, a comma) are refused: each is a .NET bug,
never a branch. Text is never trimmed: " R1" and "R1" must not become one branch (code-review, 30 Dec)."""

from __future__ import annotations

from typing import Any

import httpx
import numpy as np
import pytest
from pydantic import TypeAdapter, ValidationError

from agent.tool_gateway import ToolGateway
from clients.dotnet_client import DotNetClient, DotNetError
from contracts.common import BranchId
from contracts.data import AlertThreshold, Branch, Capabilities, SalesLine
from contracts.tools import PageContext, ToolCall, UserContext
from tests.test_assistant_isolation import ALL_PERMS, HostileDotNet

BAD = [True, False, 1.0, 2.5, 0, -3, "", "   ", " R1", "R1 ", "R1\n", "3,4", "R 1", "x" * 65, None, [1], {"id": 1}]


def _user(branch_ids: list[Any]) -> UserContext:
    return UserContext(
        tenant_id="tenant-a",
        user_id="u1",
        role="branch_manager",
        branch_ids=branch_ids,
        permissions=ALL_PERMS,
        language="en",
        user_token="jwt-u1",
    )


def test_dotnet_integer_ids_are_accepted_and_made_canonical():
    assert _user([1, 2]).branch_ids == ["1", "2"]
    assert _user(["1", 2, "R3"]).branch_ids == ["1", "2", "R3"]
    assert PageContext(branch_id=7).branch_id == "7"


@pytest.mark.parametrize("value", [7, "7", np.int64(7), np.int32(7)])
def test_an_int_and_its_string_are_the_same_branch(value):
    assert TypeAdapter(BranchId).validate_python(value) == "7"


@pytest.mark.parametrize("value", BAD)
def test_values_that_are_no_branch_id_are_refused(value):
    with pytest.raises(ValidationError):
        TypeAdapter(BranchId).validate_python(value)
    with pytest.raises(ValidationError):
        _user([value])


def test_unknown_fields_are_still_refused():
    with pytest.raises(ValidationError):
        UserContext.model_validate({**_user([1]).model_dump(), "all_branches": True})


def test_data_contracts_take_integer_ids():
    assert Branch(branch_id=12, name="Olaya").branch_id == "12"
    line = SalesLine.model_validate(
        {"line_id": "l", "order_id": "o", "branch_id": 12, "business_date": "2026-12-01", "time": "10:00:00",
         "product_id": "p", "qty": 1, "unit_price": 1, "net_amount": 1}
    )  # fmt: skip
    assert line.branch_id == "12"
    assert AlertThreshold(alert_type="sales_drop", threshold=-10, branch_id=None).branch_id is None
    assert AlertThreshold(alert_type="sales_drop", threshold=-10, branch_id=4).branch_id == "4"
    caps = Capabilities.model_validate(
        {
            "tenant_id": "t",
            "available": ["sales"],
            "sources": [{"source_id": "s", "branch_ids": [1, 2], "capabilities": ["sales"]}],
        }
    )
    assert caps.sources[0].branch_ids == ["1", "2"]


def _client(rows: list[dict[str, Any]]) -> DotNetClient:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"items": rows, "page": 1, "page_size": 100, "total": len(rows)})

    http = httpx.Client(base_url="http://dotnet", transport=httpx.MockTransport(handler))
    return DotNetClient("http://dotnet", "token", http=http, tenant_id="tenant-a")


def test_fetched_rows_get_canonical_string_ids():
    df = _client([{"branch_id": 1, "name": "A"}, {"branch_id": "2", "name": "B"}]).fetch_df("branches")
    assert df["branch_id"].tolist() == ["1", "2"]


@pytest.mark.parametrize("value", [True, 1.5, 0, -1, "", None])
def test_a_fetched_row_with_a_bad_branch_id_fails_the_fetch(value):
    with pytest.raises(DotNetError) as bad:
        _client([{"branch_id": value, "name": "A"}]).fetch_df("branches")
    assert "branch_id" in str(bad.value)


def test_scope_holds_with_integer_ids_from_dotnet():
    """The user's ids came as ints, .NET's rows carry ints: the user's own branch passes, another is refused."""
    mine = ToolGateway(HostileDotNet({"branches": [{"branch_id": 2, "net_sales": 1.0}]}), _user([2]))
    assert mine.execute(ToolCall(id="1", name="get_kpis", arguments={"period": "this_month"})).ok
    other = ToolGateway(HostileDotNet({"branches": [{"branch_id": 1, "net_sales": 9.0}]}), _user([2]))
    assert not other.execute(ToolCall(id="1", name="get_kpis", arguments={"period": "this_month"})).ok
    asked = ToolGateway(HostileDotNet({"branches": []}), _user([2]))  # the model names the branch as text
    assert asked.execute(ToolCall(id="1", name="get_kpis", arguments={"period": "this_month", "branch_id": "2"})).ok


def test_the_contract_pattern_is_the_tool_catalogs():
    from agent.tools.catalog import BRANCH
    from contracts.common import BRANCH_ID_PATTERN

    assert BRANCH["pattern"] == BRANCH_ID_PATTERN


def test_published_results_read_back_with_integer_ids_get_canonical_text():
    doc = {"run_id": "r", "items": [{"branch_id": 7, "type": "sales_drop"}], "branches": [{"branch_id": 8}]}

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"kind": "alerts", "items": [doc]})

    http = httpx.Client(base_url="http://dotnet", transport=httpx.MockTransport(handler))
    (got,) = DotNetClient("http://dotnet", "token", http=http, tenant_id="tenant-a").published_results("alerts")
    assert got["items"][0]["branch_id"] == "7" and got["branches"][0]["branch_id"] == "8"


@pytest.mark.parametrize("odd", [5.0, True, [5], {"id": 5}, "5 "])
def test_a_result_row_with_an_odd_branch_id_is_out_of_scope(odd):
    """Fail closed: a branch id the gateway cannot read is never taken as the user's own branch."""
    gw = ToolGateway(HostileDotNet({"branches": [{"branch_id": odd, "net_sales": 900.0}]}), _user(["2"]))
    res = gw.execute(ToolCall(id="1", name="get_kpis", arguments={"period": "this_month"}))
    assert not res.ok and "900" not in repr(res.data)


def test_an_insight_with_an_int_branch_id_answers_the_asked_branch() -> None:
    """Graphify review of PR #5 (30 Dec 2026): .NET may send ints (C-075); the asked branch is text."""
    from agent.tools.shaping import _insights
    from tests.test_agent import user

    d = [{"items": [{"insight_id": "i", "kind": "anomaly", "scope": {"branch_id": 3}}]}]
    s = _insights({"branch_id": "3"}, d, user(branch_ids=["3"]))
    assert s.status == "ok" and len(s.data["insights"]) == 1
