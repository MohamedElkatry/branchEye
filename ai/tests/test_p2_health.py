"""P2-7 (30 Dec 2026 review): /internal/health needs no key (the container's health probe has none), so its answer
without a valid X-Internal-Key is the status only. Which packages are missing and why (exception text that can name
a library path or a file) is shown only with the key."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import app.main as service
from app.settings import Settings, get_settings

STRONG = "k" * 40
LEAK = "/opt/venv/lib/python3.12/site-packages/lightgbm/lib_lightgbm.so: cannot open shared object file"


@pytest.fixture
def broken(monkeypatch):
    monkeypatch.setattr(service, "import_errors", lambda engines: {"forecast": {"lightgbm": f"OSError: {LEAK}"}})


@pytest.fixture
def client(tmp_path):
    service.app.dependency_overrides[get_settings] = lambda: Settings(
        environment="prod", internal_api_key=STRONG, cache_dir=str(tmp_path)
    )
    yield TestClient(service.app)
    service.app.dependency_overrides.clear()


@pytest.mark.parametrize("headers", [{}, {"X-Internal-Key": "wrong"}, {"X-Internal-Key": STRONG[:-1]}])
def test_without_a_valid_key_health_says_the_status_only(client, broken, headers):
    r = client.get("/internal/health", headers=headers)
    assert r.status_code == 503 and r.json() == {"status": "not_ready"}
    assert "lightgbm" not in r.text and "site-packages" not in r.text


def test_with_the_key_health_names_the_package_and_why(client, broken):
    r = client.get("/internal/health", headers={"X-Internal-Key": STRONG})
    assert r.status_code == 503
    body = r.json()
    assert body["status"] == "not_ready" and body["missing"] == {"forecast": ["lightgbm"]}
    assert LEAK in body["errors"]["lightgbm"]


def test_a_healthy_service_answers_ok_with_or_without_the_key(client, monkeypatch):
    monkeypatch.setattr(service, "import_errors", lambda engines: {})
    monkeypatch.setattr(service, "calendar_config_error", lambda: None)
    for headers in ({}, {"X-Internal-Key": STRONG}):
        r = client.get("/internal/health", headers=headers)
        assert r.status_code == 200 and r.json() == {"status": "ok"}


def test_the_built_in_key_shows_no_detail_outside_dev(tmp_path, broken):
    from app.settings import DEV_INTERNAL_KEY

    service.app.dependency_overrides[get_settings] = lambda: Settings(
        environment="test", internal_api_key=DEV_INTERNAL_KEY, cache_dir=str(tmp_path)
    )
    try:
        r = TestClient(service.app).get("/internal/health", headers={"X-Internal-Key": DEV_INTERNAL_KEY})
    finally:
        service.app.dependency_overrides.clear()
    assert r.status_code == 503 and r.json() == {"status": "not_ready"}


def test_keys_compare_by_digest_so_length_does_not_matter():
    from app.main import same_key

    assert same_key(STRONG, STRONG) and not same_key(STRONG[:-1], STRONG) and not same_key("", STRONG)
