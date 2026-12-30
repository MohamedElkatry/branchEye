"""P1-1 (30 Dec 2026 review): outside dev, a run reads and publishes a tenant's data only with the short-lived token
.NET issued for that tenant and run (DOTNET_INTEGRATION.md section 7). The shared BE_DOTNET_SERVICE_TOKEN is a dev
convenience: it is never the fallback in production, where one leaked value would open every tenant. A run without its
own token is refused at once with the closed code `service_token_missing`, and no token is echoed in an answer or a log
line."""

from __future__ import annotations

import logging

import pytest
from fastapi.testclient import TestClient

import app.main as main
from app.main import RUN_REFUSALS, SERVICE_TOKEN_INVALID, SERVICE_TOKEN_MISSING, MissingServiceToken, tenant_client
from app.settings import Settings

STRONG = "k" * 40
SHARED = "shared-token-that-must-never-be-used-in-prod"


def _client(settings: Settings) -> TestClient:
    main.app.dependency_overrides[main.get_settings] = lambda: settings
    return TestClient(main.app)


@pytest.fixture(autouse=True)
def _clear_overrides():
    yield
    main.app.dependency_overrides.clear()


@pytest.mark.parametrize("environment", ["prod", "test"])
@pytest.mark.parametrize("body", [{}, {"service_token": None}, {"service_token": ""}, {"service_token": "   "}])
def test_a_run_without_its_own_token_is_refused_outside_dev(environment, body, tmp_path, caplog):
    settings = Settings(
        environment=environment, internal_api_key=STRONG, dotnet_service_token=SHARED, cache_dir=str(tmp_path)
    )
    with caplog.at_level(logging.DEBUG):
        r = _client(settings).post(
            "/internal/runs", headers={"X-Internal-Key": STRONG}, json={"tenant_id": "demo-multi-pos", **body}
        )
    assert r.status_code == 400
    assert r.json()["detail"].startswith(f"{SERVICE_TOKEN_MISSING}:")
    assert SHARED not in r.text and SHARED not in caplog.text and STRONG not in r.text


@pytest.mark.parametrize("environment", ["prod", "test"])
def test_the_client_never_falls_back_to_the_shared_token_outside_dev(environment):
    settings = Settings(environment=environment, internal_api_key=STRONG, dotnet_service_token=SHARED)
    for token in (None, "", "  "):
        with pytest.raises(MissingServiceToken) as refused:
            tenant_client(settings, "demo-multi-pos", token)
        assert SHARED not in str(refused.value)


def test_a_run_token_is_used_as_sent_in_production():
    settings = Settings(environment="prod", internal_api_key=STRONG, dotnet_service_token=SHARED)
    with tenant_client(settings, "demo-multi-pos", "per-run-token") as client:
        assert client.service_token == "per-run-token"


def test_dev_keeps_the_shared_token_as_a_convenience():
    settings = Settings(environment="dev")
    with tenant_client(settings, "demo-coffee-chain") as client:
        assert client.service_token == settings.dotnet_service_token


def test_a_prod_run_with_its_own_token_is_accepted(tmp_path):
    settings = Settings(
        environment="prod", internal_api_key=STRONG, dotnet_service_token=SHARED, cache_dir=str(tmp_path)
    )
    r = _client(settings).post(
        "/internal/runs",
        headers={"X-Internal-Key": STRONG},
        json={
            "tenant_id": "demo-multi-pos",
            "service_token": "multi-pos-token",
            "engines": ["metrics"],
            "publish": False,
        },
    )
    assert r.status_code == 202, r.text
    assert "multi-pos-token" not in r.text


def test_the_refusal_code_is_in_the_closed_set():
    assert SERVICE_TOKEN_MISSING in RUN_REFUSALS


# code-review of this change (30 Dec): a token is never echoed, whatever its shape
@pytest.mark.parametrize("bad", ["abc\r\nX-Evil: 1", "tok en", "tök", "a\x00b"])
def test_a_malformed_token_is_refused_without_echo(bad, tmp_path):
    settings = Settings(environment="prod", internal_api_key=STRONG, cache_dir=str(tmp_path))
    r = _client(settings).post(
        "/internal/runs", headers={"X-Internal-Key": STRONG}, json={"tenant_id": "demo-multi-pos", "service_token": bad}
    )
    assert r.status_code == 400 and r.json()["detail"].startswith(f"{SERVICE_TOKEN_INVALID}:")
    assert bad not in r.text and "abc" not in r.text


def test_a_token_is_trimmed_before_use():
    settings = Settings(environment="prod", internal_api_key=STRONG)
    with tenant_client(settings, "demo-multi-pos", "  per-run.token_1~+/=  ") as client:
        assert client.service_token == "per-run.token_1~+/="


@pytest.mark.parametrize(
    ("path", "body", "secret"),
    [
        (
            "/internal/runs",
            {"service_token": "tenant-secret-token-123", "engines": "not-a-list"},
            "tenant-secret-token-123",
        ),
        ("/internal/chat", {"message": "hi", "user": {"user_token": "jwt-secret-456"}}, "jwt-secret-456"),
    ],
)
def test_a_422_never_echoes_the_request_body(path, body, secret, tmp_path):
    settings = Settings(environment="prod", internal_api_key=STRONG, cache_dir=str(tmp_path))
    r = _client(settings).post(path, headers={"X-Internal-Key": STRONG}, json=body)
    assert r.status_code == 422
    assert secret not in r.text
    assert all(set(e) <= {"loc", "msg", "type"} for e in r.json()["detail"])
