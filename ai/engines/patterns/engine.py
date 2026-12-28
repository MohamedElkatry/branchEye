"""Patterns (C-067): weekday, day-part, channel and product-mix patterns per branch and for the network, published to
POST /ai/results/patterns. Sales only (the `sales` capability); nothing here needs a table .NET does not send today.

    BE_PATTERNS   "1": on. Default "0": skipped (the contract is proposed; .NET has no endpoint yet).

Over each branch's last WINDOW_DAYS final trading days (the network: the days most branches traded):
  weekdays   net sales and orders per trading day by weekday, and an index against the average day (100 = average)
  day parts  share of net sales by morning / midday / afternoon / evening / late
  channels   share of net sales by order channel (only when the orders table carries one)
  products   the three best sellers and how much of the sales they make: how concentrated the menu is
  occasions  how this branch's PAST days of Ramadan, its last ten nights and each Eid sold against its normal days of
             the same weekday. Read from the calendar tables, so it holds for any year; no date is in the code, and an
             occasion with fewer than MIN_OCCASION_DAYS past days is left out (never guessed)
MIN_DAYS trading days are needed, else the scope says `not_enough_data`. It reads the shared marts; no other engine.
"""

from __future__ import annotations

import os
from datetime import date

import pandas as pd

from contracts.common import Period
from contracts.planned_results import (
    DAY_PARTS,
    DayPartShare,
    MixShare,
    OccasionPattern,
    PatternsResult,
    PatternsScope,
    WeekdayPattern,
)
from contracts.results import EngineRun
from engines.base import Engine, EngineOutput, RunContext
from engines.rounding import r as _round

WINDOW_DAYS = 84
MIN_DAYS = 28
MIN_OCCASION_DAYS = 3  # past days of an occasion before it is read (same rule as the forecast's event days)
MIN_NORMAL_PER_WEEKDAY = 3  # normal days of a weekday needed to say what normal is
OCCASIONS = ("ramadan", "last_10_nights", "eid_al_fitr", "eid_al_adha")


def enabled() -> bool:
    return os.environ.get("BE_PATTERNS", "0").strip() == "1"


def day_part(hour: int) -> str:
    if 6 <= hour < 11:
        return "morning"
    if 11 <= hour < 15:
        return "midday"
    if 15 <= hour < 18:
        return "afternoon"
    return "evening" if 18 <= hour < 22 else "late"  # 22 to 5 (and the odd hour before opening)


