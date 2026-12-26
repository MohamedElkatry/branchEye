"""RootCause engine (C-042): the most likely drivers of each current alert, with the numbers behind each, published to
POST /ai/results/root-causes as one RootCausesResult. Feeds the Alert details' "AI Root-Cause Analysis" panel.

    BE_ROOT_CAUSE   "1" (default): on. "0": skipped.

Every driver is a HYPOTHESIS TO VERIFY (label `hypothesis`), never a proven cause: the engine compares the alert's
period with the period before it and reports what changed. Deterministic, no LLM; only data up to the alert's last day
(never after the snapshot's end). Per alert type:
  sales_drop / spike   the alert's days vs the BASELINE_DAYS before it, same weekdays (each day compared with the mean
                       of its weekday): orders vs order value (sales = orders x value, split on a log scale so the two
                       shares add up to 100%), the products that moved most (share of the change), the channel whose
                       share moved most (when orders carry a channel)
  product_decline      the product's last window vs the one before it (the signal's): its price per unit, the branch's
                       own trend, a product of the same category that rose (substitution)
  food_cost_pct_high   the alert's days vs the BASELINE_DAYS before: cost % = mix effect (sales moved to costlier
                       products) + rate effect (a product's own cost % rose: its unit cost up or its price down), over
                       the products with a known cost in both periods; discounts as a share of gross sales
  waste_pct_high       the waste items and reasons that rose most (cost per day), and lower sales (the denominator)
  forecast_drift       the live accuracy's bias (over- or under-forecast) and a level shift in the last 14 days
Any type: days with no sales in the period (data_gap) come first: a gap can make an alert by itself.
`not_checked` lists what the data cannot show (stock-outs, supplier invoices).
"""

from __future__ import annotations

import math
import os
from collections.abc import Callable
from typing import Any, Literal

import pandas as pd

from contracts.common import Period
from connect.text import clean_text
from contracts.data import money_currency
from contracts.results import Alert, AlertRootCause, Driver, EngineRun, Evidence, RootCausesResult
from engines.base import Engine, EngineOutput, RunContext

ENABLED = os.environ.get("BE_ROOT_CAUSE", "1").strip() != "0"
BASELINE_DAYS = 28
MAX_PRODUCTS = 2  # product drivers per alert
MIN_BASELINE_DAYS = 14  # trading days the baseline needs before a waste rise is claimed
MAX_GAP_DATES = 5  # dates listed in the data_gap text
MIN_POINTS = 0.5  # cost % moved less than this many points: no new change to explain
WASTE_RISE = 0.10  # waste per day rose less than this: no new change to explain
MIN_SHARE = 10.0  # a product or effect below this share of the change is not a driver
PRICE_PCT = 5.0  # price per unit moved this much: a driver
TREND_PCT = 10.0  # branch-wide units / sales moved this much: a driver
CHANNEL_POINTS = 5.0  # a channel's share of orders moved this many points
DISCOUNT_POINTS = 2.0
BIAS_PCT = 5.0
LEVEL_DAYS = 14


def evidence_strength(share: float | None, has_evidence: bool = True) -> str:
    """low / medium / high by how directly the shown numbers account for the change (C-057): the share of the change
    the driver accounts for (>= 60 high, >= 30 medium, else low); low without a share or without any evidence. It is
    NOT a probability: nothing here is calibrated against outcomes."""
    if share is None or not has_evidence:
        return "low"
    return "high" if abs(share) >= 60 else "medium" if abs(share) >= 30 else "low"


def _pct(now: float, before: float) -> float | None:
    return None if not before or not math.isfinite(before) else (now - before) / abs(before) * 100


def _r(v: float | None, n: int = 2) -> float | None:
    return None if v is None or not math.isfinite(v) else round(float(v), n)


