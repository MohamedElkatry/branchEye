"""Forecast F5: versioning (config hash, library versions, output hash), the demo / validation label, publishing
to /ai/results/forecasts per tenant, reproducibility, and no LLM anywhere in the forecast pipeline."""

import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import pytest

from clients.dotnet_client import DotNetClient
from connect.orchestrator import Orchestrator
from contracts.results import ForecastResult
from data.snapshot import build_snapshot
from engines.base import RunContext
from engines.forecast import selection, versioning
from engines.forecast.engine import ForecastEngine
from engines.forecast.models import SEASONAL_NAIVE
from engines.registry import all_engines

AI = Path(__file__).resolve().parents[1]
DEMO = "DEMO DATA — NOT PRODUCTION VALIDATED"


@pytest.fixture(scope="module", autouse=True)
def _fast_engine():
    saved = ForecastEngine.evaluated_models
    ForecastEngine.evaluated_models = (SEASONAL_NAIVE,)
    yield
    ForecastEngine.evaluated_models = saved


def _run(snapshot):
    return ForecastEngine().run(RunContext(run_id="run_f5", snapshot=snapshot, outputs={}))


# ---------------------------------------------------------------- label
@pytest.mark.parametrize(
    ("origin", "label"),
    [
        ("demo", DEMO),
        ("synthetic", DEMO),
        ("DEMO", DEMO),
        ("production", "NOT PRODUCTION VALIDATED"),
        (None, "DATA ORIGIN UNKNOWN — NOT PRODUCTION VALIDATED"),
        ("something-new", "DATA ORIGIN UNKNOWN — NOT PRODUCTION VALIDATED"),
    ],
)
def test_validation_label(origin, label):
    assert versioning.validation_label(origin)[1] == label


def test_demo_results_are_labelled_and_never_production_validated(snapshot):
    out = _run(snapshot)
    res = ForecastResult.model_validate(out.result)
    assert res.data_origin == "demo" and res.validation_label == DEMO and res.production_validated is False
    assert out.warnings[0] == DEMO


def test_unknown_origin_is_labelled_as_unknown(snapshot):
    caps = snapshot.capabilities.model_copy(update={"data_origin": None})
    res = ForecastResult.model_validate(_run(replace(snapshot, capabilities=caps)).result)
    assert res.data_origin == "unknown" and "DATA ORIGIN UNKNOWN" in (res.validation_label or "")
    assert res.production_validated is False


# ---------------------------------------------------------------- versioning and traceability
def test_every_branch_stores_model_version_cutoff_hash_and_metrics(snapshot):
    res = ForecastResult.model_validate(_run(snapshot).result)
    assert res.provenance.config_hash == versioning.config_hash()
    assert {"python", "numpy", "pandas", "statsmodels", "scikit-learn", "lightgbm"} <= set(res.provenance.libraries)
    for b in res.branches:
        assert b.model and b.model_version == f"{b.model}@{ForecastEngine.version}"
        assert b.training_cutoff is not None and len(b.training_data_hash or "") == 64
        assert b.backtests and all(bt.selection_mase is not None for bt in b.backtests)
        assert b.selection is not None and b.intervals is not None


def test_output_hash_covers_branches_and_points(snapshot):
    result = _run(snapshot).result
    assert result["output_hash"] == versioning.output_hash(result)
    tampered = {**result, "points": [{**result["points"][0], "point": 0.0}, *result["points"][1:]]}
    assert versioning.output_hash(tampered) != result["output_hash"]


def test_same_snapshot_same_config_gives_the_same_output(snapshot):
    a, b = _run(snapshot).result, _run(snapshot).result
    assert a["output_hash"] == b["output_hash"] and a["provenance"] == b["provenance"]


def test_any_rule_change_changes_the_config_hash(monkeypatch):
    before = versioning.config_hash()
    monkeypatch.setattr(selection, "MIN_WIN_SHARE", 0.6)
    assert versioning.config_hash() != before


# ---------------------------------------------------------------- publishing
def test_orchestrator_publishes_to_results_forecasts_per_tenant(mock_http):
    coffee = DotNetClient("http://mock", "test-token", page_size=20000, http=mock_http)
    multi = DotNetClient("http://mock", "multi-pos-token", page_size=20000, http=mock_http, tenant_id="demo-multi-pos")
    for client in (coffee, multi):
        report = Orchestrator(all_engines(), publisher=client).run(
            build_snapshot(client), only=["forecast"], publish=True
        )
        assert report.status["forecast"] == "completed"
    for token, tenant, branches in (
        ("test-token", "demo-coffee-chain", {"3", "5", "8"}),
        ("multi-pos-token", "demo-multi-pos", {"fdx:RUH-01", "fdx:JED-02", "sq:DXB-07"}),
    ):
        items = mock_http.get("/ai/results/forecasts", headers={"Authorization": f"Bearer {token}"}).json()["items"]
        latest = ForecastResult.model_validate(items[-1])
        assert latest.run.tenant_id == latest.provenance.tenant_id == tenant
        assert {b.branch_id for b in latest.branches} == branches and latest.validation_label == DEMO
        assert all(ForecastResult.model_validate(i).run.tenant_id == tenant for i in items)  # no mixing


# ---------------------------------------------------------------- no LLM in the pipeline
def test_the_forecast_pipeline_never_imports_an_llm():
    code = (
        "import sys, engines.forecast.engine, engines.forecast.candidates; "
        "bad = sorted(m for m in sys.modules if m.split('.')[0] in "
        "('agent', 'anthropic', 'openai', 'transformers', 'llama_cpp', 'vllm')); print(bad)"
    )
    out = subprocess.run([sys.executable, "-c", code], cwd=AI, capture_output=True, text=True, check=True)
    assert out.stdout.strip() == "[]"
    for path in (AI / "engines" / "forecast").glob("*.py"):
        text = path.read_text()
        assert "from agent" not in text and "import agent" not in text, path.name
