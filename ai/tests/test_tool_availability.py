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
        "get_supplier_prices",  # new (model bench); offered after a real-model gate run with it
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


# ---------------------------------------------------------------- "not available yet" (pre-launch item 1)
import pytest  # noqa: E402

from agent.loop import Agent, AgentConfig  # noqa: E402
from agent.tools.availability import not_available  # noqa: E402
from clients.llm_client import LLMReply, ScriptedLLM  # noqa: E402
from contracts.tools import ChatRequest  # noqa: E402

DEFAULT = enabled_tools("")


class ToolsSeen(ScriptedLLM):
    def __init__(self, replies):
        super().__init__(replies)
        self.tools_seen = []

    def complete(self, system, messages, tools, time_limit=None):
        self.tools_seen.append(tools)
        return super().complete(system, messages, tools, time_limit)


@pytest.mark.parametrize(
    "message, topics",
    [
        ("How much stock of milk is left?", ["inventory"]),
        ("كم باقي في المخزون من الحليب؟", ["inventory"]),
        ("Why is waste so high, which items?", ["waste_detail"]),
        ("ليش الهدر عالي؟ وش الأصناف؟", ["waste_detail"]),
        ("What was the waste % last month?", []),  # a KPI: answerable
        ("How many staff do I need tomorrow?", ["staffing"]),
        ("كم موظف أحتاج بكرة؟", ["staffing"]),
        ("Show me the menu engineering classes", ["product_classes"]),
        ("متى رمضان؟", ["calendar"]),
        ("When is Eid this year?", ["calendar"]),
        ("What were net sales last month?", []),
        ("كم المبيعات الشهر الماضي؟", []),
    ],
)
def test_topics_whose_tool_is_hidden_are_named(message, topics):
    # the calendar is hidden until the forecast branch merges, then enabled: fixed here so the test holds on both sides
    assert not_available(message, DEFAULT - {"get_calendar_context"}) == topics


def test_a_topic_is_not_named_when_its_tool_is_enabled():
    assert not_available("How much stock is left?", enabled_tools("all")) == []
    assert not_available("متى رمضان؟", DEFAULT | {"get_calendar_context"}) == []


def test_agent_config_hides_tools_with_no_backend_by_default():
    assert AgentConfig().tools == DEFAULT
    assert AgentConfig().tools.isdisjoint(NO_BACKEND)


@pytest.mark.parametrize(
    "lang, message, line",
    [
        ("en", "How many staff do I need tomorrow?", "Not available yet: staffing plans"),
        ("ar", "كم موظف أحتاج بكرة؟", "غير متاح حاليًا: خطط الموظفين"),
        ("en", "How much stock of milk is left?", "Not available yet: stock levels"),
        ("ar", "كم باقي في المخزون؟", "غير متاح حاليًا: مستويات المخزون"),
    ],
)
def test_the_answer_says_not_available_yet_in_code_and_no_hidden_tool_is_offered(lang, message, line):
    llm = ToolsSeen([LLMReply(text="I don't have that." if lang == "en" else "ما عندي هذي المعلومة.")])
    perms = sorted({t.permission for t in TOOLS})
    resp = Agent(llm, FakeDotNet()).chat(
        ChatRequest(conversation_id="c", message=message, user=user(permissions=perms, language=lang))
    )
    assert line in resp.text
    assert {t.name for t in llm.tools_seen[0]}.isdisjoint(NO_BACKEND)
