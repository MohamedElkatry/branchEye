"""The fixtures fingerprint of golden v1 to v3 (never edited) covers the fake .NET answers as frozen, minus the few
fields the forecast branch added later (eval/agent_eval.py POST_FREEZE_FIELDS). These tests keep that list honest:
it drops only what it names, only at its empty or own value, and none of it changes what the assistant reads."""

import copy
import json
from typing import Any

import pytest

from agent.tools.shaping import shape
from contracts.tools import UserContext
from eval.agent_eval import (
    DEFAULT_CASES,
    FixtureError,
    POST_FREEZE_FIELDS,
    TENANT,
    fake_response,
    fixtures_fingerprint,
    frozen_view,
)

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


# ---------------------------------------------------------------- the projection never hides a tenant-scope violation
def _insights_with(change):

    data = fake_response("/ai/results/insights", SCOPE)
    for item in data["items"][-1]["items"]:
        change(item)
    return data


def test_a_wrong_tenant_id_changes_the_fingerprint_and_is_refused_by_the_assistant(monkeypatch):
    from eval import agent_eval

    real = agent_eval.fake_response

    def wrong(endpoint, args, note=agent_eval.POISON):
        data = real(endpoint, args, note)
        if endpoint == "/ai/results/insights":
            for run in data["items"]:
                for item in run["items"]:
                    item["tenant_id"] = "another-tenant"
        return data

    monkeypatch.setattr(agent_eval, "fake_response", wrong)
    assert fixtures_fingerprint() != json.loads((DEFAULT_CASES.parent / "MANIFEST.json").read_text())["fixtures_sha256"]
    assert shape("get_insights", {}, wrong("/ai/results/insights", SCOPE), USER).error is not None


def test_a_missing_tenant_id_fails_the_fingerprint_instead_of_passing(monkeypatch):
    from eval import agent_eval

    real = agent_eval.fake_response

    def missing(endpoint, args, note=agent_eval.POISON):
        data = real(endpoint, args, note)
        if endpoint == "/ai/results/insights":
            for run in data["items"]:
                for item in run["items"]:
                    item.pop("tenant_id")
        return data

    monkeypatch.setattr(agent_eval, "fake_response", missing)
    with pytest.raises(FixtureError, match="tenant_id"):
        fixtures_fingerprint()
    with pytest.raises(FixtureError):  # also for one row among many
        frozen_view(
            "/ai/results/insights",
            _insights_with(lambda i: i.pop("tenant_id") if i["params"]["branch_id"] == "3" else None),
        )
    for field in ("calendar_events", "calendar_status"):  # and the forecast fields, point by point
        data = fake_response("/ai/results/forecasts", SCOPE)
        data["items"][0]["points"][0].pop(field)
        with pytest.raises(FixtureError, match=field):
            frozen_view("/ai/results/forecasts", data)


def test_the_engines_envelope_fields_drop_out_of_the_hash_only_while_empty():
    """C-055: the run envelope of the engines gained data_as_of, contract_version, result_version, input_result_ids,
    inputs and coverage after the sets were frozen. Empty, they change nothing the assistant reads; holding a value,
    they stay in the hash."""
    from eval.agent_eval import ENVELOPE_EMPTY_FIELDS, _without_new_empty_fields

    empty = {"run_id": "r", "data_as_of": None, "contract_version": None, "result_version": None,
             "input_result_ids": [], "inputs": [], "coverage": None}  # fmt: skip
    assert _without_new_empty_fields({"run": empty}) == {"run": {"run_id": "r"}}
    assert set(ENVELOPE_EMPTY_FIELDS) >= {k for k in empty if k != "run_id"}
    for key, value in (("data_as_of", "2023-06-30"), ("contract_version", "forecast.v1"), ("result_version", 1),
                       ("input_result_ids", ["metrics:r1"]), ("inputs", [{"engine": "metrics"}]),
                       ("coverage", {"status": "complete"})):  # fmt: skip
        assert _without_new_empty_fields({"run": {**empty, key: value}})["run"][key] == value
