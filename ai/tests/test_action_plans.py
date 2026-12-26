"""Action plans (C-043). SYNTHETIC data (planted events on the multi-POS mock): mechanics only."""

from __future__ import annotations

import pytest

from connect import i18n
from contracts.results import DRIVERS, ActionPlansResult
from engines.action_plans import engine as ap
from engines.anomaly.engine import AnomalyEngine
from engines.base import EngineOutput, RunContext
from engines.root_cause.engine import RootCauseEngine
from tests import test_alerts as t
from tests.test_anomaly import _snapshot as planted_snapshot

RECENT = [("fdx:RUH-01", "2024-08-24", 2, 0.35), ("fdx:JED-02", "2024-08-26", 1, 2.5),
          ("sq:DXB-07", "2024-08-25", 1, 0.3)]  # fmt: skip
LOW = [{"alert_type": "food_cost_pct_high", "branch_id": None, "threshold": 20.0, "enabled": True},
       {"alert_type": "waste_pct_high", "branch_id": None, "threshold": 1.0, "enabled": True}]  # fmt: skip


def _plans(snap, alerts: EngineOutput, with_causes: bool = True) -> tuple[EngineOutput, EngineOutput | None]:
    outputs = {"alerts": alerts}
    causes = None
    if with_causes:
        causes = RootCauseEngine().run(RunContext(run_id="r", snapshot=snap, outputs=dict(outputs)))
        outputs["root_cause"] = causes
    return ap.ActionPlanEngine().run(RunContext(run_id="r", snapshot=snap, outputs=outputs)), causes


@pytest.fixture(scope="module")
def planted():
    snap = planted_snapshot(RECENT)
    anomaly = AnomalyEngine().run(RunContext(run_id="r", snapshot=snap, outputs={}))
    alerts = t._run(snap, {"anomaly": anomaly})
    out, causes = _plans(snap, alerts)
    return snap, alerts, causes, out


@pytest.fixture(scope="module")
def costs():
    snap = t._snap(LOW)
    alerts = t._run(snap)
    out, causes = _plans(snap, alerts)
    return snap, alerts, causes, out


def test_every_alert_gets_a_draft_plan_with_a_check_on_each_action(planted) -> None:
    snap, alerts, causes, out = planted
    res = ActionPlansResult.model_validate(out.result)
    assert res.label == "draft" and res.alerts_run_id == alerts.result["run"]["run_id"]
    assert res.root_causes_run_id == causes.result["run"]["run_id"]
    assert [i.alert_id for i in res.items] == [a.alert_id for a in alerts.data["alerts"]]
    for item in res.items:
        assert item.label == "draft" and item.actions[-1].driver is None  # the alert's own action comes last
        assert [a.rank for a in item.actions] == list(range(1, len(item.actions) + 1))
        for act in item.actions:
            assert act.status == "draft" and act.check.window_days == ap.CHECK_DAYS
            assert act.check.check_after > snap.window[1]  # judged only on days after the snapshot
            for lang in ("en", "ar"):
                assert i18n.render(act.text_key, act.params, lang) and i18n.render(act.check.text_key, {
                    "metric": act.check.metric, "comparison": act.check.comparison, "target": act.check.target,
                    "window_days": act.check.window_days, "check_after": act.check.check_after}, lang)  # fmt: skip


def test_a_spike_keeps_the_gain_a_drop_recovers_it(planted) -> None:
    _, alerts, causes, out = planted
    by_alert = {i.alert_id: i for i in out.data["action_plans"]}
    kinds = {a.alert_id: a.type for a in alerts.data["alerts"]}
    spike = next(i for i in by_alert.values() if kinds[i.alert_id] == "sales_spike")
    drop = next(i for i in by_alert.values() if kinds[i.alert_id] == "sales_drop")
    assert any(a.text_key.endswith("_keep") and a.check.comparison == "above" for a in spike.actions)
    assert not any(a.text_key.endswith("_keep") for a in drop.actions)


