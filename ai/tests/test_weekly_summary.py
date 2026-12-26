"""Weekly summary (C-045): built only from the results this run published. SYNTHETIC data (planted events)."""

from __future__ import annotations

from dataclasses import replace

import pytest

from connect import i18n
from contracts.results import WeeklySummaryResult
from engines.action_plans.engine import ActionPlanEngine
from engines.anomaly.engine import AnomalyEngine
from engines.base import RunContext
from engines.menu_engineering.engine import MenuEngineeringEngine
from engines.root_cause.engine import RootCauseEngine
from engines.weekly_summary import engine as ws
from tests import test_alerts as t
from tests.test_anomaly import _snapshot as planted_snapshot

RECENT = [("fdx:RUH-01", "2024-08-24", 2, 0.35), ("fdx:JED-02", "2024-08-26", 1, 2.5),
          ("sq:DXB-07", "2024-08-25", 1, 0.3)]  # fmt: skip


@pytest.fixture(scope="module")
def world():
    snap = planted_snapshot(RECENT)
    anomaly = AnomalyEngine().run(RunContext(run_id="r", snapshot=snap, outputs={}))
    outputs = {"alerts": t._run(snap, {"anomaly": anomaly})}
    for name, eng in (("root_cause", RootCauseEngine()), ("action_plans", ActionPlanEngine()),
                      ("menu_engineering", MenuEngineeringEngine())):  # fmt: skip
        outputs[name] = eng.run(RunContext(run_id="r", snapshot=snap, outputs=dict(outputs)))
    return snap, outputs


def _run(snap, outputs, unpublished=()) -> ws.EngineOutput:
    ctx = RunContext(run_id="r", snapshot=snap, outputs=dict(outputs))
    ctx.unpublished.update(unpublished)
    return ws.WeeklySummaryEngine().run(ctx)


def test_one_summary_per_branch_and_the_network_from_published_results(world) -> None:
    snap, outputs = world
    res = WeeklySummaryResult.model_validate(_run(snap, outputs).result)
    assert [s.scope for s in res.scopes] == ["branch"] * 3 + ["network"]
    assert {x.kind for x in res.sources} == {"alerts", "root-causes", "action-plans", "menu-engineering"}
    assert (res.period.end - res.period.start).days == 6 and res.period.end == snap.window[1]
    alerts = outputs["alerts"].result["items"]
    for s in res.scopes:
        mine = [a for a in alerts if s.scope == "network" or a["branch_id"] == s.branch_id]
        line = next(x for x in s.lines if x.kind == "alerts")
        assert line.params["total"] == len(mine) and sorted(line.refs) == sorted(a["alert_id"] for a in mine)
        for x in s.lines:  # every text renders in both languages with its own params
            assert i18n.render(x.text_key, x.params, "en") and i18n.render(x.text_key, x.params, "ar")
    top = next(x for x in res.scopes[-1].lines if x.kind == "top_alert")
    assert top.params["severity"] == "high" or all(a["severity"] != "high" for a in alerts)


def test_no_number_of_its_own_and_unchecked_branches_say_so(world) -> None:
    snap, outputs = world
    doc = outputs["alerts"].result
    trimmed = {**doc, "items": [a for a in doc["items"] if a["branch_id"] != "sq:DXB-07"]}
    alerts = replace(outputs["alerts"], result=trimmed, data={"alerts": []})
    res = WeeklySummaryResult.model_validate(_run(snap, {**outputs, "alerts": alerts}).result)
    dxb = next(s for s in res.scopes if s.branch_id == "sq:DXB-07")
    # the fixture's alerts engine ran with the anomaly source only: the other types were not checked, so it is NOT
    # an all-clear (C-052); the full-coverage case is in test_engine_blockers_coverage.py
    assert [x.kind for x in dxb.lines][0] == "alerts_partial" and dxb.alerts_status == "partial"
    menu = next(x for x in dxb.lines if x.kind == "menu")
    scope = next(s for s in outputs["menu_engineering"].result["scopes"] if s["branch_id"] == "sq:DXB-07")
    assert menu.params == {
        "stars": scope["by_class"]["star"],
        "dogs": scope["by_class"]["dog"],
        "items": scope["active_items"],
    }


def test_a_result_that_was_not_delivered_is_left_out(world) -> None:
    snap, outputs = world
    res = WeeklySummaryResult.model_validate(_run(snap, outputs, {"root_cause", "menu_engineering"}).result)
    assert {x.kind for x in res.sources} == {"alerts", "action-plans"}
    assert not [x for s in res.scopes for x in s.lines if x.kind in ("top_cause", "menu")]
    assert _run(snap, outputs, {"alerts"}).status == "skipped"


def test_forecast_lines_come_from_the_screen_only_when_it_has_the_numbers(world) -> None:
    snap, outputs = world
    card = {"status": "available", "value": 11.5}
    scope = {
        "scope": "network",
        "branch_id": None,
        "next_7_net_sales": 7000.0,
        "vs_prior_7_pct": -8.2,
        "accuracy": card,
    }
    lines = ws.WeeklySummaryEngine._forecast_lines(scope)
    assert [x.kind for x in lines] == ["forecast_week", "accuracy"] and lines[0].params["direction"] == "below"
    assert lines[0].params["pct"] == 8.2 and lines[1].params == {"wape": 11.5}
    assert (
        ws.WeeklySummaryEngine._forecast_lines(
            {**scope, "next_7_net_sales": None, "accuracy": {"status": "collecting"}}
        )
        == []
    )
    assert (
        ws.WeeklySummaryEngine._forecast_lines(None) == []
        and ws.WeeklySummaryEngine._menu_lines({"active_items": 0}) == []
    )


def test_switch_off(world, monkeypatch) -> None:
    snap, outputs = world
    monkeypatch.setattr(ws, "ENABLED", False)
    assert _run(snap, outputs).status == "skipped"