class RootCauseEngine(Engine):
    name = "root_cause"
    version = "0.1.0"
    depends_on = ("alerts",)
    optional_deps = ("forecast",)
    requires = ("sales",)
    result_kind = "root-causes"

    def run(self, ctx: RunContext) -> EngineOutput:
        if not ENABLED:
            return EngineOutput(status="skipped", warnings=["root_cause: off (BE_ROOT_CAUSE=0)"])
        up = ctx.upstream("alerts")
        if up is None or up.result is None:  # refused (another snapshot or day, C-055) or not available
            why = ctx.rejected.get("alerts", "not available")
            return EngineOutput(status="skipped", warnings=[f"root_cause: the alerts input was not used ({why})"])
        alerts: list[Alert] = up.data.get("alerts", [])
        snap = ctx.snapshot
        handlers: dict[str, Callable[[RunContext, Alert], tuple[list[Driver], list[str]]]] = {
            "sales_drop": self._sales, "sales_spike": self._sales, "product_decline": self._product,
            "food_cost_pct_high": self._food_cost, "waste_pct_high": self._waste, "forecast_drift": self._drift,
        }  # fmt: skip
        items, warnings = [], []
        for a in alerts:
            handler = handlers.get(a.type)
            if handler is None:
                continue
            try:  # one alert's analysis failing never drops the others
                drivers, not_checked = handler(ctx, a)
            except Exception as exc:  # noqa: BLE001 (reported, without the alert's branch: warnings reach every user)
                warnings.append(f"root_cause: one {a.type} alert not analysed ({type(exc).__name__})")
                continue
            ranked = [*self._season(a), *self._gap(ctx, a), *drivers]
            items.append(AlertRootCause(
                alert_id=a.alert_id, alert_type=a.type, branch_id=a.branch_id, product_id=a.product_id,
                drivers=[d.model_copy(update={"rank": i}) for i, d in enumerate(ranked, 1)], not_checked=not_checked,
            ))  # fmt: skip
        result = RootCausesResult(
            run=EngineRun(run_id=ctx.run_id, tenant_id=snap.tenant_id, engine_name=self.name,
                          engine_version=self.version, input_snapshot_id=snap.snapshot_id,
                          period=Period(start=snap.window[0], end=snap.window[1]), warnings=warnings),
            alerts_run_id=up.result["run"]["run_id"],
            currency=money_currency(snap.capabilities),
            items=items,
            data_origin=snap.capabilities.data_origin or "unknown",
        )  # fmt: skip
        return EngineOutput(data={"root_causes": items}, result=result.model_dump(mode="json"), warnings=warnings)

    # ------------------------------------------------------------ shared
    @staticmethod
    def _driver(kind: str, share: float | None = None, conf: str | None = None, evidence: list[Evidence] | None = None,
                **params: Any) -> Driver:  # fmt: skip
        """`conf`: the fixed evidence strength of a driver without a share (see Driver.evidence_strength)."""
        strength = "low" if not evidence else (conf or evidence_strength(share))
        return Driver(driver=kind, rank=1, text_key=f"root_cause.driver.{kind}", params=params,
                      share_pct=_r(share, 1), evidence_strength=strength, evidence=evidence or [])  # fmt: skip

    @staticmethod
    def _baseline(period: Period, days: int = BASELINE_DAYS) -> Period:
        start = pd.Timestamp(period.start)
        return Period(start=(start - pd.Timedelta(days=days)).date(), end=(start - pd.Timedelta(days=1)).date())

    @staticmethod
    def _branch_days(ctx: RunContext, branch: str, p: Period) -> pd.DataFrame:
        d = ctx.marts.branch_daily
        d = d[(d["branch_id"].astype(str) == branch) & d["business_date"].between(pd.Timestamp(p.start),
                                                                                 pd.Timestamp(p.end))]  # fmt: skip
        return d[d["is_final"].astype(bool)]  # a day still being sold is not a day to compare

    def _season(self, a: Alert) -> list[Driver]:
        """The period holds Ramadan days or an Eid / public holiday (the alert's calendar_context, from the calendar
        tables): a different level is normal then, so a seasonal change is never presented as a fault."""
        if a.calendar_context is None:
            return []
        ev = Evidence(
            metric="calendar_context", unit="count", period=a.period, source="calendar"
        )  # the calendar tables
        return [Driver(driver="calendar_season", rank=1, text_key=f"root_cause.driver.calendar_season_{a.calendar_context}",
                       params={}, evidence_strength="medium", evidence=[ev])]  # fmt: skip

    def _gap(self, ctx: RunContext, a: Alert) -> list[Driver]:
        d = self._branch_days(ctx, a.branch_id, a.period)
        missing = int(d["is_missing_day"].astype(bool).sum())
        if not missing:
            return []
        days = [x.date().isoformat() for x in d.loc[d["is_missing_day"].astype(bool), "business_date"]]
        shown = ", ".join(days[:MAX_GAP_DATES]) + (
            f" (+{len(days) - MAX_GAP_DATES})" if len(days) > MAX_GAP_DATES else ""
        )
        ev = Evidence(metric="days_without_sales", unit="count", value=missing, period=a.period, source="sales-lines")
        return [self._driver("data_gap", conf="high", evidence=[ev], count=missing, dates=shown)]

    # ------------------------------------------------------------ sales drop / spike
    def _sales(self, ctx: RunContext, a: Alert) -> tuple[list[Driver], list[str]]:
        base = self._baseline(a.period)
        now = self._branch_days(ctx, a.branch_id, a.period)
        now = now[~now["is_missing_day"].astype(bool)]
        before = self._branch_days(ctx, a.branch_id, base)
        before = before[~before["is_missing_day"].astype(bool)]
        if now.empty or before.empty:
            return [], ["baseline"]
        by_dow = before.groupby(before["business_date"].dt.day_of_week)[["net_sales", "orders"]].mean()
        dows = now["business_date"].dt.day_of_week
        if not set(dows).issubset(by_dow.index):
            return [], ["baseline"]
        exp = by_dow.loc[dows].sum()
        s1, o1 = float(now["net_sales"].sum()), float(now["orders"].sum())
        s0, o0 = float(exp["net_sales"]), float(exp["orders"])
        drivers: list[Driver] = []
        n = len(now)
        if min(s1, s0, o1, o0) > 0 and abs(math.log(s1 / s0)) > 1e-9:
            ds, do = math.log(s1 / s0), math.log(o1 / o0)
            parts = {"orders_change": do / ds * 100, "order_value_change": (ds - do) / ds * 100}
            values: dict[str, tuple[str, Literal["money", "count"], float, float]] = {
                "orders_change": ("orders_per_day", "count", o1 / n, o0 / n),
                "order_value_change": ("aov", "money", s1 / o1, s0 / o0),
            }
            for kind in sorted(parts, key=lambda k: -parts[k]):
                share = parts[kind]
                if share < MIN_SHARE:
                    continue
                metric, unit, v1, v0 = values[kind]
                ev = Evidence(metric=metric, unit=unit, value=_r(v1), baseline=_r(v0), period=a.period,
                              baseline_period=base, source="sales-lines")  # fmt: skip
                drivers.append(self._driver(kind, share, evidence=[ev], now=_r(v1), before=_r(v0),
                                            pct=_r(_pct(v1, v0), 1)))  # fmt: skip
        drivers += self._products_moved(ctx, a, base, n, s1 - s0, s0)
        drivers += self._channel(now, before, a, base)
        return drivers, []

    def _products_moved(
        self, ctx: RunContext, a: Alert, base: Period, n: int, change: float, s0: float
    ) -> list[Driver]:
        """The products whose sales moved most in the alert's direction, as a share of the branch's change."""
        if not change:
            return []
        p = ctx.marts.product_daily
        p = p[p["branch_id"].astype(str) == a.branch_id]
        in_now = p["business_date"].between(pd.Timestamp(a.period.start), pd.Timestamp(a.period.end))
        in_base = p["business_date"].between(pd.Timestamp(base.start), pd.Timestamp(base.end))
        now_s = p[in_now].groupby("product_id")["net_sales"].sum()
        before_s = p[in_base].groupby("product_id")["net_sales"].sum()
        if before_s.sum() > 0:  # the same weekday-adjusted expectation as the branch total (s0), split by product
            before_s = before_s * (s0 / before_s.sum())
        delta = now_s.reindex(now_s.index.union(before_s.index), fill_value=0.0) - before_s.reindex(
            now_s.index.union(before_s.index), fill_value=0.0
        )
        delta = delta[delta * change > 0].sort_values(key=lambda x: -x.abs())
        out = []
        for product, dv in delta.head(MAX_PRODUCTS).items():
            share = dv / change * 100
            if share < MIN_SHARE:
                break
            ev = Evidence(metric="net_sales", unit="money", value=_r(now_s.get(product, 0.0)),
                          baseline=_r(before_s.get(product, 0.0)), period=a.period, baseline_period=base,
                          source="sales-lines", product_id=str(product))  # fmt: skip
            out.append(self._driver("product_contribution", share, evidence=[ev], product_id=str(product),
                                    change=_r(dv)))  # fmt: skip
        return out

    def _channel(self, now: pd.DataFrame, before: pd.DataFrame, a: Alert, base: Period) -> list[Driver]:
        cols = [c for c in now.columns if c.startswith("share_") and now[c].notna().any()]
        moves = {c: (float(now[c].mean()) - float(before[c].mean())) * 100 for c in cols if before[c].notna().any()}
        if not moves:
            return []
        col = max(moves, key=lambda c: abs(moves[c]))
        if abs(moves[col]) < CHANNEL_POINTS:
            return []
        ev = Evidence(metric=col, unit="pct", value=_r(float(now[col].mean()) * 100, 1),
                      baseline=_r(float(before[col].mean()) * 100, 1), period=a.period, baseline_period=base,
                      source="orders")  # fmt: skip
        return [self._driver("channel_shift", conf="low", evidence=[ev], channel=col.removeprefix("share_"),
                             points=_r(moves[col], 1))]  # fmt: skip

    # ------------------------------------------------------------ product decline
    @staticmethod
    def _window(p: pd.DataFrame, w: Period) -> pd.DataFrame:
        part = p[p["business_date"].between(pd.Timestamp(w.start), pd.Timestamp(w.end))]
        return part.groupby("product_id")[["qty", "net_sales"]].sum()

    def _product(self, ctx: RunContext, a: Alert) -> tuple[list[Driver], list[str]]:
        days = (pd.Timestamp(a.period.end) - pd.Timestamp(a.period.start)).days + 1
        prior = self._baseline(a.period, days)
        p = ctx.marts.product_daily
        p = p[p["branch_id"].astype(str) == a.branch_id]
        now, before = self._window(p, a.period), self._window(p, prior)
        prod = str(a.product_id)
        drivers: list[Driver] = []
        q1, q0 = float(now["qty"].get(prod, 0.0)), float(before["qty"].get(prod, 0.0))
        if q1 > 0 and q0 > 0:
            up1, up0 = float(now.loc[prod, "net_sales"]) / q1, float(before.loc[prod, "net_sales"]) / q0
            change = _pct(up1, up0)
            if change is not None and change >= PRICE_PCT:
                ev = Evidence(metric="net_price_per_unit", unit="money", value=_r(up1), baseline=_r(up0),
                              period=a.period, baseline_period=prior, source="sales-lines", product_id=prod)  # fmt: skip
                drivers.append(self._driver("price_change", conf="medium", evidence=[ev], product_id=prod,
                                            now=_r(up1), before=_r(up0), pct=_r(change, 1)))  # fmt: skip
        trend = _pct(float(now["qty"].sum()) - q1, float(before["qty"].sum()) - q0)  # the rest of the branch
        if trend is not None and trend <= -TREND_PCT:
            ev = Evidence(metric="units_rest_of_branch", unit="count", value=_r(float(now["qty"].sum()) - q1),
                          baseline=_r(float(before["qty"].sum()) - q0), period=a.period, baseline_period=prior,
                          source="sales-lines")  # fmt: skip
            drivers.append(self._driver("branch_trend", conf="medium", evidence=[ev], pct=_r(abs(trend), 1)))
        drivers += self._substitute(ctx, now, before, prod, q0 - q1, a, prior)
        return drivers, ["stock_outs"]  # no per-product stock data: a stock-out looks like a decline

    def _substitute(self, ctx: RunContext, now: pd.DataFrame, before: pd.DataFrame, prod: str, lost: float,
                    a: Alert, prior: Period) -> list[Driver]:  # fmt: skip
        """The product of the same category whose units rose most, when that rise covers MIN_SHARE of the loss."""
        products = ctx.snapshot.tables.get("products")
        if products is None or lost <= 0:
            return []
        if "category" not in products or "product_id" not in products:
            return []
        cat = products.assign(product_id=products["product_id"].astype(str)).set_index("product_id")["category"]
        if prod not in cat.index:
            return []
        peers = [x for x in cat.index[cat == cat[prod]] if x != prod]
        rise = (now["qty"].reindex(peers, fill_value=0.0) - before["qty"].reindex(peers, fill_value=0.0)).dropna()
        if rise.empty or rise.max() <= 0 or rise.max() / lost * 100 < MIN_SHARE:
            return []
        other = str(rise.idxmax())
        share = float(rise.max()) / lost * 100
        ev = Evidence(metric="units", unit="count", value=_r(float(now["qty"].get(other, 0.0))),
                      baseline=_r(float(before["qty"].get(other, 0.0))), period=a.period, baseline_period=prior,
                      source="sales-lines", product_id=other)  # fmt: skip
        return [self._driver("substitution", min(share, 100.0), evidence=[ev], product_id=prod, other_id=other,
                             units=_r(float(rise.max()), 1))]  # fmt: skip

    # ------------------------------------------------------------ food cost %
    def _food_cost(self, ctx: RunContext, a: Alert) -> tuple[list[Driver], list[str]]:
        base = self._baseline(a.period)
        p = ctx.marts.product_daily
        p = p[p["branch_id"].astype(str) == a.branch_id]
        windows = []
        for w in (a.period, base):
            part = p[p["business_date"].between(pd.Timestamp(w.start), pd.Timestamp(w.end))]
            g = part.groupby("product_id").agg(qty=("qty", "sum"), net_sales=("net_sales", "sum"),
                                               cost=("cost", lambda c: c.sum(min_count=len(c))))  # fmt: skip
            windows.append(g)
        now, before = windows
        known = now.index.intersection(before.index)
        known = [x for x in known if now.loc[x, "cost"] == now.loc[x, "cost"] and before.loc[x, "cost"] == before.loc[x, "cost"]
                 and now.loc[x, "net_sales"] > 0 and before.loc[x, "net_sales"] > 0]  # fmt: skip
        drivers: list[Driver] = []
        if known:
            n1, n0 = now.loc[known], before.loc[known]
            s1, s0 = n1["net_sales"] / n1["net_sales"].sum(), n0["net_sales"] / n0["net_sales"].sum()
            c1, c0 = n1["cost"] / n1["net_sales"] * 100, n0["cost"] / n0["net_sales"] * 100
            mix = ((s1 - s0) * c0).sum()
            rate_by = s1 * (c1 - c0)
            total = mix + rate_by.sum()
            if abs(total) < MIN_POINTS:  # no new change: the level was already there (an alert is about a level)
                ev = Evidence(metric="food_cost_pct", unit="pct", period=a.period, baseline_period=base,
                              value=_r(float(n1["cost"].sum() / n1["net_sales"].sum() * 100), 1),
                              baseline=_r(float(n0["cost"].sum() / n0["net_sales"].sum() * 100), 1),
                              source="sales-lines")  # fmt: skip
                drivers.append(self._driver("persistent_level", conf="medium", evidence=[ev], now=ev.value,
                                            before=ev.baseline))  # fmt: skip
            elif total >= MIN_POINTS:
                if mix / total * 100 >= MIN_SHARE:
                    top = ((s1 - s0) * c0).idxmax()
                    ev = Evidence(metric="sales_share", unit="pct", value=_r(float(s1[top]) * 100, 1),
                                  baseline=_r(float(s0[top]) * 100, 1), period=a.period, baseline_period=base,
                                  source="sales-lines", product_id=str(top))  # fmt: skip
                    drivers.append(self._driver("mix_shift", mix / total * 100, evidence=[ev], product_id=str(top),
                                                points=_r(mix, 2)))  # fmt: skip
                for prod, contrib in rate_by.sort_values(ascending=False).head(MAX_PRODUCTS).items():
                    share = contrib / total * 100
                    if share < MIN_SHARE:
                        break
                    uc1, uc0 = n1.loc[prod, "cost"] / n1.loc[prod, "qty"], n0.loc[prod, "cost"] / n0.loc[prod, "qty"]
                    up1, up0 = (
                        n1.loc[prod, "net_sales"] / n1.loc[prod, "qty"],
                        n0.loc[prod, "net_sales"] / n0.loc[prod, "qty"],
                    )
                    cost_up = math.log(uc1 / uc0) if uc0 > 0 and uc1 > 0 else 0.0
                    price_down = -math.log(up1 / up0) if up0 > 0 and up1 > 0 else 0.0
                    kind, v1, v0, metric = (("unit_cost_up", uc1, uc0, "unit_cost") if cost_up >= price_down
                                            else ("unit_price_down", up1, up0, "net_price_per_unit"))  # fmt: skip
                    ev = Evidence(metric=metric, unit="money", value=_r(v1), baseline=_r(v0), period=a.period,
                                  baseline_period=base, source="sales-lines",
                                  product_id=str(prod))  # fmt: skip
                    drivers.append(self._driver(kind, share, evidence=[ev], product_id=str(prod), now=_r(v1),
                                                before=_r(v0), pct=_r(_pct(v1, v0), 1)))  # fmt: skip
        drivers += self._discounts(ctx, a, base)
        return sorted(drivers, key=lambda d: -(d.share_pct or 0)), ["supplier_invoices"]

    @staticmethod
    def _discounts(ctx: RunContext, a: Alert, base: Period) -> list[Driver]:
        s = ctx.marts.sales
        if "discount" not in s:
            return []
        s = s[s["branch_id"].astype(str) == a.branch_id]
        shares = []
        for w in (a.period, base):
            part = s[s["business_date"].between(pd.Timestamp(w.start), pd.Timestamp(w.end))]
            gross = float(part["net_amount"].sum() + part["discount"].sum())
            shares.append(float(part["discount"].sum()) / gross * 100 if gross > 0 else None)
        if None in shares or shares[0] - shares[1] < DISCOUNT_POINTS:  # type: ignore[operator]
            return []
        ev = Evidence(metric="discount_share", unit="pct", value=_r(shares[0], 1), baseline=_r(shares[1], 1),
                      period=a.period, baseline_period=base, source="sales-lines")  # fmt: skip
        return [RootCauseEngine._driver("discounts_up", conf="medium", evidence=[ev], now=_r(shares[0], 1),
                                        before=_r(shares[1], 1))]  # fmt: skip

    # ------------------------------------------------------------ waste %
    def _waste(self, ctx: RunContext, a: Alert) -> tuple[list[Driver], list[str]]:
        base = self._baseline(a.period)
        waste = ctx.snapshot.tables.get("waste")
        if waste is None:
            return [], ["waste_records"]
        w = waste[waste["branch_id"].astype(str) == a.branch_id].assign(day=pd.to_datetime(waste["waste_date"]))
        n1 = (pd.Timestamp(a.period.end) - pd.Timestamp(a.period.start)).days + 1
        part = {k: w[w["day"].between(pd.Timestamp(p.start), pd.Timestamp(p.end))]
                for k, p in (("now", a.period), ("base", base))}  # fmt: skip
        drivers: list[Driver] = []
        covered = self._branch_days(ctx, a.branch_id, base)
        base_days = int((~covered["is_missing_day"].astype(bool)).sum())
        if base_days < MIN_BASELINE_DAYS:  # unknown is never zero
            return [], ["baseline"]
        now_day = float(part["now"]["cost"].sum()) / n1
        base_day = float(part["base"]["cost"].sum()) / base_days
        steady = now_day <= base_day * (1 + WASTE_RISE)  # waste per day did not rise: a standing level
        if steady:
            ev = Evidence(metric="waste_cost_per_day", unit="money", value=_r(now_day), baseline=_r(base_day),
                          period=a.period, baseline_period=base, source="waste")  # fmt: skip
            drivers.append(self._driver("persistent_level", conf="medium", evidence=[ev], now=ev.value,
                                        before=ev.baseline))  # fmt: skip
        for kind, col in () if steady else (("waste_item", "item_id"), ("waste_reason", "reason")):
            per_day_now = part["now"].groupby(col)["cost"].sum() / n1
            per_day_base = part["base"].groupby(col)["cost"].sum() / base_days
            idx = per_day_now.index.union(per_day_base.index)
            rise = per_day_now.reindex(idx, fill_value=0.0) - per_day_base.reindex(idx, fill_value=0.0)
            total = float(rise[rise > 0].sum())
            for key, dv in (
                rise[rise > 0].sort_values(ascending=False).head(1 if kind == "waste_reason" else MAX_PRODUCTS).items()
            ):
                share = dv / total * 100 if total else None
                ev = Evidence(metric="waste_cost_per_day", unit="money", value=_r(float(per_day_now.get(key, 0.0))),
                              baseline=_r(float(per_day_base.get(key, 0.0))), period=a.period, baseline_period=base,
                              source="waste", item_id=str(key) if col == "item_id" else None)  # fmt: skip
                drivers.append(self._driver(kind, share, evidence=[ev], key=(clean_text(key, 60) or "?") if col == "reason" else str(key),
                                            now=_r(float(per_day_now.get(key, 0.0))),
                                            before=_r(float(per_day_base.get(key, 0.0)))))  # fmt: skip
        sales_now = self._branch_days(ctx, a.branch_id, a.period)
        sales_base = self._branch_days(ctx, a.branch_id, base)
        v1, v0 = sales_now["net_sales"].mean(), sales_base["net_sales"].mean()
        change = _pct(float(v1), float(v0)) if pd.notna(v1) and pd.notna(v0) else None
        if change is not None and change <= -TREND_PCT:
            ev = Evidence(metric="net_sales_per_day", unit="money", value=_r(float(v1)), baseline=_r(float(v0)),
                          period=a.period, baseline_period=base, source="sales-lines")  # fmt: skip
            drivers.append(self._driver("sales_down", conf="medium", evidence=[ev], pct=_r(change, 1)))
        return drivers, []

    # ------------------------------------------------------------ forecast drift
    def _drift(self, ctx: RunContext, a: Alert) -> tuple[list[Driver], list[str]]:
        drivers: list[Driver] = []
        fc = ctx.upstream("forecast")
        summary = fc.data.get("accuracy") if fc is not None else None
        if summary is not None:
            row = summary[(summary["branch_id"] == a.branch_id) & (summary["horizon_bucket"] == "1-7")
                          & (summary["segment"] == "all")]  # fmt: skip
            bias = float(row["bias_pct"].iloc[0]) if len(row) else float("nan")
            if math.isfinite(bias) and abs(bias) >= BIAS_PCT:
                ev = Evidence(metric="bias_pct", unit="pct", value=_r(bias, 1), period=a.period,
                              source="forecast-accuracy")  # fmt: skip
                drivers.append(self._driver("forecast_over" if bias > 0 else "forecast_under", conf="medium",
                                            evidence=[ev], pct=_r(abs(bias), 1)))  # fmt: skip
        end = pd.Timestamp(a.period.end)
        recent = Period(start=(end - pd.Timedelta(days=LEVEL_DAYS - 1)).date(), end=end.date())
        earlier = self._baseline(recent)
        d1 = self._branch_days(ctx, a.branch_id, recent)["net_sales"].mean()
        d0 = self._branch_days(ctx, a.branch_id, earlier)["net_sales"].mean()
        change = _pct(float(d1), float(d0)) if pd.notna(d1) and pd.notna(d0) else None
        if change is not None and abs(change) >= TREND_PCT:
            ev = Evidence(metric="net_sales_per_day", unit="money", value=_r(float(d1)), baseline=_r(float(d0)),
                          period=recent, baseline_period=earlier, source="sales-lines")  # fmt: skip
            drivers.append(self._driver("level_shift", conf="medium", evidence=[ev], pct=_r(change, 1)))
        return drivers, []
