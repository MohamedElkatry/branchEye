"""Phase 5, the action policy (plan §5.5, gap G12): a draft only when the user's current message asks for it, with the
quantities it states, once per turn, and the user always learns what became of it. Enforced in the Tool Gateway."""

import httpx
import pytest

from agent.actions import DRAFT, DraftPolicy, asks_for_draft
from agent.errors import ErrorCode
from agent.loop import Agent, AgentConfig
from agent.tool_gateway import ToolGateway
from agent.tools import catalog
from clients.dotnet_client import DotNetClient
from clients.llm_client import LLMError, LLMReply, ScriptedLLM
from contracts.tools import ChatRequest, ToolCall, ToolSpec
from tests.test_agent import user

ASK = "Create a purchase request for 20 of MILK-1L for branch 3"
ARGS = {"branch_id": "3", "lines": [{"item_id": "MILK-1L", "qty": 20}]}


def call(args=ARGS, id="d"):
    return ToolCall(id=id, name=DRAFT, arguments=args)


class Server:
    """A .NET that counts drafts; `fail`: an exception or a status."""

    def __init__(self, fail=None):
        self.requests, self.fail = [], fail
        self.client = DotNetClient("http://net", "s", http=httpx.Client(
            transport=httpx.MockTransport(self.answer), base_url="http://net"))  # fmt: skip

    def answer(self, request):
        self.requests.append(request)
        if isinstance(self.fail, Exception):
            raise self.fail
        if self.fail:
            return httpx.Response(self.fail, text="x")
        return httpx.Response(200, json={"draft_id": f"PR-{len(self.requests)}", "status": "draft"})


def chat(server, replies, message=ASK, lang="en", conversation="c", history=(), **config):
    u = user(permissions=["purchasing.create", "analytics.read"], language=lang)

    class LLM(ScriptedLLM):
        def complete(self, *a, **k):
            if self.replies and isinstance(self.replies[0], Exception):
                raise self.replies.pop(0)
            return super().complete(*a, **k)

    llm = LLM(replies)
    req = ChatRequest(conversation_id=conversation, message=message, user=u, history=list(history))
    return Agent(llm, server.client, AgentConfig(**config)).chat(req), llm


# ---------------------------------------------------------------- what counts as asking
@pytest.mark.parametrize(
    "message",
    [
        ASK,
        "Please make a purchase order: 5 of CUPS-12",
        "I need a purchase request for 3 of BEANS-1K",
        "Can you draft a purchase request for 10 of MILK-1L?",
        "Order 20 of MILK-1L for branch 3",
        "Don't worry about waste. Create a purchase request for 2 of MILK-1L.",
        "اعمل طلب شراء لـ ٢٠ من MILK-1L",
        "عايز أعمل طلب شراء 5 من CUPS-12",
        "اطلب 20 من MILK-1L لفرع 3",
        "عاوز طلب شراء 20 من MILK-1L",
        "عايز طلب الشراء ده: 20 من MILK-1L",
        "المخزون مش كفاية، اعمل طلب شراء 20 من MILK-1L",
        "المخزون مش كفاية اعمل طلب شراء 20 من MILK-1L",
        "Create a purchase request, 20 of MILK-1L, and check the stock",
        "I want a purchase request for 20 of MILK-1L",
        "Check the stock, then create a purchase request for 20 of MILK-1L",
        "اعمل طلب شراء 5 لاتيه",  # latte is not "don't"
        "Show branch 3's sales then create a purchase request for 5 of MILK-1L",
        "How were sales, and create a purchase request for 5 of X-1",
        "Create a purchase request for 5 cups without lids",
        "Create a purchase request for 20 of MILK-1L, we don't have any left",
    ],
)
def test_a_plain_request_counts(message):
    assert asks_for_draft(message)


@pytest.mark.parametrize(
    "message",
    [
        "Any insights for branch 8?",
        "What should I order?",
        "Do we need a purchase request for milk?",
        "Do we need to order more milk for branch 8?",
        "How do I create a purchase request?",
        "Don't create a purchase request yet",
        "Show my draft purchase requests",
        "Who created the last purchase request?",
        "How many orders did branch 5 have?",
        "Rank branches in order 1 to 3",
        "لا تعمل طلب شراء",
        "ماتعملش طلب شراء",
        "بلاش طلب شراء دلوقتي",
        "Should I create a purchase request for 20 of MILK-1L?",
        "Did you create a purchase request?",
        "Show me the purchase requests",
        "Never create a purchase request without asking me",
        # about one that exists, or not wanting one (independent review, 24 Dec 2026)
        "عايز حالة طلب الشراء 1042",
        "عايز حالة طلب شراء 1042",
        "عايز أعرف وضع طلب الشراء رقم 1042",
        "محتاج ألغي طلب شراء 1042",
        "مش عايز طلب شراء ل 20",
        "مش عايز أعمل طلب شراء 20 من MILK-1L",
        "مو لازم طلب شراء 20",
        "ما أبي طلب شراء",
        "I want the status of purchase request 1042",
        "I want to cancel purchase request 1042",
        "I need purchase request 1042 approved",
        "No need for a purchase request for 20 of MILK-1L",
        "I no longer want a purchase request",
        "ازاي اعمل طلب شراء؟",
        "كم طلب جانا الشهر الماضي؟",
        "yes",
    ],
)
def test_anything_else_does_not(message):
    assert not asks_for_draft(message)


