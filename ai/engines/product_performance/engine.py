"""Product performance (M3 insights): products declining and the menu class. Feeds the insight builder (signals).

    BE_INSIGHTS_PRODUCTS   "1" (default): on. "0": skipped.

Per branch, over its last WINDOW_DAYS complete days (up to the day its data is final) and the WINDOW_DAYS before:
- product_decline: units per trading day fell by DECLINE_PCT% or more AND at least RELATIVE_POINTS points more than
  the rest of the branch's units per trading day did over the same windows (the product itself left out, so a
  product that dominates its branch is still compared fairly; a branch selling only that product falls back to the
  DECLINE_PCT rule), for a product that sold at least MIN_PRIOR_QTY units in the earlier window and was on sale for
  the whole of it (a product launched inside it is not compared). A branch-wide fall (Ramadan, summer) is not a
  product decline, and neither is luck: the missing units must be at least MIN_SIGMAS times what the count of a product
  that did not change moves by itself (one that sells 20 in four weeks is 30% lower nearly one time in four).
  observed = units in the last window; expected = the earlier rate x the last window's trading days.
- menu class (Kasavana-Smith) in each window: popularity is high when the product's share of units is at least 70%
  of an equal share (0.7 / number of products sold); margin is high when its unit contribution margin (net sales -
  cost, per unit) is at least the unit-weighted average of the products with a known cost. Classes: star (high,
  high), plowhorse (popular, low margin), puzzle (unpopular, high margin), dog (low, low). An unknown cost gives no
  class (unknown is never zero). product_class_change when a product's class differs between the two windows.
- ramadan_shift (in product_decline details): "into" / "out_of" Ramadan (else null) when the two windows differ by
  RAMADAN_SHIFT or more in their share of Ramadan days (data/calendar.py through the anomaly engine's calendar_info, Hijri countries, point in time). The
  product mix changes in Ramadan (lunch items fall, iftar items rise), so the decline may be the season, not the
  product: consumers say so (the alerts engine keeps it medium, off the bell, with its own reason text).
`data["compared"]`: the branches with a product whose full stop would count; in the others nothing could be compared.
Signals only: the `products` result shape is not in the .NET contract yet, so nothing is published from here.
"""

from __future__ import annotations

import math
import os

import pandas as pd

from contracts.common import Period, Scope
from contracts.signals import Signal
from data.marts import sum_or_unknown
from engines.anomaly.engine import country_calendar
from engines.base import Engine, EngineOutput, RunContext

ENABLED = os.environ.get("BE_INSIGHTS_PRODUCTS", "1").strip() != "0"
WINDOW_DAYS = 28
MIN_PRIOR_QTY = 20.0
DECLINE_PCT = 30.0
RELATIVE_POINTS = 15.0  # the product must fall this many points more than its branch
MIN_SIGMAS = 3.0  # by luck alone: one product in 700, so a chain with long menus is not shown a false fall every day
POPULARITY_FACTOR = 0.7  # Kasavana & Smith (1982)
RAMADAN_SHIFT = 0.25  # share of Ramadan days between the two windows


def rate_change(now: float, before: float, days_now: int, days_before: int) -> float | None:
    """% change in units per trading day between two windows; None when nothing sold in the earlier one."""
    return (now / days_now / (before / days_before) - 1) * 100 if before > 0 else None


def by_chance(before: float, now: float, days_before: int, days_now: int) -> float:
    """Units by which `now` misses the earlier rate by luck alone (one standard deviation) when nothing changed.
    shortcut: units sold one by one (Poisson); a product bought by the dozen moves more, use its daily spread then."""
    return math.sqrt(max(before + now, 0.0) * days_now / days_before)


def menu_classes(frame: pd.DataFrame) -> pd.Series:
    """product_id -> star | plowhorse | puzzle | dog, or None when its cost is unknown. `frame`: one row per product
    with qty, net_sales and cost over the period (cost NaN = unknown)."""
    f = frame[frame["qty"] > 0].set_index("product_id")
    if f.empty:
        return pd.Series(dtype=object)
    popular = f["qty"] / f["qty"].sum() >= POPULARITY_FACTOR / len(f)
    unit_margin = (f["net_sales"] - f["cost"]) / f["qty"]
    known = f["cost"].notna()
    average = (f.loc[known, "net_sales"] - f.loc[known, "cost"]).sum() / f.loc[known, "qty"].sum() if known.any() else 0
    high = unit_margin >= average
    names = {(True, True): "star", (True, False): "plowhorse", (False, True): "puzzle", (False, False): "dog"}
    return pd.Series(
        [names[(bool(p), bool(h))] if k else None for p, h, k in zip(popular, high, known, strict=True)],
        index=f.index,
        dtype=object,
    )


