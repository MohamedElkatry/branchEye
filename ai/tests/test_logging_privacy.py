"""No prompt, answer, message or sales row reaches a log (docs/ASSISTANT_POLICY.md §2), including on error paths."""

import logging
from datetime import datetime, timezone

import httpx

from agent import calendar_stub
from agent.context import BranchFacts, StaticFacts
from agent.loop import Agent, AgentConfig
from clients.dotnet_client import DotNetClient
from clients.llm_client import LLMError, LLMReply, ScriptedLLM
from clients.local_llm import LocalLLM
from contracts.tools import ChatRequest, ToolCall
from tests.test_agent import FakeDotNet, user

NOW = datetime(2026, 12, 24, 9, 0, tzinfo=timezone.utc)
SECRETS = ["Zebra-7731", "918273.5", "Quokka-Cafe"]  # a word in the message, a sales figure, a branch name


class Rows(FakeDotNet):
    def call_tool(self, *a, **k):
        super().call_tool(*a, **k)
        return {"currency": "SAR", "branches": [{"branch_id": "3", "net_sales": 918273.5, "name": "Quokka-Cafe"}]}


def logged(caplog) -> str:
    return " ".join(f"{r.getMessage()} {r.exc_text or ''}" for r in caplog.records)


def run(llm, dotnet, message="Tell me about Zebra-7731 sales"):
    facts = StaticFacts({"3": BranchFacts(branch_id="3", name="Quokka-Cafe", timezone="Asia/Riyadh")})
    agent = Agent(llm, dotnet, AgentConfig(), facts=facts, now=lambda: NOW, calendar_service=calendar_stub)
    return agent.chat(ChatRequest(conversation_id="c", message=message, user=user()))


def test_an_answered_turn_logs_no_content(caplog):
    llm = ScriptedLLM(
        [
            LLMReply(tool_calls=[ToolCall(id="1", name="get_kpis", arguments={"period": "today"})]),
            LLMReply(text="Quokka-Cafe sold 918273.5 {{ev:1}}"),
        ]
    )
    with caplog.at_level(logging.DEBUG):
        resp = run(llm, Rows())
    assert "918,273.5" in resp.text  # the user gets it; the logs do not
    assert not [s for s in SECRETS if s in logged(caplog)]


def test_a_model_runtime_error_that_echoes_the_prompt_is_not_logged(caplog):
    echoed = "context overflow in: Tell me about Zebra-7731 sales, Quokka-Cafe 918273.5"
    transport = httpx.MockTransport(lambda r: httpx.Response(400, text=echoed))
    llm = LocalLLM(client=httpx.Client(transport=transport), max_retries=0)
    with caplog.at_level(logging.DEBUG):
        run(llm, Rows())
    assert not [s for s in SECRETS if s in logged(caplog)]


def test_a_dotnet_error_body_with_rows_is_not_logged(caplog):
    body = "db error rows: Quokka-Cafe 918273.5 for Zebra-7731"
    transport = httpx.MockTransport(lambda r: httpx.Response(500, text=body))
    client = DotNetClient(base_url="http://d", service_token="s", tenant_id="t", http=httpx.Client(transport=transport))
    llm = ScriptedLLM([LLMReply(tool_calls=[ToolCall(id="1", name="get_kpis", arguments={"period": "today"})]),
                       LLMReply(text="Could not read.")])  # fmt: skip
    with caplog.at_level(logging.DEBUG):
        run(llm, client)
    assert not [s for s in SECRETS if s in logged(caplog)]


def test_an_unexpected_failure_logs_its_type_and_place_but_not_its_message(caplog):
    class Boom:
        model = "boom"

        def complete(self, *a, **k):
            raise KeyError(" ".join(["row", SECRETS[2], SECRETS[1], SECRETS[0]]))  # built, so no source line holds it

    with caplog.at_level(logging.DEBUG):
        run(Boom(), Rows())
    text = logged(caplog)
    assert "KeyError" in text and not [s for s in SECRETS if s in text]


def test_a_llm_error_message_is_fixed_text():
    assert "Zebra" not in str(LLMError("the local LLM returned an error (400)"))
