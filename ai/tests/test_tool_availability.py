"""G9: tools with no backend on either side are not offered to the LLM (their results would always be empty)."""

from agent.errors import ErrorCode
from agent.tool_gateway import ToolGateway
from agent.tools.availability import NO_BACKEND, enabled_tools
from agent.tools.catalog import TOOLS
from contracts.tools import ToolCall
from tests.test_agent import FakeDotNet, user

EVERYTHING = sorted({t.permission for t in TOOLS})


def test_default_hides_tools_with_no_backend():
    gw = ToolGateway(FakeDotNet(), user(permissions=EVERYTHING), tools=enabled_tools(""))
    offered = {t.name for t in gw.available_tools()}
    assert offered.isdisjoint(NO_BACKEND)
    assert {"get_kpis", "get_forecast", "get_insights", "create_purchase_request_draft"} <= offered
    assert NO_BACKEND == {
        "get_calendar_context",  # wired to a stub until the forecast branch merges (D5)
        "get_root_causes",
        "get_inventory_status",
        "get_staffing_plan",
        "get_waste_summary",
        "investigate",
        "get_alerts",  # the anomaly engine publishes signals only, never an `alerts` result
        "get_product_matrix",  # product_performance publishes signals only, never a `products` result
    }


def test_a_hidden_tool_is_refused_even_if_called():
    fake = FakeDotNet()
    gw = ToolGateway(fake, user(permissions=EVERYTHING), tools=enabled_tools(""))
    out = gw.execute_detailed(
        ToolCall(id="r", name="get_root_causes", arguments={"metric": "net_sales", "period": "this_month"})
    )
    assert not out.result.ok and out.code == ErrorCode.NOT_AVAILABLE and fake.calls == []


def test_all_and_explicit_lists():
    assert enabled_tools("all") == {t.name for t in TOOLS}
    assert enabled_tools("get_kpis, get_forecast") == {"get_kpis", "get_forecast"}


def test_every_offered_ai_results_tool_reads_a_kind_a_run_publishes(tmp_path):
    """An offered tool whose result kind nothing publishes would answer "none" when findings exist."""
    from connect.orchestrator import Orchestrator
    from connect.signal_store import SignalStore
    from engines.registry import all_engines
    from tests.synthetic_tenant import snapshot

    published = set()

    class Publisher:
        def post_result(self, kind, payload):
            published.add(kind)

        def published_results(self, kind, **filters):
            return []

    snap = snapshot()
    store = SignalStore(tmp_path / "signals.db", tenant_id=snap.capabilities.tenant_id)
    Orchestrator(all_engines(), store, publisher=Publisher()).run(snap, publish=True)
    offered = enabled_tools("")
    read = {t.name: t.endpoint.rsplit("/", 1)[-1] for t in TOOLS if t.endpoint.startswith("/ai/results/")}
    missing = {name: kind for name, kind in read.items() if name in offered and kind not in published}
    assert missing == {}, f"offered tools whose kind is never published: {missing}"
