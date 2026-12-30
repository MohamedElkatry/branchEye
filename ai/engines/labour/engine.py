"""Labour (C-070): staff needed per hour for the forecast days against each branch's usual staffing, published to
POST /ai/results/labour. A suggestion, never a roster (shift scheduling needs employees, roles and wages: not sent).

    BE_LABOUR   "1": on. Default "0": skipped (the labour-hours table is optional and not sent by .NET yet).

Per branch with labour hours on at least MIN_LABOUR_DAYS of its own trading days in the last WINDOW_DAYS final days (else
`no_labour_data`, nothing invented; the same rule as peak hours, C-061):
  productivity     the 75th percentile of orders per labour hour over the window (the branch's own good hours)
  expected orders  the orders forecast (C-002) for each of the next HORIZON_DAYS days; without it, the net-sales
                   forecast / the branch's average order value over the window (`orders_basis: sales_over_aov`)
  hourly shape     each weekday's share of the day's orders by hour, over the window
  staff needed     ceil(expected orders in the hour / productivity), for every hour the branch trades
  staff typical    the average staff on shift at that weekday-hour over the window (null when none was recorded)
  gap              typical - needed: at most -UNDER_GAP is understaffed, at least OVER_GAP is overstaffed
No forecast at all: `no_forecast`.
"""

from __future__ import annotations

import math
import os

import pandas as pd

from contracts.common import Period
from contracts.planned_results import LabourBranch, LabourResult, StaffDay, StaffHour
from contracts.results import EngineRun
from engines.base import Engine, EngineOutput, RunContext
from engines.rounding import r as _round

WINDOW_DAYS = 56
HORIZON_DAYS = 7
MIN_LABOUR_DAYS = 14
PRODUCTIVITY_QUANTILE = 0.75
UNDER_GAP = 1.0  # one person short in an hour
OVER_GAP = 2.0  # two people more than needed in an hour


def enabled() -> bool:
    return os.environ.get("BE_LABOUR", "0").strip() == "1"


