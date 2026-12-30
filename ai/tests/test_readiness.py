"""F-01 / N-01: a missing ML package must never look healthy or be served as a baseline.

The image once shipped without statsmodels: the forecast failed, yet /internal/health said "ok" and the run
answered 200. These tests hide a package the way a broken install would and check every layer:
the engine raises MissingDependencyError (never ModelError, which would serve seasonal naive),
health answers 503 naming the package, runs report an outcome other than "completed",
and with BE_REFUSE_RUNS_WHEN_NOT_READY on, runs are refused with 503 before any work.
"""

import dataclasses
import sys

import pytest
from fastapi.testclient import TestClient

import app.main as service
from app.readiness import missing_packages
from app.settings import Settings, get_settings
from clients.dotnet_client import DotNetClient
from connect.orchestrator import Orchestrator
from data.snapshot import build_snapshot
from data.quality import QualityReport
from engines.base import Engine, EngineOutput, MissingDependencyError, RunContext
from engines.forecast.baselines import ModelError
from engines.forecast.engine import ForecastEngine
from engines.registry import all_engines
from tests.runs_helper import run_and_wait

KEY = {"X-Internal-Key": "dev-internal-key"}


@pytest.fixture
def without_statsmodels(monkeypatch):
    """Make `import statsmodels...` fail as on an image without the ml extra (restored after the test)."""
    for name in list(sys.modules):
        if name == "statsmodels" or name.startswith("statsmodels."):
            monkeypatch.delitem(sys.modules, name)
    monkeypatch.setitem(sys.modules, "statsmodels", None)


@pytest.fixture
def api(tmp_path, monkeypatch, mock_http):
    """The AI service wired to the mock .NET backend, with a settings override per test."""

    def use(**settings):
        service.app.dependency_overrides[get_settings] = lambda: Settings(cache_dir=str(tmp_path), **settings)
        return TestClient(service.app)

    monkeypatch.setattr(
        service,
        "tenant_client",
        lambda s, tenant, token=None: DotNetClient(
            "http://mock", token or s.dotnet_service_token, page_size=20000, http=mock_http, tenant_id=tenant
        ),
    )
    yield use
    service.app.dependency_overrides.clear()


# ---------------------------------------------------------------- engines declare what they need
def test_forecast_declares_its_packages():
    assert set(ForecastEngine.packages) == {"statsmodels", "lightgbm", "sklearn"}


def test_readiness_names_the_missing_package(without_statsmodels):
    assert missing_packages(all_engines()) == {"forecast": ["statsmodels"]}


def test_readiness_is_empty_on_a_full_install():
    assert missing_packages(all_engines()) == {}


# ---------------------------------------------------------------- the engine fails loudly
def test_missing_package_raises_missing_dependency_not_model_error(snapshot, without_statsmodels):
    with pytest.raises(MissingDependencyError, match="statsmodels") as info:
        ForecastEngine().run(RunContext(run_id="run_r", snapshot=snapshot, outputs={}))
    assert not isinstance(info.value, ModelError)  # ModelError would quietly serve seasonal naive


def test_no_ml_publishes_nothing_even_when_only_baselines_would_run(mock_http, monkeypatch):
    """No ML = nothing published. The no-ML image once published a multi-POS forecast: its short histories only
    reach the baselines, so no ML package was ever imported and the engine completed."""
    multi = build_snapshot(
        DotNetClient("http://mock", "multi-pos-token", page_size=20000, http=mock_http, tenant_id="demo-multi-pos")
    )
    for package in ForecastEngine.packages:
        for name in list(sys.modules):
            if name == package or name.startswith(f"{package}."):
                monkeypatch.delitem(sys.modules, name)
        monkeypatch.setitem(sys.modules, package, None)
    with pytest.raises(MissingDependencyError):
        ForecastEngine().run(RunContext(run_id="run_r", snapshot=multi, outputs={}))


def test_orchestrator_marks_the_forecast_failed_and_publishes_nothing(snapshot, without_statsmodels):
    class Spy:
        posted: list = []

        def post_result(self, kind, payload):
            self.posted.append(kind)

    spy = Spy()
    report = Orchestrator(all_engines(), publisher=spy).run(snapshot, only=["forecast"], publish=True)
    assert report.status["forecast"] == "failed"
    # pre-launch 3 (A): the code only (the message can name a library path); /internal/health names the package
    assert report.warnings["forecast"] == ["engine forecast failed: DEPENDENCY_MISSING: MissingDependencyError"]
    assert "forecasts" not in spy.posted
    assert report.outcome == "partial"  # metrics completed, forecast failed


# ---------------------------------------------------------------- the run outcome
def _engine(name, result):
    class E(Engine):
        def run(self, ctx):
            if result == "boom":
                raise RuntimeError("boom")
            return EngineOutput(status=result)

    E.name = name
    E.requires = ("sales",)
    return E()


@pytest.mark.parametrize(
    ("results", "outcome"),
    [
        (["completed", "completed"], "completed"),
        (["completed", "skipped"], "completed"),
        (["completed", "boom"], "partial"),
        (["boom", "boom"], "failed"),
    ],
)
def test_outcome(snapshot, results, outcome):
    engines = [_engine(f"e{i}", r) for i, r in enumerate(results)]
    assert Orchestrator(engines).run(snapshot).outcome == outcome


def test_outcome_is_failed_when_the_quality_gate_blocks(snapshot):
    blocked = dataclasses.replace(snapshot, quality=QualityReport(errors=["sales-lines: broken"]))
    assert Orchestrator([_engine("e0", "completed")]).run(blocked).outcome == "failed"


