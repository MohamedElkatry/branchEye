"""Patterns (C-067): weekday, day-part, channel and product-mix patterns per branch and for the network, published to
POST /ai/results/patterns. Sales only (the `sales` capability); nothing here needs a table .NET does not send today.

    BE_PATTERNS   "1": on. Default "0": skipped (the contract is proposed; .NET has no endpoint yet).

Over each branch's last WINDOW_DAYS final trading days (the network: every branch with MIN_DAYS of its own in them, each
weighted to the whole window, so a day one branch did not send is not a weak day of the network; the others are named in
the run's warnings):
  weekdays   net sales and orders per trading day by weekday, and an index against the average day (100 = average)
  day parts  share of net sales by morning / midday / afternoon / evening / late
  channels   share of net sales by order channel (only when the orders table carries one)
  products   the three best sellers and how much of the sales they make: how concentrated the menu is (the network: by
             master product, so one sold through two POS systems is one)
             Shares are of what was sold: a group with more refunds than sales has none, and nothing passes 100%
  occasions  how this branch's PAST days of Ramadan, its last ten nights and each Eid sold against its normal days of
             the same weekday. Read from the calendar tables, so it holds for any year; no date is in the code, and an
             occasion with fewer than MIN_OCCASION_DAYS past days is left out (never guessed). The network: each branch
             against itself, by its own country's calendar
MIN_DAYS trading days are needed, else the scope says `not_enough_data`. It reads the shared marts; no other engine.
"""

from __future__ import annotations

import os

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
from data.marts import network_weights, weighted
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


def _shares(by: pd.Series) -> pd.Series:
    """% of the sales each group made, the largest first. More refunds than sales: the group sold nothing to share."""
    by = by[by > 0].sort_values(ascending=False, kind="stable")
    return by / by.sum() * 100