def test_targets_are_copied_from_the_evidence_and_the_alert_never_invented(costs) -> None:
    _, alerts, causes, out = costs
    by_alert = {c.alert_id: c for c in causes.data["root_causes"]}
    for plan in out.data["action_plans"]:
        alert = next(a for a in alerts.data["alerts"] if a.alert_id == plan.alert_id)
        own = plan.actions[-1]
        assert own.check.target == alert.threshold and own.check.metric == alert.metric
        assert own.check.comparison == ("above" if alert.comparison == "below" else "below")
        for act, driver in zip(plan.actions[:-1], by_alert[plan.alert_id].drivers, strict=False):
            ev = driver.evidence[0] if driver.evidence else None
            if act.check.target is not None:
                assert ev is not None and act.check.target == ev.baseline
            if driver.driver == "persistent_level":
                assert act.check.comparison is None  # a standing level: review it, no target claimed


def test_ids_are_stable_across_runs_and_plans_degrade_without_root_causes(planted) -> None:
    snap, alerts, _, out = planted
    again, _ = _plans(snap, alerts)
    ids = [a.action_id for i in out.data["action_plans"] for a in i.actions]
    assert ids == [a.action_id for i in again.data["action_plans"] for a in i.actions] and len(set(ids)) == len(ids)
    bare, _ = _plans(snap, alerts, with_causes=False)
    assert bare.status == "completed" and bare.warnings and bare.result["root_causes_run_id"] is None
    assert all(len(i.actions) == 1 for i in bare.data["action_plans"])  # only the alert's own action


def test_every_driver_has_an_action_text_and_the_engine_can_be_switched_off(monkeypatch, planted) -> None:
    for d in DRIVERS:
        assert f"action.{d}" in i18n.MESSAGES or d in ("orders_change", "order_value_change", "product_contribution")
    monkeypatch.setattr(ap, "ENABLED", False)
    snap, alerts, _, _ = planted
    assert (
        ap.ActionPlanEngine().run(RunContext(run_id="r", snapshot=snap, outputs={"alerts": alerts})).status == "skipped"
    )


def test_review_fixes_spike_target_review_only_and_unpublished(planted) -> None:
    snap, alerts, causes, out = planted
    kinds = {a.alert_id: a for a in alerts.data["alerts"]}
    for plan in out.data["action_plans"]:
        for act in plan.actions:
            assert (act.check.comparison is None) == (act.check.target is None)  # never a target text without a target
            assert act.check.text_key != "action.check.target" or act.check.target is not None
        if kinds[plan.alert_id].type == "sales_spike":
            keep = next(a for a in plan.actions if a.text_key.endswith("_keep"))
            ev = next(d for c in causes.data["root_causes"] if c.alert_id == plan.alert_id for d in c.drivers
                      if f"action.{d.driver}_keep" == keep.text_key).evidence[0]  # fmt: skip
            assert keep.check.target == ev.value  # held at the spiked level
    ctx = RunContext(run_id="r", snapshot=snap, outputs={"alerts": alerts, "root_cause": causes})
    ctx.unpublished.add("root_cause")
    bare = ap.ActionPlanEngine().run(ctx)
    assert bare.result["root_causes_run_id"] is None and all(len(i.actions) == 1 for i in bare.data["action_plans"])
    ctx.unpublished.add("alerts")
    assert ap.ActionPlanEngine().run(ctx).status == "skipped"
    act = out.data["action_plans"][0].actions[-1]
    params = {"metric": act.check.metric, "comparison": act.check.comparison, "target": act.check.target,
              "window_days": 7, "check_after": act.check.check_after}  # fmt: skip
    assert "None" not in i18n.render(act.check.text_key, params, "ar")


def test_the_baseline_value_and_period_are_their_own_fields(costs) -> None:
    """P2-3 (C-064): where the measure stands when the plan starts (value, days), apart from the target."""
    _, alerts, causes, out = costs
    by_alert = {c.alert_id: c for c in causes.data["root_causes"]}
    seen = 0
    for plan in out.data["action_plans"]:
        alert = next(a for a in alerts.data["alerts"] if a.alert_id == plan.alert_id)
        own = plan.actions[-1].check
        assert own.baseline_value == alert.value and own.baseline_period == alert.period
        for act, driver in zip(plan.actions[:-1], by_alert[plan.alert_id].drivers, strict=False):
            ev = driver.evidence[0] if driver.evidence else None
            if ev is not None:
                assert act.check.baseline_value == ev.value and act.check.baseline_period == ev.period
                seen += 1
            assert act.check.baseline_value != act.check.target or act.check.target is None  # start is not the target
    assert seen