class ProductPerformanceEngine(Engine):
    name = "product_performance"
    version = "0.1.1"  # 0.1.1: a fall that chance explains is not a decline; `compared`
    depends_on = ()  # C-055: no engine reads the metrics output (every engine reads the shared marts), so a failed
    # metrics run must not skip it; `metrics` stays an ordering dependency
    optional_deps = ("metrics", "supplier_prices")
    requires = ("sales",)
    result_kind = "products"

    def run(self, ctx: RunContext) -> EngineOutput:
        if not ENABLED:
            return EngineOutput(status="skipped", warnings=["product_performance: off (BE_INSIGHTS_PRODUCTS=0)"])
        m = ctx.marts
        # split once by branch: filtering the whole product grid per branch is quadratic in branches
        products = dict(tuple(m.product_daily.groupby(m.product_daily["branch_id"].astype(str))))
        daily = dict(tuple(m.branch_daily.groupby(m.branch_daily["branch_id"].astype(str))))
        signals: list[Signal] = []
        compared: set[str] = set()
        warnings: list[str] = []
        calendars: dict = {}  # per country
        first, final = (pd.Timestamp(d).date() for d in ctx.snapshot.window)
        span = (first - pd.Timedelta(days=2 * WINDOW_DAYS), final)  # whole snapshot: windows end on different days
        for branch, until in m.complete_until.items():
            if branch not in products or branch not in daily:
                continue
            end = pd.Timestamp(until)
            last = (end - pd.Timedelta(days=WINDOW_DAYS - 1), end)
            prior = (last[0] - pd.Timedelta(days=WINDOW_DAYS), last[0] - pd.Timedelta(days=1))
            fasting = country_calendar(calendars, warnings, self.name, span, m.branch_countries.get(branch))[1]
            share = [sum(d in fasting for d in pd.date_range(*w)) / WINDOW_DAYS for w in (last, prior)]
            ramadan_shift = None  # "into": the last window holds more Ramadan days; "out_of": the earlier one
            if abs(share[0] - share[1]) >= RAMADAN_SHIFT:
                ramadan_shift = "into" if share[0] > share[1] else "out_of"
            trading = {w: self._trading_days(daily[branch], w) for w in (last, prior)}
            if min(trading.values()) == 0:
                continue
            p = products[branch]
            first = p.groupby("product_id")["business_date"].min()
            windows = {w: self._window(p, w) for w in (last, prior)}
            classes = {w: menu_classes(windows[w].reset_index()) for w in (last, prior)}
            units = {w: float(windows[w]["qty"].sum()) for w in (last, prior)}
            if units[prior] <= 0:
                continue

            days = (trading[last], trading[prior])
            branch_change = rate_change(units[last], units[prior], *days) or 0.0  # units[prior] > 0: never None
            for product in windows[prior].index:  # only a product sold earlier can decline or change class
                if first.get(product, end) > prior[0]:  # launched inside the earlier window: nothing to compare
                    continue
                before_qty = float(windows[prior].loc[product, "qty"])
                if before_qty < MIN_PRIOR_QTY:
                    continue
                now_qty = float(windows[last]["qty"].get(product, 0.0))
                expected = before_qty / trading[prior] * trading[last]
                change = (now_qty - expected) / expected * 100
                if expected >= MIN_SIGMAS * by_chance(before_qty, 0.0, trading[prior], trading[last]):
                    compared.add(branch)
                cls_now, cls_before = classes[last].get(product), classes[prior].get(product)
                # no sales at all now: no class can be set from the last window, so the earlier one stands
                cls_shown = cls_now if now_qty > 0 else cls_before
                scope = Scope(branch_id=branch, product_id=str(product))
                rest_change = (  # the rest of the branch, the product left out; only needed past the bar
                    rate_change(units[last] - now_qty, units[prior] - before_qty, *days)
                    if change <= -DECLINE_PCT
                    else None
                )
                chance = by_chance(before_qty, now_qty, trading[prior], trading[last])
                if (
                    change <= -DECLINE_PCT
                    and expected - now_qty >= MIN_SIGMAS * chance
                    and (rest_change is None or change - rest_change <= -RELATIVE_POINTS)
                ):
                    signals.append(
                        self._signal(ctx, "product_decline", scope, last, now_qty, expected,
                                     {"pct_change": round(change, 1), "branch_pct_change": round(branch_change, 1),
                                      "rest_of_branch_pct_change": None if rest_change is None
                                      else round(rest_change, 1),
                                      "share_now": round(now_qty / units[last], 4) if units[last] else 0.0,
                                      "share_before": round(before_qty / units[prior], 4),
                                      "menu_class": cls_shown,
                                      "menu_class_before": cls_before, "window_days": WINDOW_DAYS,
                                      "ramadan_shift": ramadan_shift,
                                      "net_sales_now": round(float(windows[last]["net_sales"].get(product, 0.0)), 2),
                                      "net_sales_before": round(float(windows[prior].loc[product, "net_sales"]), 2),
                                      "qty_before": before_qty})
                    )  # fmt: skip
                if cls_now and cls_before and cls_now != cls_before:
                    signals.append(
                        self._signal(ctx, "product_class_change", scope, last, now_qty, expected,
                                     {"from": cls_before, "to": cls_now, "window_days": WINDOW_DAYS})
                    )  # fmt: skip
        return EngineOutput(data={"compared": compared}, signals=signals, warnings=warnings)

    @staticmethod
    def _trading_days(daily: pd.DataFrame, w: tuple[pd.Timestamp, pd.Timestamp]) -> int:
        d = daily[daily["business_date"].between(*w)]
        return int((~d["is_missing_day"]).sum())

    @staticmethod
    def _window(p: pd.DataFrame, w: tuple[pd.Timestamp, pd.Timestamp]) -> pd.DataFrame:
        part = p[p["business_date"].between(*w)]
        agg = part.groupby("product_id").agg(qty=("qty", "sum"), net_sales=("net_sales", "sum"))
        agg["cost"] = sum_or_unknown(part, "product_id", "cost")  # one unknown day cost: the product's is unknown
        return agg

    def _signal(self, ctx: RunContext, kind: str, scope: Scope, w: tuple[pd.Timestamp, pd.Timestamp],
                observed: float, expected: float, details: dict) -> Signal:  # fmt: skip
        return Signal(
            type=kind,
            engine=self.name,
            engine_version=self.version,
            tenant_id=ctx.snapshot.tenant_id,
            scope=scope,
            period=Period(start=w[0].date(), end=w[1].date()),
            metric="qty",
            observed=round(observed, 2),
            expected=round(expected, 2),
            severity="medium" if kind == "product_decline" else "info",
            details=details,
            input_snapshot_id=ctx.snapshot.snapshot_id,
        )
