"""The fixtures fingerprint of golden v1 to v3 (never edited) covers the fake .NET answers as frozen, minus the few
fields the forecast branch added later (eval/agent_eval.py POST_FREEZE_FIELDS). These tests keep that list honest:
it drops only what it names, only at its empty or own value, and none of it changes what the assistant reads."""

import copy
import json
from typing import Any

from agent.tools.shaping import shape
from contracts.tools import UserContext
from eval.agent_eval import DEFAULT_CASES, POST_FREEZE_FIELDS, TENANT, fake_response, fixtures_fingerprint, frozen_view

SCOPE = {"branch_ids": "3,5,8", "period": "last_month", "compare_to": "this_month"}
USER = UserContext(
    tenant_id=TENANT,
    user_id="u1",
    role="manager",
    branch_ids=["3", "5", "8"],
    permissions=[],
    language="en",
    user_token="jwt",
)


def _keys(data: Any, out: set[str]) -> set[str]:
    if isinstance(data, dict):
        for k, v in data.items():
            out.add(k)
            _keys(v, out)
    elif isinstance(data, list):
        for v in data:
            _keys(v, out)
    return out


def test_the_list_is_exactly_these_fields_and_nothing_else_is_dropped():
    assert POST_FREEZE_FIELDS == {
        "/ai/results/forecasts": {"calendar_events": [], "calendar_status": None},
        "/ai/results/insights": {"tenant_id": TENANT},
    }
    for endpoint, dropped in POST_FREEZE_FIELDS.items():
        data = fake_response(endpoint, SCOPE)
        before, after = _keys(data, set()), _keys(frozen_view(endpoint, data), set())
        assert before - after == set(dropped), endpoint  # the fixture does carry them, and only they go
        assert after <= before


def test_a_dropped_field_with_another_value_is_not_dropped():
    data = fake_response("/ai/results/insights", SCOPE)
    other = copy.deepcopy(data)
    other["items"][-1]["items"][0]["tenant_id"] = "someone-else"
    assert frozen_view("/ai/results/insights", other) != frozen_view("/ai/results/insights", data)
    forecast = fake_response("/ai/results/forecasts", SCOPE)
    changed = copy.deepcopy(forecast)
    changed["items"][0]["points"][0]["calendar_events"] = [{"name": "eid"}]
    assert frozen_view("/ai/results/forecasts", changed) != frozen_view("/ai/results/forecasts", forecast)


def test_the_fingerprint_is_that_of_the_frozen_sets():
    manifest = json.loads((DEFAULT_CASES.parent / "MANIFEST.json").read_text(encoding="utf-8"))
    assert fixtures_fingerprint() == manifest["fixtures_sha256"]


def test_the_assistant_reads_none_of_the_dropped_calendar_fields():
    forecast = fake_response("/ai/results/forecasts", SCOPE)
    stripped = copy.deepcopy(forecast)
    for item in stripped["items"]:
        for point in item["points"]:
            point.pop("calendar_events"), point.pop("calendar_status")
    args = {"branch_id": "8", "horizon_days": 7}
    assert shape("get_forecast", args, forecast, USER) == shape("get_forecast", args, stripped, USER)


def test_insight_tenant_is_read_only_as_a_scope_check():
    insights = fake_response("/ai/results/insights", SCOPE)
    stripped = copy.deepcopy(insights)
    for run in stripped["items"]:
        for item in run["items"]:
            item.pop("tenant_id")
    mine = shape("get_insights", {}, insights, USER)
    assert mine.error is None and mine == shape("get_insights", {}, stripped, USER)  # same rows with or without it
    foreign = copy.deepcopy(insights)
    foreign["items"][-1]["items"][0]["tenant_id"] = "someone-else"
    assert shape("get_insights", {}, foreign, USER).error is not None  # another tenant's row is refused
