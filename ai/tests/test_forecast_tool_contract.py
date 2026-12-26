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


# ---------------------------------------------------------------- row cap (pre-launch item 2)
from agent.tools.shaping import MAX_FORECAST_ROWS, size_of  # noqa: E402
from contracts.tools import UserContext  # noqa: E402


def synthetic_forecast(branches: int, days: int = 28) -> dict:
    ids = [f"B{i:02d}" for i in range(branches)]
    return {
        "target": "net_sales",
        "unit": "money",
        "currency": "SAR",
        "horizon_days": days,
        "run": {"created_at": "2027-01-01T00:00:00Z"},
        "branches": [{"branch_id": b, "status": "forecast", "model": "seasonal_naive"} for b in ids],
        "points": [
            {
                "branch_id": b,
                "date": f"2027-01-{h + 1:02d}" if h < 31 else "2027-02-01",
                "horizon_days": h,
                "point": 12345.67 + h,
                "lower": 11000.12,
                "upper": 13000.98,
                "interval_level": 0.8,
            }
            for b in ids
            for h in range(1, days + 1)
        ],
    }


def scope(n: int) -> UserContext:
    return UserContext(
        tenant_id="t", user_id="u", role="owner", branch_ids=[f"B{i:02d}" for i in range(n)],
        permissions=["forecast.read"], language="en", user_token="jwt",
    )  # fmt: skip


def test_no_row_past_the_engine_horizon_even_if_the_result_holds_more():
    shaped = shape("get_forecast", {"target": "net_sales"}, {"items": [synthetic_forecast(1, 28)]}, scope(1))
    assert max(p["horizon_days"] for p in shaped.data["points"]) == 14
    assert len(shaped.data["points"]) == 14 and shaped.status == "ok"


def test_many_branches_get_fewer_days_each_and_the_note_says_so():
    shaped = shape("get_forecast", {"target": "net_sales"}, {"items": [synthetic_forecast(10)]}, scope(10))
    points = shaped.data["points"]
    assert len(points) <= MAX_FORECAST_ROWS and {p["branch_id"] for p in points} == {f"B{i:02d}" for i in range(10)}
    assert max(p["horizon_days"] for p in points) == 7 and shaped.data["horizon_days"] == 7
    assert shaped.status == "partial" and any("first 7 days" in n for n in shaped.notes)
    assert size_of(shaped.data) < 12_000  # fits the gateway's result limit instead of being refused


def test_more_branches_than_rows_keeps_one_day_for_the_first_and_names_the_rest():
    shaped = shape("get_forecast", {"target": "net_sales"}, {"items": [synthetic_forecast(75, 2)]}, scope(75))
    points = shaped.data["points"]
    assert len(points) == MAX_FORECAST_ROWS and {p["horizon_days"] for p in points} == {1}
    assert shaped.status == "partial" and shaped.missing == []  # they have forecasts: not "no forecast"
    assert any("B74" in n and "left out" in n for n in shaped.notes)
    assert all(b["branch_id"] not in ("B70", "B74") for b in shaped.data["branches"])


def test_duplicate_rows_for_one_day_count_once():
    result = synthetic_forecast(1, 3)
    result["points"] += [dict(result["points"][0], point=1.0)]
    shaped = shape("get_forecast", {"target": "net_sales"}, {"items": [result]}, scope(1))
    assert [p["horizon_days"] for p in shaped.data["points"]] == [1, 2, 3]


def test_points_without_a_matching_branch_summary_are_not_short_history():
    result = synthetic_forecast(1, 3)
    result["branches"] = []
    shaped = shape("get_forecast", {"target": "net_sales"}, {"items": [result]}, scope(1))
    assert shaped.status == "ok" and len(shaped.data["points"]) == 3