# ---------------------------------------------------------------- the gateway enforces it
def test_no_request_no_draft_whatever_the_model_or_a_tool_result_says():
    server = Server()
    resp, llm = chat(server, [LLMReply(tool_calls=[call()]), LLMReply(text="Done.")], "Any insights for branch 3?")
    assert server.requests == []
    assert "does not ask for a purchase request" in [m for m in llm.seen[1] if m["role"] == "tool"][0]["content"]


def test_a_request_in_the_history_is_not_a_request_now():
    server = Server()
    history = [{"role": "user", "content": ASK}, {"role": "assistant", "content": "Which branch?"}]
    chat(server, [LLMReply(tool_calls=[call()]), LLMReply(text="ok")], "How are sales?", history=history)
    assert server.requests == []


@pytest.mark.parametrize("qty", [500, 3, 1, 19.5])
def test_a_quantity_the_user_did_not_state_is_refused(qty):
    """3 is the branch and 1 is part of the item code: neither is a quantity."""
    policy = DraftPolicy(ASK)
    server = Server()
    gw = ToolGateway(server.client, user(permissions=["purchasing.create"]), drafts=policy)
    out = gw.execute_detailed(call({"branch_id": "3", "lines": [{"item_id": "MILK-1L", "qty": qty}]}))
    assert out.code == ErrorCode.ACTION_REFUSED and server.requests == [] and not policy.sent


def test_without_a_policy_the_gateway_creates_nothing():
    server = Server()
    out = ToolGateway(server.client, user(permissions=["purchasing.create"])).execute_detailed(call())
    assert out.code == ErrorCode.ACTION_REFUSED and server.requests == []


def test_one_draft_per_turn_even_with_other_lines():
    server = Server()
    other = call({"branch_id": "3", "lines": [{"item_id": "CUPS-12", "qty": 20}]}, "d2")
    chat(server, [LLMReply(tool_calls=[call(), other]), LLMReply(text="Created PR-1.")])
    assert len(server.requests) == 1


def test_a_tool_that_is_neither_a_read_nor_a_draft_has_no_path(monkeypatch):
    """T2/T3: adding such a tool to the catalog is not enough to make it run."""
    fields = {"name": "approve_order", "description": "", "endpoint": "/x", "method": "POST", "kind": "approve"}
    schema = {"type": "object", "properties": {}}
    spec = ToolSpec.model_construct(**fields, permission="purchasing.create", input_schema=schema)
    monkeypatch.setitem(catalog.BY_NAME, "approve_order", spec)
    monkeypatch.setattr("agent.tool_gateway._schema_error", lambda *a: None)
    server = Server()
    gw = ToolGateway(server.client, user(permissions=["purchasing.create"]), drafts=DraftPolicy(ASK))
    out = gw.execute_detailed(ToolCall(id="a", name="approve_order", arguments={}))
    assert out.code == ErrorCode.ACTION_REFUSED and server.requests == []
    assert {t.kind for t in catalog.TOOLS} == {"read", "draft"}
    assert [t.name for t in catalog.TOOLS if t.kind == "draft"] == [DRAFT]


# ---------------------------------------------------------------- idempotency (C-033)
def test_the_same_message_gives_the_same_key_and_anything_else_another():
    server = Server()
    for conversation, message, args in (
        ("c", ASK, ARGS),
        ("c", ASK, ARGS),
        ("other", ASK, ARGS),
        ("c", ASK + " today", ARGS),
        ("c", ASK.replace("MILK-1L", "OAT-1L"), {"branch_id": "3", "lines": [{"item_id": "OAT-1L", "qty": 20}]}),
    ):
        chat(server, [LLMReply(tool_calls=[call(args)]), LLMReply(text="ok")], message, conversation=conversation)
    keys = [r.headers["Idempotency-Key"] for r in server.requests]
    assert keys[0] == keys[1] and len(set(keys)) == 4 and "MILK" not in keys[0]