# ---------------------------------------------------------------- the HTTP surface
def test_health_ok_on_a_full_install(api):
    r = api().get("/internal/health")
    assert r.status_code == 200 and r.json() == {"status": "ok"}


def test_health_is_503_and_names_the_missing_package(api, without_statsmodels):
    r = api().get(
        "/internal/health", headers=KEY
    )  # P2-7 (30 Dec 2026): details need the key; this case was written before, without one
    assert r.status_code == 503
    body = r.json()
    assert body["status"] == "not_ready" and body["missing"] == {"forecast": ["statsmodels"]}
    assert "statsmodels" in body["errors"]


# ---------------------------------------------------------------- installed but unusable (the real image, 16 Dec)
LIBGOMP = "libgomp.so.1: cannot open shared object file: No such file or directory"


@pytest.fixture
def lightgbm_cannot_load(monkeypatch):
    """lightgbm is installed, but its native library cannot load: python:3.12-slim lacked libgomp1."""
    import app.readiness as readiness

    real = readiness._import

    def fake(name):
        if name == "lightgbm":
            raise OSError(LIBGOMP)
        return real(name)

    monkeypatch.setattr(readiness, "_import", fake)


def test_readiness_catches_a_package_that_is_installed_but_cannot_load(lightgbm_cannot_load):
    from app.readiness import import_errors

    assert missing_packages(all_engines()) == {"forecast": ["lightgbm"]}
    assert "libgomp.so.1" in import_errors(all_engines())["forecast"]["lightgbm"]


def test_health_503_reports_the_native_library_error(api, lightgbm_cannot_load):
    r = api().get(
        "/internal/health", headers=KEY
    )  # P2-7 (30 Dec 2026): details need the key; this case was written before, without one
    assert r.status_code == 503
    assert r.json()["missing"] == {"forecast": ["lightgbm"]} and "libgomp.so.1" in r.json()["errors"]["lightgbm"]


def test_a_native_library_failure_is_a_missing_dependency_not_a_crash():
    from engines.base import requires_package

    with pytest.raises(MissingDependencyError, match="installed but cannot load: OSError: libgomp"):
        with requires_package("lightgbm"):
            raise OSError(LIBGOMP)


def test_run_reports_partial_not_ok_when_a_package_is_missing(api, without_statsmodels):
    r, state = run_and_wait(api(), KEY, {"tenant_id": "demo-coffee-chain", "engines": ["forecast"]})
    assert r.status_code == 202  # the 503 on runs waits for the .NET developer (flag off by default)
    body = state["result"]
    assert body["status"]["forecast"] == "failed" and body["outcome"] == "partial"


def test_run_outcome_completed_on_a_full_install(api):
    r, state = run_and_wait(api(), KEY, {"tenant_id": "demo-coffee-chain", "engines": ["metrics"]})
    assert r.status_code == 202 and state["result"]["outcome"] == "completed"


def test_run_refused_with_503_when_the_flag_is_on(api, without_statsmodels, monkeypatch):
    def no_dotnet(*args, **kwargs):
        raise AssertionError("a refused run must not call .NET")

    monkeypatch.setattr(service, "tenant_client", no_dotnet)
    r = api(refuse_runs_when_not_ready=True).post(
        "/internal/runs", headers=KEY, json={"tenant_id": "demo-coffee-chain"}
    )
    assert r.status_code == 503
    assert "statsmodels" in r.json()["detail"]


def test_flag_on_still_runs_engines_that_need_nothing_missing(api, without_statsmodels):
    r, state = run_and_wait(
        api(refuse_runs_when_not_ready=True), KEY, {"tenant_id": "demo-coffee-chain", "engines": ["metrics"]}
    )
    assert r.status_code == 202 and state["result"]["outcome"] == "completed"


def test_refuse_flag_is_off_by_default():
    assert Settings().refuse_runs_when_not_ready is False


def test_any_import_failure_is_a_missing_dependency_not_a_silent_fallback():
    """A numpy ABI mismatch raises ValueError at import. As a ValueError it would reach backtest_branch's
    `except ValueError` and the branch would quietly get seasonal naive (code review, Phase 0)."""
    from engines.base import requires_package

    with pytest.raises(MissingDependencyError, match="installed but cannot load: ValueError: numpy.dtype size changed"):
        with requires_package("statsmodels"):
            raise ValueError("numpy.dtype size changed, may indicate binary incompatibility")


# ---------------------------------------------------------------- C-010: every engine skipped (Phase 1 item 11)
def test_every_engine_skipped_is_nothing_to_do_on_the_report(snapshot):
    report = Orchestrator([_engine("e0", "skipped"), _engine("e1", "skipped")]).run(snapshot)
    assert report.nothing_to_do and report.outcome == "completed"  # the published value waits for .NET (C-010)
    assert not Orchestrator([_engine("e0", "completed"), _engine("e1", "skipped")]).run(snapshot).nothing_to_do


@pytest.mark.parametrize(("flag", "outcome"), [(False, "completed"), (True, "nothing_to_do")])
def test_run_outcome_nothing_to_do_only_behind_its_flag(api, monkeypatch, flag, outcome):
    monkeypatch.setattr(service, "all_engines", lambda: [_engine("e0", "skipped")])
    r, state = run_and_wait(api(outcome_nothing_to_do=flag), KEY, {"tenant_id": "demo-coffee-chain"})
    assert r.status_code == 202 and state["result"]["outcome"] == outcome
