"""Action plans (C-043): recommended actions per current alert and how to check each worked, published to
POST /ai/results/action-plans as one ActionPlansResult. Feeds the Alert details' "Recommended Action Plan" tab.

    BE_ACTION_PLANS   "1" (default): on. "0": skipped.

DRAFTS ONLY (label `draft`): nothing is executed, sent or ordered; a manager accepts, edits or drops each step in .NET.
Deterministic templates, no LLM. One action per root-cause driver (C-042, most likely first), then one action for the
alert itself. Every action carries a check: a metric, a target and the day from which it can be judged:
  - a driver's action: the driver's own measure back at its earlier level (its evidence baseline), e.g. the unit cost
    of the product, waste cost per day of the item, orders per day
  - the alert's action: the alert's metric back on the right side of its threshold over the next CHECK_DAYS days
Numbers in the params and targets are copied from the alert and its drivers: never recomputed, never invented.
"""

from __future__ import annotations

import os
from datetime import date, timedelta
from typing import Literal

from contracts.common import Period
from contracts.results import (
    ActionCheck,
    ActionPlansResult,
    Alert,
    AlertActionPlan,
    AlertRootCause,
    Driver,
    EngineRun,
    PlanAction,
)
from contracts.signals import _digest
from engines.base import Engine, EngineOutput, RunContext

ENABLED = os.environ.get("BE_ACTION_PLANS", "1").strip() != "0"
CHECK_DAYS = 7
MAX_ACTIONS = 4  # driver actions per alert; the alert's own action comes after them
# driver -> which way its measure must move back for the action to have worked
BACK: dict[str, Literal["above", "below"] | None] = {
    "orders_change": "above", "order_value_change": "above", "product_contribution": "above", "channel_shift": None,
    "price_change": "below", "branch_trend": "above", "substitution": None, "unit_cost_up": "below",
    "unit_price_down": "above", "mix_shift": "below", "discounts_up": "below", "waste_item": "below",
    "waste_reason": "below", "sales_down": "above", "forecast_over": "below", "forecast_under": "above",
    "level_shift": None, "data_gap": "below", "persistent_level": None, "calendar_season": None,
}  # fmt: skip
SPIKE_FLIP = {"orders_change", "order_value_change", "product_contribution"}  # for a spike the action is to keep it


class ActionPlanEngine(Engine):
    name = "action_plans"
    version = "0.1.0"
    depends_on = ("alerts",)
    optional_deps = ("root_cause",)
    requires = ("sales",)
    result_kind = "action-plans"

    def run(self, ctx: RunContext) -> EngineOutput:
        if not ENABLED:
            return EngineOutput(status="skipped", warnings=["action_plans: off (BE_ACTION_PLANS=0)"])
        up = ctx.upstream("alerts")
        if up is None or up.result is None:  # refused (another snapshot or day, C-055) or not available
            why = ctx.rejected.get("alerts", "not available")
            return EngineOutput(status="skipped", warnings=[f"action_plans: the alerts input was not used ({why})"])
        if "alerts" in ctx.unpublished:  # plans for alerts .NET never received would point at nothing
            return EngineOutput(status="skipped", warnings=["action_plans: the alerts result was not published"])
        alerts: list[Alert] = up.data.get("alerts", [])
        rc = None if "root_cause" in ctx.unpublished else ctx.upstream("root_cause")
        causes: dict[str, AlertRootCause] = {c.alert_id: c for c in (rc.data.get("root_causes", []) if rc else [])}
        snap = ctx.snapshot
        as_of = snap.window[1]
        items = [self._plan(a, causes.get(a.alert_id), as_of) for a in alerts]
        warnings = [] if rc is not None else ["action_plans: no root causes this run; alert-level actions only"]
        result = ActionPlansResult(
            run=EngineRun(run_id=ctx.run_id, tenant_id=snap.tenant_id, engine_name=self.name,
                          engine_version=self.version, input_snapshot_id=snap.snapshot_id,
                          period=Period(start=snap.window[0], end=snap.window[1]), warnings=warnings),
            alerts_run_id=up.result["run"]["run_id"],
            root_causes_run_id=rc.result["run"]["run_id"] if rc is not None and rc.result else None,
            items=items,
            data_origin=snap.capabilities.data_origin or "unknown",
        )  # fmt: skip
        return EngineOutput(data={"action_plans": items}, result=result.model_dump(mode="json"), warnings=warnings)

    def _plan(self, a: Alert, cause: AlertRootCause | None, as_of: date) -> AlertActionPlan:
        after = as_of + timedelta(days=1)  # judged over the CHECK_DAYS days from the day after the snapshot
        actions: list[PlanAction] = []
        for d in (cause.drivers if cause else [])[:MAX_ACTIONS]:
            actions.append(self._driver_action(a, d, after))
        actions.append(self._alert_action(a, after))
        actions = [x.model_copy(update={"rank": i}) for i, x in enumerate(actions, 1)]
        return AlertActionPlan(alert_id=a.alert_id, alert_type=a.type, branch_id=a.branch_id, product_id=a.product_id,
                               actions=actions)  # fmt: skip

    @staticmethod
    def _id(a: Alert, key: str) -> str:
        return "act_" + _digest({"alert": a.alert_id, "action": key})

    def _driver_action(self, a: Alert, d: Driver, after: date) -> PlanAction:
        spike = a.type == "sales_spike" and d.driver in SPIKE_FLIP
        key = f"{d.driver}_keep" if spike else d.driver
        ev = d.evidence[0] if d.evidence else None
        back = BACK.get(d.driver)
        if spike and back:
            back = "above"  # keep the higher level
        if d.driver == "data_gap":
            target: float | None = 0.0
        elif ev is not None and back is not None:
            target = ev.value if spike else ev.baseline  # a spike is kept at the spiked level, not its old baseline
        else:
            target = None
        if target is None:
            back = None  # no target to compare with: review only
        check = ActionCheck(
            metric=ev.metric if ev else a.metric,
            comparison=back,
            target=target,
            baseline_value=(ev.value if ev else a.value),  # where the measure stands now: the plan's starting level
            baseline_period=(ev.period if ev else None),
            unit=ev.unit if ev else a.unit,
            product_id=ev.product_id if ev else None,
            item_id=ev.item_id if ev else None,
            window_days=CHECK_DAYS,
            check_after=after,
            text_key=f"action.check.{'target' if back else 'review'}",
        )  # fmt: skip
        subject = str(d.params.get("product_id") or d.params.get("key") or "")  # two drivers of one kind differ by it
        return PlanAction(action_id=self._id(a, f"{key}:{subject}"), rank=1, text_key=f"action.{key}", params={**d.params},
                          driver=d.driver, check=check)  # fmt: skip

    def _alert_action(self, a: Alert, after: date) -> PlanAction:
        back: Literal["above", "below"] = "above" if a.comparison == "below" else "below"
        check = ActionCheck(metric=a.metric, comparison=back, target=a.threshold, baseline_value=a.value, baseline_period=a.period, unit=a.unit, product_id=a.product_id,
                            window_days=CHECK_DAYS, check_after=after, text_key="action.check.alert")  # fmt: skip
        return PlanAction(action_id=self._id(a, "alert"), rank=1, text_key=f"action.alert.{a.type}",
                          params={"value": a.value, "threshold": a.threshold, **({"product_id": a.product_id}
                                  if a.product_id else {})}, driver=None, check=check)  # fmt: skip