# ---------------------------------------------------------------- the user always learns what happened
@pytest.mark.parametrize("lang, said", [("en", "draft was created (PR-1)"), ("ar", "تم إنشاء مسودة طلب شراء (PR-1)")])
def test_a_model_failure_after_the_draft_still_reports_it(lang, said):
    server = Server()
    resp, _ = chat(server, [LLMReply(tool_calls=[call()]), LLMError("down", retryable=True)], lang=lang)
    assert said in resp.text and len(server.requests) == 1


def test_a_reply_that_names_the_draft_is_not_repeated():
    resp, _ = chat(Server(), [LLMReply(tool_calls=[call()]), LLMReply(text="Created PR-1. Confirm it in the app.")])
    assert resp.text.count("PR-1") == 1


@pytest.mark.parametrize("fail", [httpx.ReadTimeout("slow"), 503])
def test_an_unanswered_draft_is_reported_as_uncertain(fail):
    resp, _ = chat(Server(fail), [LLMReply(tool_calls=[call()]), LLMReply(text="It failed.")])
    assert "may have been created" in resp.text


def test_a_claimed_draft_that_does_not_exist_is_corrected():
    resp, _ = chat(Server(), [LLMReply(text="Your draft is ready to confirm.")])
    assert "No purchase request draft was created." in resp.text


def test_a_refused_draft_is_not_called_uncertain():
    resp, _ = chat(Server(403), [LLMReply(tool_calls=[call()]), LLMReply(text="Not allowed.")])
    assert "No purchase request draft was created." in resp.text and "may have been" not in resp.text


def test_other_answers_say_nothing_about_drafts():
    resp, _ = chat(Server(), [LLMReply(text="Hello.")], "Hello")
    assert resp.text == "Hello."


@pytest.mark.parametrize("message", ["اعمل طلب شراء لـ20 من MILK-1L", "Create a purchase request: MILK-1L x20"])
def test_a_quantity_may_touch_a_letter(message):
    assert DraftPolicy(message).refusal(ARGS) is None


@pytest.mark.parametrize("made", [5, "7", "A1"])
def test_a_short_draft_id_is_not_mistaken_for_a_number_in_the_answer(made):
    class Short(Server):
        def answer(self, request):
            self.requests.append(request)
            return httpx.Response(200, json={"draft_id": made})

    resp, _ = chat(Short(), [LLMReply(tool_calls=[call()]), LLMReply(text="Done, ask me anything else.")])
    assert f"draft was created ({made})" in resp.text


@pytest.mark.parametrize("status", [400, 422])
def test_a_draft_dotnet_rejected_was_not_created(status):
    resp, _ = chat(Server(status), [LLMReply(tool_calls=[call()]), LLMReply(text="It was rejected.")])
    assert "No purchase request draft was created." in resp.text and "may have been" not in resp.text


def test_a_blocked_draft_nobody_asked_for_is_not_mentioned_to_the_user():
    resp, _ = chat(Server(), [LLMReply(tool_calls=[call()]), LLMReply(text="All fine.")], "Any insights?")
    assert resp.text == "All fine."


def test_a_bug_after_the_draft_still_reports_it(monkeypatch):
    def bug(*a, **k):
        raise RuntimeError("bug")

    monkeypatch.setattr("agent.loop.verify", bug)
    resp, _ = chat(Server(), [LLMReply(tool_calls=[call()]), LLMReply(text="ok")], response_details=True)
    assert "draft was created (PR-1)" in resp.text and resp.proposed_actions[0].id == "PR-1"


def test_a_bug_while_the_draft_is_being_sent_leaves_it_uncertain():
    server = Server(RuntimeError("bug in the client"))
    resp, _ = chat(server, [LLMReply(tool_calls=[call()]), LLMReply(text="ok")])
    assert "may have been created" in resp.text


@pytest.mark.parametrize(
    "message", ["Create a purchase request for twenty of MILK-1L", "اعمل طلب شراء عشرين من MILK-1L لفرع 3"]
)
def test_a_quantity_may_be_written_in_words(message):
    assert DraftPolicy(message).refusal(ARGS) is None
    assert DraftPolicy(message).refusal({"branch_id": "3", "lines": [{"item_id": "MILK-1L", "qty": 21}]})


def test_an_item_the_user_did_not_name_is_refused():
    message = "Create a purchase request for 20 of MILK-1L for branch 3"
    policy = DraftPolicy(message)
    assert policy.refusal({"branch_id": "3", "lines": [{"item_id": "MILK-1L", "qty": 20}]}) is None
    assert "MILK-2L" in policy.refusal({"branch_id": "3", "lines": [{"item_id": "MILK-2L", "qty": 20}]})
    assert (
        policy.refusal({"branch_id": "3", "lines": [{"item_id": "milk-1l", "qty": 20}]}) is None
    )  # case does not matter
