from agent.loop import Agent
from agent.tool_gateway import ToolGateway
from clients.llm_client import LLMReply, ScriptedLLM
from contracts.tools import ChatRequest, ToolCall, UserContext


class FakeDotNet:
    def __init__(self):
        self.calls = []

    def call_tool(self, method, endpoint, args, user_token, tenant_id=None, timeout=None):
        self.calls.append((method, endpoint, args, user_token))
        self.tenants = [*getattr(self, "tenants", []), tenant_id]
        return {"net_sales": 1000.0}


def user(**kw):
    base = dict(
        tenant_id="t",
        user_id="u",
        role="branch_manager",
        branch_ids=["3"],
        permissions=["analytics.read"],
        language="en",
        user_token="user-jwt",
    )
    return UserContext(**{**base, **kw})


def test_tools_filtered_by_permission():
    names = {t.name for t in ToolGateway(FakeDotNet(), user()).available_tools()}
    assert "get_kpis" in names and "create_purchase_request_draft" not in names


def test_branch_scope_enforced_and_user_token_forwarded():
    fake = FakeDotNet()
    gw = ToolGateway(fake, user())
    denied = gw.execute(ToolCall(id="1", name="get_kpis", arguments={"period": "this_month", "branch_id": "8"}))
    assert not denied.ok and "outside" in denied.error and fake.calls == []
    ok = gw.execute(ToolCall(id="2", name="get_kpis", arguments={"period": "this_month"}))
    assert ok.ok and fake.calls[0][2]["branch_ids"] == "3" and fake.calls[0][3] == "user-jwt"


def test_agent_loop_calls_tool_then_answers():
    llm = ScriptedLLM(
        [
            LLMReply(tool_calls=[ToolCall(id="c1", name="get_kpis", arguments={"period": "this_month"})]),
            LLMReply(text="Net sales this month are 1,000."),
        ]
    )
    fake = FakeDotNet()
    resp = Agent(llm, fake).chat(ChatRequest(conversation_id="x", message="sales?", user=user()))
    assert resp.text.startswith("Net sales") and len(resp.tool_calls) == 1 and len(fake.calls) == 1
    assert llm.seen[1][-1]["role"] == "tool"
