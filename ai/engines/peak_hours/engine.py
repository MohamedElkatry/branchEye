"""Peak hours (C-047): the busy hours per branch and for the network, and a staffing suggestion, published to
POST /ai/results/peak-hours. Feeds the Peak Hours screen.

    BE_PEAK_HOURS   "1" (default): on. "0": skipped.

Over each branch's last WINDOW_DAYS final trading days and the WINDOW_DAYS before them (the network: every branch with
MIN_DAYS of its own in the window, each weighted to the whole window, so a day one branch did not send is not a quiet day
of the network; the others are named in the run's warnings, and a branch cut off in the earlier window leaves the network
without a comparison):
  heatmap      average orders per weekday-hour, each as % of the busiest cell
  hours        average orders per day by hour, this period against the previous one
  busiest      the hour with most orders (and its share of all orders), the weekday with most orders per day vs average
  avg per hour average orders per trading hour, vs the previous period. A trading hour has at least TRADING_HOUR_SHARE of
               the busiest hour's orders: one stray order at 3 am opens no hour (it still shows in `hours`)
  staffing     only with labour hours (`labour-hours`): peak-hour orders / the branch's p75 orders per labour hour =
               staff needed; the gap to the average staff on shift is the suggestion ("add N staff"). A suggestion,
               never a roster. Without labour data: `no_labour_data`, nothing invented.
MIN_DAYS trading days are needed, else the scope says `not_enough_data`. Prep time has no source here: not computed.
"""

from __future__ import annotations

from typing import Any

import math
import os

import pandas as pd

from contracts.common import Period
from contracts.results import (
    EngineRun,
    HeatCell,
    HourBar,
    PeakHoursResult,
    PeakHoursScope,
    StaffingSuggestion,
)
from data.marts import Marts, network_weights, weighted
from engines.rounding import r as _round
from engines.base import Engine, EngineOutput, RunContext

ENABLED = os.environ.get("BE_PEAK_HOURS", "1").strip() != "0"
WINDOW_DAYS = 28
MIN_DAYS = 14
MIN_LABOUR_DAYS = 14  # staffing needs labour data on at least this many trading days of the window (C-061)
PRODUCTIVITY_QUANTILE = 0.75
TRADING_HOUR_SHARE = 0.02
KEY = ["branch_id", "business_date"]


def _r(v: Any, n: int = 1) -> float | None:
    return _round(v, n)


def _pct(now: float | None, before: float | None) -> float | None:
    return None if now is None or not before else round((now - before) / before * 100, 1)


def _per_trading_hour(by_hour: pd.Series, days: int) -> float | None:
    """Average orders a day in an hour the branch really trades."""
    open_hours = by_hour[(by_hour > 0) & (by_hour >= TRADING_HOUR_SHARE * by_hour.max())]
    return float(open_hours.mean()) / days if len(open_hours) else None


