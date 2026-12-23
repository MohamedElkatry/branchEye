"""G3 + G5: the forecast tool matches the engine, and its result is shaped to fit the model's context.

The engine forecasts HORIZON_DAYS days per target; one real ForecastResult is ~69 KB (Phase 0 evidence
forecast-size.txt), mostly diagnostics the model does not need.
"""

import json
from typing import Any

import pytest

from agent.tools.catalog import BY_NAME
from agent.tools.shaping import shape
from contracts.results import TARGETS
from contracts.tools import UserContext
from engines.forecast.backtest import HORIZON_DAYS

ALL = UserContext(
    tenant_id="synthetic-full",
    user_id="u",
    role="area_manager",
    branch_ids=["B1", "B2", "B3"],
    permissions=["forecast.read"],
    user_token="jwt",
)


def test_forecast_tool_schema_matches_the_engine():
    props = BY_NAME["get_forecast"].input_schema["properties"]
    assert props["horizon_days"]["maximum"] == HORIZON_DAYS
    assert tuple(props["target"]["enum"]) == TARGETS and props["target"]["default"] == "net_sales"


@pytest.fixture(scope="module")
def real_result() -> dict[str, Any]:
    from engines.base import RunContext
    from engines.forecast.engine import ForecastEngine
    from tests.synthetic_tenant import snapshot

    out = ForecastEngine().run(RunContext(run_id="t", snapshot=snapshot(), outputs={}))
    assert out.status == "completed" and out.result
    return out.result


def user_for(result: dict[str, Any]) -> UserContext:
    branches = [b["branch_id"] for b in result["branches"]]
    return ALL.model_copy(update={"tenant_id": result["run"]["tenant_id"], "branch_ids": branches})


def test_a_real_forecast_is_shaped_small_with_label_intervals_and_no_diagnostics(real_result):
    shaped = shape(
        "get_forecast", {"target": "net_sales"}, {"kind": "forecasts", "items": [real_result]}, user_for(real_result)
    )
    assert shaped.error is None and shaped.status == "ok"
    text = json.dumps(shaped.data)
    assert len(text) < 12_000 < len(json.dumps(real_result))  # ~69 KB in, under the cap out
    assert shaped.data["validation_label"] == real_result["validation_label"]
    assert len(shaped.data["points"]) == len(real_result["points"])
    for raw, p in zip(real_result["points"], shaped.data["points"], strict=True):
        assert (p["point"], p.get("lower"), p.get("upper")) == (raw["point"], raw["lower"], raw["upper"])
    for leaked in ("provenance", "selection", "candidates", "quantiles", "output_hash"):
        assert leaked not in text
    assert any("not an official KPI" in n for n in shaped.notes)
    assert any("weekly total" in n for n in shaped.notes)


def test_horizon_and_branch_are_applied(real_result):
    u = user_for(real_result)
    branch = u.branch_ids[0]
    shaped = shape(
        "get_forecast", {"branch_id": branch, "horizon_days": 3, "target": "net_sales"}, {"items": [real_result]}, u
    )
    assert {p["branch_id"] for p in shaped.data["points"]} == {branch}
    assert {p["horizon_days"] for p in shaped.data["points"]} == {1, 2, 3}


def test_aov_never_carries_an_interval(real_result):
    aov = {
        **real_result,
        "target": "aov",
        "points": [
            {**p, "target": "aov", "lower": None, "upper": None, "interval_level": None} for p in real_result["points"]
        ],
    }
    shaped = shape("get_forecast", {"target": "aov"}, {"items": [aov]}, user_for(real_result))
    assert all("lower" not in p and "upper" not in p for p in shaped.data["points"])
    assert any("no interval" in n for n in shaped.notes)


def test_missing_target_is_no_data_not_zero(real_result):
    shaped = shape("get_forecast", {"target": "orders"}, {"items": [real_result]}, user_for(real_result))
    assert shaped.status == "no_data" and shaped.data["points"] == []
