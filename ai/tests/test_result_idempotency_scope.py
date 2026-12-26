"""C-022 as the backend must implement it (docs/dotnet/IDEMPOTENCY_SCOPE.md): an Idempotency-Key is scoped by
(tenant_id, result kind, key). Inside one scope the same key with the same payload is a repeat (answered, stored once)
and with another payload is a conflict (409); the same key in another tenant or another kind is a different scope.
The assistant branch's mock .NET enforces it; the key string itself carries no tenant."""

import pytest

COFFEE = {"Authorization": "Bearer test-token"}
MULTI = {"Authorization": "Bearer multi-pos-token"}


def post(mock_http, tenant, kind, body, key="k1"):
    return mock_http.post(f"/ai/results/{kind}", json=body, headers={**tenant, "Idempotency-Key": key})


@pytest.fixture
def kind(request):
    return f"scope-{request.node.name}"  # a kind of its own: the mock keeps results for the whole test session


def test_the_same_key_and_payload_is_a_repeat_stored_once(mock_http, kind):
    assert post(mock_http, COFFEE, kind, {"x": 1}).json()["stored"] is True
    again = post(mock_http, COFFEE, kind, {"x": 1})
    assert again.status_code == 200 and again.json()["duplicate"] is True and again.json()["count"] == 1


def test_the_same_key_with_another_payload_in_the_same_scope_is_a_409(mock_http, kind):
    assert post(mock_http, COFFEE, kind, {"x": 1}).status_code == 200
    conflict = post(mock_http, COFFEE, kind, {"x": 2})
    assert conflict.status_code == 409
    items = mock_http.get(f"/ai/results/{kind}", headers=COFFEE).json()["items"]
    assert items == [{"x": 1}]  # the conflicting payload was not stored


def test_the_same_key_in_another_tenant_is_accepted_and_stored_there(mock_http, kind):
    assert post(mock_http, COFFEE, kind, {"x": 1}).json()["stored"] is True
    other = post(mock_http, MULTI, kind, {"x": 2})  # same key, another payload, another tenant: no conflict
    assert other.status_code == 200 and other.json()["stored"] is True
    assert mock_http.get(f"/ai/results/{kind}", headers=MULTI).json()["items"] == [{"x": 2}]


def test_the_same_key_for_another_result_kind_is_accepted(mock_http, kind):
    assert post(mock_http, COFFEE, kind + "-a", {"x": 1}).json()["stored"] is True
    other = post(mock_http, COFFEE, kind + "-b", {"x": 2})
    assert other.status_code == 200 and other.json()["stored"] is True


def test_without_a_key_nothing_is_deduplicated(mock_http, kind):
    for _ in range(2):
        assert mock_http.post(f"/ai/results/{kind}", json={"x": 1}, headers=COFFEE).json()["stored"] is True