class PeakHoursEngine(Engine):
    name = "peak_hours"
    version = "0.2.0"  # the network: unknown days are not zeros; a stray order is not a trading hour
    depends_on = ()  # C-055: no engine reads the metrics output (every engine reads the shared marts), so a failed
    # metrics run must not skip it; `metrics` stays an ordering dependency
    optional_deps = ("metrics",)
    requires = ("sales",)
    result_kind = "peak-hours"

    def run(self, ctx: RunContext) -> EngineOutput:
        if not ENABLED:
            return EngineOutput(status="skipped", warnings=["peak_hours: off (BE_PEAK_HOURS=0)"])
        m, snap = ctx.marts, ctx.snapshot
        h = m.branch_hourly.assign(branch_id=lambda d: d["branch_id"].astype(str))
        days = {str(b): sorted(g["business_date"]) for b, g in m.own_days().groupby("branch_id")}
        if not days:
            return EngineOutput(status="skipped", warnings=["peak_hours: no final trading days"])
        scopes = [
            self._scope(h[h["branch_id"] == b], b, days[b][-WINDOW_DAYS:], days[b][:-WINDOW_DAYS][-WINDOW_DAYS:])
            for b in sorted(days)
        ]
        warnings: list[str] = []
        if len(days) > 1:
            now, before, warnings = self._network_days(m)
            net = weighted(h, pd.concat([now, before]), ["orders"])[["business_date", "hour", "dow", "orders"]]
            scopes.append(self._scope(net, None, *(sorted(d["business_date"].unique()) for d in (now, before))))
        result = PeakHoursResult(
            run=EngineRun(run_id=ctx.run_id, tenant_id=snap.tenant_id, engine_name=self.name,
                          engine_version=self.version, input_snapshot_id=snap.snapshot_id,
                          period=Period(start=snap.window[0], end=snap.window[1]), warnings=warnings),
            window_days=WINDOW_DAYS,
            scopes=scopes,
            data_origin=snap.capabilities.data_origin or "unknown",
        )  # fmt: skip
        return EngineOutput(data={"peak_hours": scopes}, result=result.model_dump(mode="json"), warnings=warnings)

    @staticmethod
    def _network_days(m: Marts) -> tuple[pd.DataFrame, pd.DataFrame, list[str]]:
        """What each branch's day counts in the network, now and in the earlier window, and what could not be used."""
        own = m.own_days(2 * WINDOW_DAYS)
        start = sorted(own["business_date"].unique())[-WINDOW_DAYS:][0]
        recent, old = own[own["business_date"] >= start], own[own["business_date"] < start]
        now = network_weights(recent, MIN_DAYS)
        if now.empty:  # no branch has enough: the scope says so, over the days there are
            return recent[KEY].assign(weight=0.0), now, []
        warnings = []
        members = set(now["branch_id"])
        if out := sorted(set(m.complete_until) - members):
            why = f"fewer than {MIN_DAYS} complete days in the window"
            warnings.append(f"peak_hours: {out} left out of the network: {why}")
        old = old[old["branch_id"].isin(members)]
        before = network_weights(old, MIN_DAYS)
        few = members - set(before["branch_id"])
        opened = {
            b for b in few if m.sale_span["first"][b] > own["business_date"].min()
        }  # no orders before, for certain
        if cut := sorted(few - opened):  # what they did is unknown, not nothing
            if len(before):
                warnings.append(
                    f"peak_hours: no comparison for the network: {cut} sent too few days in the earlier window"
                )
            return now, before.iloc[:0], warnings
        return now, pd.concat([before, old[old["branch_id"].isin(opened)][KEY].assign(weight=1.0)]), warnings

    def _scope(
        self, h: pd.DataFrame, branch: str | None, now_days: list[pd.Timestamp], before_days: list[pd.Timestamp]
    ) -> PeakHoursScope:
        period = Period(start=now_days[0].date(), end=now_days[-1].date())
        prev = Period(start=before_days[0].date(), end=before_days[-1].date()) if before_days else None
        scope = "branch" if branch else "network"
        if len(now_days) < MIN_DAYS:
            return PeakHoursScope(scope=scope, branch_id=branch, status="not_enough_data", period=period,
                                  previous_period=prev, trading_days=len(now_days))  # fmt: skip
        cur = h[h["business_date"].isin(now_days)]
        old = h[h["business_date"].isin(before_days)]
        n = len(now_days)
        by_hour = cur.groupby("hour")["orders"].sum()
        total = float(by_hour.sum())
        if total <= 0:
            return PeakHoursScope(scope=scope, branch_id=branch, status="not_enough_data", period=period,
                                  previous_period=prev, trading_days=n)  # fmt: skip
        peak = int(by_hour.idxmax())
        cell = cur.groupby(["dow", "hour"])["orders"].sum()
        dow_days = pd.Series([d.day_of_week for d in now_days]).value_counts()
        per_cell = cell / cell.index.get_level_values("dow").map(dow_days).to_numpy()  # average per weekday-hour
        top = float(per_cell.max())
        dow_orders = cur.groupby("dow")["orders"].sum() / dow_days.reindex(cur.groupby("dow")["orders"].sum().index)
        busiest_dow = int(dow_orders.idxmax())
        avg_day = total / n
        has_prev = len(before_days) >= MIN_DAYS  # a few days are no comparison
        per_hour_now = _per_trading_hour(by_hour, n)
        per_hour_prev = _per_trading_hour(old.groupby("hour")["orders"].sum(), len(before_days)) if has_prev else None
        old_by_hour = old.groupby("hour")["orders"].sum() / len(before_days) if has_prev else None
        return PeakHoursScope(
            scope=scope,
            branch_id=branch,
            status="available",
            period=period,
            previous_period=prev if has_prev else None,
            trading_days=n,
            busiest_hour=peak,
            busiest_hour_share_pct=_r(float(by_hour[peak]) / total * 100),
            busiest_dow=busiest_dow,
            busiest_dow_vs_avg_pct=_pct(float(dow_orders[busiest_dow]), avg_day),
            avg_orders_per_hour=_r(per_hour_now),
            avg_orders_per_hour_vs_previous_pct=_pct(per_hour_now, per_hour_prev),
            heatmap=[
                HeatCell(
                    dow=int(d),
                    hour=int(hr),
                    orders_per_day=_r(v, 2) or 0.0,
                    intensity_pct=_r(float(v) / top * 100) or 0.0,
                )
                for (d, hr), v in per_cell.items()
            ],  # fmt: skip
            hours=[
                HourBar(
                    hour=int(hr),
                    orders_per_day=_r(float(v) / n, 2) or 0.0,
                    previous_orders_per_day=None if old_by_hour is None else _r(float(old_by_hour.get(hr, 0.0)), 2),
                )
                for hr, v in by_hour.items()
            ],  # fmt: skip
            staffing=self._staffing(cur, peak, n),
        )

    @staticmethod
    def _staffing(cur: pd.DataFrame, peak: int, n: int) -> StaffingSuggestion:
        if "labour_hours" not in cur or not cur["labour_hours"].notna().any():
            return StaffingSuggestion(status="no_labour_data", text_key="peak.staffing.no_labour_data")
        labour_days = int(cur.loc[cur["labour_hours"].notna(), "business_date"].nunique())
        if labour_days < MIN_LABOUR_DAYS:  # a few days of shifts are no productivity baseline (C-061)
            return StaffingSuggestion(status="no_labour_data", text_key="peak.staffing.no_labour_data",
                                      labour_days=labour_days, min_labour_days=MIN_LABOUR_DAYS)  # fmt: skip
        rate = cur["orders_per_labour_hour"].replace([float("inf")], float("nan")).dropna()
        rate = rate[rate > 0]
        at_peak = cur[cur["hour"] == peak]
        orders = float(at_peak["orders"].sum()) / n
        if rate.empty or orders <= 0 or not at_peak["staff_on_shift"].notna().any():
            return StaffingSuggestion(status="no_labour_data", peak_hour=peak, text_key="peak.staffing.no_labour_data")
        target = float(rate.quantile(PRODUCTIVITY_QUANTILE))
        staff = float(at_peak["staff_on_shift"].mean())
        needed = math.ceil(orders / target - 1e-9)  # 7.000000000000001 people are 7
        add = max(0, needed - math.floor(staff + 0.5))  # half up: round() would take 2.5 to 2
        return StaffingSuggestion(
            status="suggested", peak_hour=peak, orders_at_peak=_r(orders), orders_per_staff_hour=_r(target, 2),
            staff_on_shift=_r(staff), staff_needed=needed, add_staff=add, labour_days=labour_days,
            min_labour_days=MIN_LABOUR_DAYS,
            text_key="peak.staffing.add" if add else "peak.staffing.ok",
            params={"hour": peak, "add": add, "needed": needed, "on_shift": _r(staff)},
        )  # fmt: skip