class PatternsEngine(Engine):
    name = "patterns"
    version = "0.1.0"
    depends_on = ()  # reads the shared marts, like peak_hours: a failed metrics run must not skip it
    optional_deps = ("metrics",)
    requires = ("sales",)
    result_kind = "patterns"

    def run(self, ctx: RunContext) -> EngineOutput:
        if not enabled():
            return EngineOutput(status="skipped", warnings=["patterns: off (BE_PATTERNS is not 1)"])
        m, snap = ctx.marts, ctx.snapshot
        daily = m.branch_daily
        final = daily[daily["is_final"].astype(bool) & ~daily["is_missing_day"].astype(bool)].assign(
            branch_id=lambda d: d["branch_id"].astype(str)
        )
        if final.empty:
            return EngineOutput(status="skipped", warnings=["patterns: no final trading days"])
        hourly = m.branch_hourly.assign(branch_id=lambda d: d["branch_id"].astype(str))
        sales = m.sales.assign(branch_id=lambda d: d["branch_id"].astype(str))
        channel = self._channels(ctx)
        countries = {str(b): c for b, c in m.branch_countries.items()}
        days = {str(b): sorted(g["business_date"]) for b, g in final.groupby("branch_id")}
        scopes = [self._scope(b, [b], days[b], final, hourly, sales, channel, countries) for b in sorted(days)]
        if len(days) > 1:
            seen = pd.Series([d for v in days.values() for d in v]).value_counts()
            common = sorted(seen[seen * 2 >= len(days)].index)
            scopes.append(self._scope(None, sorted(days), common, final, hourly, sales, channel, countries))
        result = PatternsResult(
            run=EngineRun(run_id=ctx.run_id, tenant_id=snap.tenant_id, engine_name=self.name,
                          engine_version=self.version, input_snapshot_id=snap.snapshot_id,
                          period=Period(start=snap.window[0], end=snap.window[1])),
            window_days=WINDOW_DAYS,
            scopes=scopes,
            data_origin=snap.capabilities.data_origin or "unknown",
        )  # fmt: skip
        return EngineOutput(data={"patterns": scopes}, result=result.model_dump(mode="json"))

    @staticmethod
    def _channels(ctx: RunContext) -> pd.DataFrame | None:
        orders = ctx.snapshot.tables.get("orders")
        if orders is None or "channel" not in orders or not orders["channel"].notna().any():
            return None
        return orders[["order_id", "channel"]].drop_duplicates("order_id")

    def _scope(
        self, branch: str | None, members: list[str], trading: list[pd.Timestamp], final: pd.DataFrame,
        hourly: pd.DataFrame, sales: pd.DataFrame, channel: pd.DataFrame | None, countries: dict[str, str | None],
    ) -> PatternsScope:  # fmt: skip
        scope = "branch" if branch else "network"
        window = trading[-WINDOW_DAYS:]
        end = window[-1] if window else pd.Timestamp(final["business_date"].max())
        period = Period(start=(window[0] if window else end).date(), end=end.date())
        if len(window) < MIN_DAYS:
            return PatternsScope(scope=scope, branch_id=branch, status="not_enough_data", period=period,
                                 trading_days=len(window))  # fmt: skip
        keep = pd.DatetimeIndex(window)
        f = final[final["branch_id"].isin(members) & final["business_date"].isin(keep)]
        day = f.groupby("business_date").agg(net_sales=("net_sales", "sum"), orders=("orders", "sum"))
        total = float(day["net_sales"].sum())
        if total <= 0:
            return PatternsScope(scope=scope, branch_id=branch, status="not_enough_data", period=period,
                                 trading_days=len(window))  # fmt: skip
        avg_day = total / len(day)
        by_dow = day.assign(dow=day.index.day_of_week).groupby("dow").agg(
            days=("net_sales", "size"), net_sales=("net_sales", "mean"), orders=("orders", "mean")
        )  # fmt: skip
        weekdays = [
            WeekdayPattern(dow=int(d), days=int(r.days), net_sales_per_day=_round(r.net_sales) or 0.0,
                           orders_per_day=_round(r.orders, 1) or 0.0,
                           index_pct=_round(r.net_sales / avg_day * 100, 1) or 0.0)
            for d, r in by_dow.iterrows()
        ]  # fmt: skip
        h = hourly[hourly["branch_id"].isin(members) & hourly["business_date"].isin(keep)]
        parts = h.assign(part=[day_part(int(x)) for x in h["hour"]]).groupby("part")["net_sales"].sum()
        hour_total = float(parts.sum())
        s = sales[sales["branch_id"].isin(members) & sales["business_date"].isin(keep)]
        top = s.groupby("product_id")["net_amount"].sum().sort_values(ascending=False, kind="stable").head(3)
        sales_total = float(s["net_amount"].sum())
        shares = [DayPartShare(part=p, share_pct=_round(float(parts.get(p, 0.0)) / hour_total * 100, 1) or 0.0)
                  for p in DAY_PARTS] if hour_total > 0 else []  # fmt: skip
        return PatternsScope(
            scope=scope,
            branch_id=branch,
            status="available",
            period=period,
            trading_days=len(day),
            strongest_dow=int(by_dow["net_sales"].idxmax()),
            weakest_dow=int(by_dow["net_sales"].idxmin()),
            weekdays=weekdays,
            day_parts=shares,
            channels=self._mix(s, channel),
            top_products=[
                MixShare(key=str(k), share_pct=_round(v / sales_total * 100, 1) or 0.0) for k, v in top.items()
            ]
            if sales_total > 0
            else [],  # fmt: skip
            top_products_share_pct=_round(float(top.sum()) / sales_total * 100, 1) if sales_total > 0 else None,
            occasions=self._occasions(members, final, countries),
        )

    @staticmethod
    def _mix(s: pd.DataFrame, channel: pd.DataFrame | None) -> list[MixShare]:
        if channel is None or s.empty:
            return []
        j = s.merge(channel, on="order_id", how="left")
        by = j.groupby(j["channel"].fillna("unknown"))["net_amount"].sum().sort_values(ascending=False, kind="stable")
        total = float(by.sum())
        if total <= 0:
            return []
        return [MixShare(key=str(k), share_pct=_round(v / total * 100, 1) or 0.0) for k, v in by.items()]

    @staticmethod
    def _occasions(members: list[str], final: pd.DataFrame, countries: dict[str, str | None]) -> list[OccasionPattern]:
        """Past occasion days against the branch's normal days of the same weekday, per the calendar tables."""
        from engines.forecast.calendar_features import day_flags
        from engines.forecast.closures import BranchMeta

        country = next((countries.get(b) for b in members if countries.get(b)), None)
        f = final[final["branch_id"].isin(members)]
        if not country or f.empty:
            return []
        day = f.groupby("business_date")["net_sales"].sum()
        flags = day_flags(BranchMeta(country=country), day.index.min(), day.index.max())
        if not flags:
            return []
        tagged: dict[date, list[str]] = {d: ev for d, (ev, _status) in flags.items()}
        is_occasion = pd.Series([bool(tagged.get(d.date())) for d in day.index], index=day.index)
        normal = day[~is_occasion]
        base = normal.groupby(normal.index.day_of_week).agg(["mean", "size"])
        base = base[base["size"] >= MIN_NORMAL_PER_WEEKDAY]["mean"]
        out: list[OccasionPattern] = []
        for name in OCCASIONS:
            mask = pd.Series([name in tagged.get(d.date(), []) for d in day.index], index=day.index)
            rel = [v / base[d.day_of_week] for d, v in day[mask].items()
                   if d.day_of_week in base.index and base[d.day_of_week] > 0]  # fmt: skip
            if len(rel) >= MIN_OCCASION_DAYS:
                out.append(OccasionPattern(occasion=name, days=len(rel),
                                           vs_normal_pct=_round((sum(rel) / len(rel) - 1) * 100, 1) or 0.0))  # fmt: skip
        return out