class PatternsEngine(Engine):
    name = "patterns"
    version = "0.2.0"  # the network: unknown days are not zeros, one product per master id, each branch's own occasions
    depends_on = ()  # reads the shared marts, like peak_hours: a failed metrics run must not skip it
    optional_deps = ("metrics",)
    requires = ("sales",)
    result_kind = "patterns"

    def run(self, ctx: RunContext) -> EngineOutput:
        if not enabled():
            return EngineOutput(status="skipped", warnings=["patterns: off (BE_PATTERNS is not 1)"])
        m, snap = ctx.marts, ctx.snapshot
        final = m.own_days()
        if final.empty:
            return EngineOutput(status="skipped", warnings=["patterns: no final trading days"])
        channel = self._channels(ctx)
        countries = {str(b): c for b, c in m.branch_countries.items()}
        by_branch = [{str(b): g for b, g in t.groupby("branch_id")} for t in (final, m.branch_hourly, m.sales)]
        scopes: list[PatternsScope] = []
        warnings: list[str] = []
        for b in sorted(by_branch[0]):
            if missing := [name for name, t in (("hourly", by_branch[1]), ("sales", by_branch[2])) if b not in t]:
                warnings.append(f"patterns: {b} left out: no {' or '.join(missing)} rows")  # never a KeyError (PR #6)
                continue
            daily, hourly, sales = (t[b] for t in by_branch)
            days = daily[["branch_id", "business_date"]].tail(WINDOW_DAYS).assign(weight=1.0)
            occasions = self._occasions([b], final, countries)
            scopes.append(self._scope(b, days, daily, hourly, sales, channel, occasions))
        if len(scopes) > 1:
            own = m.own_days(WINDOW_DAYS)
            days = network_weights(own, MIN_DAYS)
            if days.empty:  # no branch has enough: the scope says so, over the days there are
                days = own[["branch_id", "business_date"]].assign(weight=0.0)
            elif out := sorted(set(by_branch[0]) - set(days["branch_id"])):
                warnings.append(
                    f"patterns: {out} left out of the network: fewer than {MIN_DAYS} complete days in the window"
                )
            sold = m.sales["product_id"].astype(str)
            sales = m.sales.assign(product_id=sold.map(m.master_product).fillna(sold))
            occasions = self._occasions(sorted(by_branch[0]), final, countries)
            scopes.append(self._scope(None, days, final, m.branch_hourly, sales, channel, occasions))
        result = PatternsResult(
            run=EngineRun(run_id=ctx.run_id, tenant_id=snap.tenant_id, engine_name=self.name,
                          engine_version=self.version, input_snapshot_id=snap.snapshot_id,
                          period=Period(start=snap.window[0], end=snap.window[1]), warnings=warnings),
            window_days=WINDOW_DAYS,
            scopes=scopes,
            data_origin=snap.capabilities.data_origin or "unknown",
        )  # fmt: skip
        return EngineOutput(data={"patterns": scopes}, result=result.model_dump(mode="json"), warnings=warnings)

    @staticmethod
    def _channels(ctx: RunContext) -> pd.DataFrame | None:
        orders = ctx.snapshot.tables.get("orders")
        if orders is None or "channel" not in orders or not orders["channel"].notna().any():
            return None
        return orders[["order_id", "channel"]].drop_duplicates("order_id")

    def _scope(
        self, branch: str | None, days: pd.DataFrame, daily: pd.DataFrame, hourly: pd.DataFrame, sales: pd.DataFrame,
        channel: pd.DataFrame | None, occasions: list[OccasionPattern],
    ) -> PatternsScope:  # fmt: skip
        """`days`: branch_id, business_date, weight: the branch-days of the scope and what each counts."""
        scope = "branch" if branch else "network"
        period = Period(start=days["business_date"].min().date(), end=days["business_date"].max().date())
        f = weighted(daily, days, ["net_sales", "orders"])
        day = f.groupby("business_date").agg(net_sales=("net_sales", "sum"), orders=("orders", "sum"))
        total = float(day["net_sales"].sum())
        if len(day) < MIN_DAYS or total <= 0:
            return PatternsScope(scope=scope, branch_id=branch, status="not_enough_data", period=period,
                                 trading_days=len(day))  # fmt: skip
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
        h = weighted(hourly, days, ["net_sales"])
        parts = _shares(h.groupby(h["hour"].astype(int).map(day_part))["net_sales"].sum())
        s = weighted(sales, days, ["net_amount"])
        products = _shares(s.groupby("product_id")["net_amount"].sum())
        return PatternsScope(
            scope=scope,
            branch_id=branch,
            status="available",
            period=period,
            trading_days=len(day),
            strongest_dow=int(by_dow["net_sales"].idxmax()),
            weakest_dow=int(by_dow["net_sales"].idxmin()),
            weekdays=weekdays,
            day_parts=[DayPartShare(part=p, share_pct=_round(parts.get(p, 0.0), 1) or 0.0) for p in DAY_PARTS]
            if len(parts)
            else [],
            channels=self._mix(s, channel),
            top_products=[MixShare(key=str(k), share_pct=_round(v, 1) or 0.0) for k, v in products.head(3).items()],
            top_products_share_pct=_round(products.head(3).sum(), 1) if len(products) else None,
            occasions=occasions,
        )

    @staticmethod
    def _mix(s: pd.DataFrame, channel: pd.DataFrame | None) -> list[MixShare]:
        if channel is None or s.empty:
            return []
        j = s.merge(channel, on="order_id", how="left")
        by = _shares(j.groupby(j["channel"].fillna("unknown"))["net_amount"].sum())
        return [MixShare(key=str(k), share_pct=_round(v, 1) or 0.0) for k, v in by.items()]

    @staticmethod
    def _occasions(members: list[str], final: pd.DataFrame, countries: dict[str, str | None]) -> list[OccasionPattern]:
        """Past occasion days against each branch's own normal days of the same weekday, by its own country's calendar;
        several branches: a day's sales over what the branches with the occasion that day normally sell."""
        from engines.forecast.calendar_features import day_flags
        from engines.forecast.closures import BranchMeta

        found: list[pd.DataFrame] = []
        for b in members:
            day = final[final["branch_id"] == b].groupby("business_date")["net_sales"].sum()
            if not countries.get(b) or day.empty:
                continue
            flags = day_flags(BranchMeta(country=countries[b]), day.index.min(), day.index.max()) or {}
            names = [flags[d.date()][0] if d.date() in flags else [] for d in day.index]
            normal = day[[not n for n in names]]
            base = normal.groupby(normal.index.day_of_week).agg(["mean", "size"])
            base = base[(base["size"] >= MIN_NORMAL_PER_WEEKDAY) & (base["mean"] > 0)]["mean"]
            rows = pd.DataFrame({"date": day.index, "sold": day.to_numpy(), "usual": day.index.day_of_week.map(base),
                                 "occasion": names})  # fmt: skip
            found.append(rows.dropna(subset=["usual"]).explode("occasion").dropna(subset=["occasion"]))
        if not found:
            return []
        by_day = pd.concat(found).groupby(["occasion", "date"])[["sold", "usual"]].sum()
        rel = (by_day["sold"] / by_day["usual"]).groupby("occasion").agg(["mean", "size"])
        return [OccasionPattern(occasion=o, days=int(rel["size"][o]), vs_normal_pct=_round((rel["mean"][o] - 1) * 100, 1) or 0.0)
                for o in OCCASIONS if o in rel.index and rel["size"][o] >= MIN_OCCASION_DAYS]  # fmt: skip