class LabourEngine(Engine):
    name = "labour"
    version = "0.1.1"  # only the branch's own complete days; exactly enough staff is enough
    depends_on = ("forecast",)
    optional_deps = ()
    requires = ("labour_hours",)
    result_kind = "labour"

    def run(self, ctx: RunContext) -> EngineOutput:
        if not enabled():
            return EngineOutput(status="skipped", warnings=["labour: off (BE_LABOUR is not 1)"])
        snap = ctx.snapshot
        fc = ctx.upstream("forecast")
        sales_fc, orders_fc = self._forecasts(fc)
        h = ctx.marts.branch_hourly.assign(branch_id=lambda d: d["branch_id"].astype(str))
        h = h.merge(ctx.marts.own_days(WINDOW_DAYS)[["branch_id", "business_date"]])
        branches = sorted(ctx.marts.complete_until)
        out = [self._branch(b, h[h["branch_id"] == b], sales_fc, orders_fc) for b in branches]
        result = LabourResult(
            run=EngineRun(run_id=ctx.run_id, tenant_id=snap.tenant_id, engine_name=self.name,
                          engine_version=self.version, input_snapshot_id=snap.snapshot_id,
                          period=Period(start=snap.window[0], end=snap.window[1])),
            horizon_days=HORIZON_DAYS, branches=out, data_origin=snap.capabilities.data_origin or "unknown",
        )  # fmt: skip
        return EngineOutput(data={"labour": out}, result=result.model_dump(mode="json"))

    @staticmethod
    def _forecasts(fc: EngineOutput | None) -> tuple[pd.DataFrame | None, pd.DataFrame | None]:
        if fc is None:
            return None, None
        sales = fc.data.get("daily")
        if sales is not None and not sales.empty:
            sales = sales.assign(branch_id=sales["branch_id"].astype(str), date=pd.to_datetime(sales["date"]))
            sales = sales[sales["horizon_days"] <= HORIZON_DAYS] if "horizon_days" in sales else sales
        orders = None
        for kind, payload in fc.extra_results:
            if kind == "forecasts" and payload.get("target") == "orders" and payload.get("points"):
                o = pd.DataFrame(payload["points"])
                o = o.assign(branch_id=o["branch_id"].astype(str), date=pd.to_datetime(o["date"]))
                orders = o[o["horizon_days"] <= HORIZON_DAYS] if "horizon_days" in o else o
        return sales, orders

    def _branch(
        self, b: str, h: pd.DataFrame, sales_fc: pd.DataFrame | None, orders_fc: pd.DataFrame | None
    ) -> LabourBranch:
        has_labour = "labour_hours" in h and h["labour_hours"].notna().any()
        labour_days = int(h.loc[h["labour_hours"].notna(), "business_date"].nunique()) if has_labour else 0
        if labour_days < MIN_LABOUR_DAYS:
            return LabourBranch(branch_id=b, status="no_labour_data", labour_days=labour_days)
        expected, basis = self._expected(b, h, sales_fc, orders_fc)
        if expected is None or expected.empty:
            return LabourBranch(branch_id=b, status="no_forecast", labour_days=labour_days)
        rate = h["orders_per_labour_hour"].replace([float("inf")], float("nan")).dropna()
        rate = rate[rate > 0]
        if rate.empty:
            return LabourBranch(branch_id=b, status="no_labour_data", labour_days=labour_days)
        target = float(rate.quantile(PRODUCTIVITY_QUANTILE))
        traded = h[h["orders"] > 0]
        per_day = traded.groupby(["dow", "business_date"])["orders"].sum()
        by_dow_hour = traded.groupby(["dow", "hour"])["orders"].sum()
        share = by_dow_hour / per_day.groupby("dow").sum().reindex(by_dow_hour.index.get_level_values("dow")).to_numpy()
        staff = h.dropna(subset=["staff_on_shift"]).groupby(["dow", "hour"])["staff_on_shift"].mean()
        days: list[StaffDay] = []
        for day, orders in expected.items():
            dow = int(pd.Timestamp(day).day_of_week)
            hours: list[StaffHour] = []
            if dow in share.index.get_level_values("dow"):
                for hour, s in share.loc[dow].items():
                    exp = float(orders) * float(s)
                    need = math.ceil(exp / target - 1e-9) if exp > 0 else 0  # 15.000000000000002 people are 15
                    typ = staff.get((dow, hour))
                    gap = None if typ is None or pd.isna(typ) else float(typ) - need
                    hours.append(StaffHour(hour=int(hour), expected_orders=_round(exp, 1) or 0.0, staff_needed=need,
                                           staff_typical=_round(typ, 1), gap=_round(gap, 1)))  # fmt: skip
            peak = max(hours, key=lambda x: x.expected_orders).hour if hours else None
            days.append(StaffDay(
                date=pd.Timestamp(day).date(), dow=dow, expected_orders=_round(orders, 1) or 0.0, peak_hour=peak,
                # a weekday with no history has no hourly shape: unknown, never "0 hours short" (review of PR #6)
                understaffed_hours=sum(1 for x in hours if x.gap is not None and x.gap <= -UNDER_GAP) if hours else None,
                overstaffed_hours=sum(1 for x in hours if x.gap is not None and x.gap >= OVER_GAP) if hours else None,
                hours=hours,
            ))  # fmt: skip
        return LabourBranch(branch_id=b, status="available", orders_per_staff_hour=_round(target, 2),
                            labour_days=labour_days, orders_basis=basis, days=days)  # fmt: skip

    @staticmethod
    def _expected(
        b: str, h: pd.DataFrame, sales_fc: pd.DataFrame | None, orders_fc: pd.DataFrame | None
    ) -> tuple[pd.Series | None, str | None]:
        if orders_fc is not None and (orders_fc["branch_id"] == b).any():
            return orders_fc[orders_fc["branch_id"] == b].groupby("date")["point"].sum(), "orders_forecast"
        if sales_fc is None or not (sales_fc["branch_id"] == b).any():
            return None, None
        orders, sales = float(h["orders"].sum()), float(h["net_sales"].sum())
        if orders <= 0 or sales <= 0:
            return None, None
        aov = sales / orders
        return sales_fc[sales_fc["branch_id"] == b].groupby("date")["point"].sum() / aov, "sales_over_aov"
