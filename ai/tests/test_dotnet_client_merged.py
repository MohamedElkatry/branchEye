"""The .NET client after the forecast (publishing: retry rules, idempotency keys) and assistant (tool calls: a failure
`kind`, a per-call timeout, the user's token) branches were merged into one HTTP layer. Each failure has exactly one
`kind` (what the gateway tells the model) and one `retryable` answer (what the publisher may do); tenant and token
come from the caller, never from another call."""

import httpx
import pytest

from clients.dotnet_client import DotNetClient, DotNetError


def client(handler, **kw):
    http = httpx.Client(base_url="http://dotnet", transport=httpx.MockTransport(handler))
    return DotNetClient("http://dotnet", "service-token", http=http, **kw)


def raising(exc):
    def handler(request):
        raise exc(str(exc.__name__), request=request)

    return handler


# (what .NET does, status, sent, kind, retryable)
FAILURES = [
    pytest.param(raising(httpx.ConnectError), None, False, "transport", True, id="refused"),
    pytest.param(raising(httpx.ConnectTimeout), None, False, "timeout", True, id="connect-timeout"),
    pytest.param(raising(httpx.PoolTimeout), None, False, "timeout", True, id="pool-timeout"),
    pytest.param(raising(httpx.ReadTimeout), None, True, "timeout", False, id="read-timeout"),
    pytest.param(raising(httpx.ReadError), None, True, "transport", False, id="dropped-after-sending"),
    pytest.param(lambda r: httpx.Response(200, text="<html>"), 200, True, "bad_response", False, id="not-json"),
    *[
        pytest.param(lambda r, s=s: httpx.Response(s, text="x"), s, True, "http", retry, id=f"http-{s}")
        for s, retry in ((408, True), (429, True), (503, True), (401, False), (404, False), (500, False), (502, False))
        + ((504, False),)
    ],
]


@pytest.mark.parametrize(("handler", "status", "sent", "kind", "retryable"), FAILURES)
def test_every_failure_has_one_kind_and_one_retry_answer_on_both_paths(handler, status, sent, kind, retryable):
    calls = [
        lambda c: c.call_tool("GET", "/ai/tools/kpis", {}, "user-jwt", tenant_id="t"),
        lambda c: c.call_tool("POST", "/purchase-requests/drafts", {}, "user-jwt", tenant_id="t", idempotency_key="k"),
        lambda c: c.post_result("forecasts", {"x": 1}),
    ]
    for call in calls:
        with pytest.raises(DotNetError) as e:
            call(client(handler, tenant_id="t"))
        assert (e.value.status, e.value.sent, e.value.kind, e.value.retryable) == (status, sent, kind, retryable)


def test_a_tool_call_sends_the_users_token_and_tenant_and_only_a_draft_sends_a_key():
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json={"ok": True})

    c = client(handler, tenant_id="tenant-a")
    c.call_tool("GET", "/ai/tools/kpis", {"period": "x"}, "user-jwt", tenant_id="tenant-a", timeout=2.5)
    c.call_tool("POST", "/purchase-requests/drafts", {"a": 1}, "user-jwt", tenant_id="tenant-a", idempotency_key="k1")
    read, draft = seen
    for request in seen:
        assert request.headers["Authorization"] == "Bearer user-jwt"  # never the service token on a tool call
        assert request.headers["X-Tenant-Id"] == "tenant-a"
    assert "Idempotency-Key" not in read.headers and draft.headers["Idempotency-Key"] == "k1"
    assert read.extensions["timeout"]["read"] == 2.5  # the time left in the turn
    assert draft.extensions["timeout"]["read"] == c.http.timeout.read  # no per-call limit: the client's own


def test_a_client_never_sends_another_clients_tenant_or_token():
    seen = {}

    def handler_for(name):
        def handler(request):
            seen[name] = (request.headers["X-Tenant-Id"], request.headers["Authorization"])
            return httpx.Response(200, json={})

        return handler

    a = client(handler_for("a"), tenant_id="tenant-a")
    b = client(handler_for("b"), tenant_id="tenant-b")
    a.post_result("forecasts", {"x": 1})
    b.post_result("forecasts", {"x": 1})
    assert seen == {"a": ("tenant-a", "Bearer service-token"), "b": ("tenant-b", "Bearer service-token")}
