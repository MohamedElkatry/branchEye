"""Price elasticity and Expected Impact (C-050): per branch and product, how units sold respond to the net price,
estimated from the product's own price history, and the money effect of a small price move where that is supported.
Published to POST /ai/results/price-elasticity. Feeds Insights ("Expected Impact") and Menu Engineering suggestions.

    BE_PRICE_ELASTICITY   "1" (default): on. "0": skipped.
    BE_EXPECTED_IMPACT    "0" (default): the Expected Impact (money) is NOT published: no suggestion, no figure, and
                          the strategic assessment never shows one (C-053). "1": experimental, published only for
                          estimates that pass IMPACT_* (below): at least IMPACT_MIN_DAYS trading days, a real price
                          change (two levels each held IMPACT_MIN_LEVEL_DAYS days, IMPACT_MIN_SPREAD_PCT apart) and a
                          95% range of the elasticity entirely below zero and no wider than MAX_HIGH_WIDTH. The figure
                          then says profit or revenue, currency, period and assumptions.

Per product over the last WINDOW_DAYS days (final trading days with sales):
  estimate    log(units) ~ log(net price per unit) + weekday, ordinary least squares; elasticity = the price coefficient,
              95% range from its standard error. Needs MIN_DAYS days, price levels that differ by MIN_PRICE_SPREAD_PCT
              and each held for MIN_LEVEL_DAYS days, else `not_enough_data` (few_days, no_price_change).
  confidence  high: the estimate is clearly negative (|t| >= 3) and its range is no wider than MAX_HIGH_WIDTH;
              medium: |t| >= 2; below that, or a positive elasticity (confounded: a promotion, a season),
              `unreliable_estimate`, no number is shown.
  impact      a move of STEP_PCT up or down (whichever helps): units x (1+s)^elasticity, margin = (price - unit cost) x units
              (revenue if the cost is unknown), per IMPACT_DAYS days at the last IMPACT_DAYS days' volume. Offered only at
              medium or high confidence AND when the impact is positive at both ends of the elasticity's range.
A suggestion only. Nothing is priced by the AI.
"""

from __future__ import annotations

import math
import os

from typing import Any

import numpy as np
import pandas as pd

from contracts.common import Period
from connect.text import clean_text
from contracts.data import money_currency
from contracts.results import (
    ElasticityItem,
    ExpectedImpactInfo,
    ImpactConditions,
    ElasticitySummary,
    EngineRun,
    PriceElasticityResult,
    PriceSuggestion,
)
from engines.rounding import r as _round
from engines.base import Engine, EngineOutput, RunContext

ENABLED = os.environ.get("BE_PRICE_ELASTICITY", "1").strip() != "0"
EXPECTED_IMPACT = os.environ.get("BE_EXPECTED_IMPACT", "0").strip() == "1"  # off unless validated and switched on
IMPACT_MIN_DAYS = 90
IMPACT_MIN_SPREAD_PCT = 10.0
IMPACT_MIN_LEVEL_DAYS = 10
WINDOW_DAYS = 180
MIN_DAYS = 56
MIN_PRICE_SPREAD_PCT = 5.0
MIN_LEVEL_DAYS = 7
MAX_HIGH_WIDTH = 1.0  # the 95% range of the elasticity, wide
STEP_PCT = 5.0
IMPACT_DAYS = 28
Z95 = 1.96
FDR_Q = 0.05  # Benjamini-Hochberg across every product tested in the run (P2-5, C-065)
MIN_T = 2.5  # daily data is autocorrelated, so the plain standard error is optimistic: stricter than 2


_r = _round


def _basis_sum(sugg: list[PriceSuggestion], basis: str) -> float | None:
    same = [s.expected_impact for s in sugg if s.impact_basis == basis]
    return _r(sum(same)) if same else None


def estimate(df: pd.DataFrame) -> tuple[float, float, float, int] | str:
    """(elasticity, standard error, t, days) from a frame with `date`, `qty`, `price`; or the reason there is none."""
    d = df[(df["qty"] > 0) & (df["price"] > 0)]
    if len(d) < MIN_DAYS:
        return "few_days"
    level = (d["price"] / d["price"].median()).round(2)  # price levels, 2 decimals of the median
    held = level.value_counts()
    big = held[held >= MIN_LEVEL_DAYS].index
    if len(big) < 2 or (max(big) - min(big)) * 100 < MIN_PRICE_SPREAD_PCT:
        return "no_price_change"
    y = np.log(d["qty"].to_numpy(float))
    x = np.log(d["price"].to_numpy(float))
    dow = pd.get_dummies(d["date"].dt.day_of_week, drop_first=True).to_numpy(float)
    design = np.column_stack([np.ones(len(d)), x, dow])
    beta, *_ = np.linalg.lstsq(design, y, rcond=None)
    resid = y - design @ beta
    dof = len(d) - design.shape[1]
    if dof <= 0:
        return "few_days"
    sigma2 = float(resid @ resid) / dof
    cov = sigma2 * np.linalg.pinv(design.T @ design)
    se = math.sqrt(max(float(cov[1, 1]), 0.0))
    if se <= 0:
        return "unreliable_estimate"
    return float(beta[1]), se, float(beta[1]) / se, len(d)


def p_value(t: float) -> float:
    """Two-sided p-value of a t statistic, normal approximation (a window holds over 50 days)."""
    return math.erfc(abs(t) / math.sqrt(2))


def bh_q_values(p: dict[Any, float]) -> dict[Any, float]:
    """Benjamini-Hochberg adjusted p-values: with hundreds of products tested, a few clear a plain |t| gate by chance,
    so an estimate is kept only when its adjusted p-value is at most FDR_Q (the expected share of false findings)."""
    order = sorted(p, key=lambda k: (p[k], str(k)))
    m, out, running = len(order), {}, 1.0
    for rank in range(m, 0, -1):  # from the largest p down: q_k = min(q_{k+1}, p_k * m / k)
        k = order[rank - 1]
        running = min(running, p[k] * m / rank)
        out[k] = running
    return out


def impact_checks(d: pd.DataFrame, lo: float, hi: float) -> list[str]:
    """The conditions an estimate fails before its Expected Impact may be published (C-053): `sample` (too few trading
    days), `price_change` (no two price levels, each held long enough and far enough apart: not a real change) and
    `interval` (the 95% range of the elasticity touches zero or is too wide)."""
    failed: list[str] = []
    if len(d) < IMPACT_MIN_DAYS:
        failed.append("sample")
    level = (d["price"] / d["price"].median()).round(2)
    held = level.value_counts()
    big = held[held >= IMPACT_MIN_LEVEL_DAYS].index
    if len(big) < 2 or (max(big) - min(big)) * 100 < IMPACT_MIN_SPREAD_PCT:
        failed.append("price_change")
    if not (hi < 0 and hi - lo <= MAX_HIGH_WIDTH):
        failed.append("interval")
    return failed


def impact(price: float, cost: float | None, units: float, elasticity: float, step: float) -> float:
    """Change of margin (revenue when the cost is unknown) from moving the price by `step` (a fraction), same units."""
    q1 = units * (1 + step) ** elasticity
    c = cost or 0.0
    return (price * (1 + step) - c) * q1 - (price - c) * units


class PriceElasticityEngine(Engine):
    name = "price_elasticity"
    version = "0.1.0"
    depends_on = ()  # C-055: no engine reads the metrics output (every engine reads the shared marts), so a failed
    # metrics run must not skip it; `metrics` stays an ordering dependency
    optional_deps = ("metrics",)
    requires = ("sales",)
    result_kind = "price-elasticity"

    def run(self, ctx: RunContext) -> EngineOutput:
        if not ENABLED:
            return EngineOutput(status="skipped", warnings=["price_elasticity: off (BE_PRICE_ELASTICITY=0)"])
        snap, m = ctx.snapshot, ctx.marts
        p = m.product_daily.assign(
            branch_id=lambda d: d["branch_id"].astype(str), product_id=lambda d: d["product_id"].astype(str)
        )
        names = {}
        if (prod := snap.tables.get("products")) is not None:
            names = {str(i): clean_text(n) for i, n in zip(prod["product_id"], prod["name"], strict=True)}
        items: list[ElasticityItem] = []
        tests: dict[tuple[str, str], float] = {}  # every product with an estimate: its p-value
        for branch, until in m.complete_until.items():
            end = pd.Timestamp(until)
            g = p[
                (p["branch_id"] == str(branch))
                & p["business_date"].between(end - pd.Timedelta(days=WINDOW_DAYS - 1), end)
            ]
            for product, rows in g.groupby("product_id"):
                items.append(self._item(str(branch), str(product), names.get(str(product)), rows, end, tests))
        qs = bh_q_values(tests)
        for i, it in enumerate(items):
            q = qs.get((it.branch_id, it.product_id))
            if q is None or it.status != "estimated":
                continue
            if q > FDR_Q:  # significant alone, not after testing this many products
                items[i] = ElasticityItem(
                    status="not_enough_data", reason="multiple_testing", q_value=_r(q, 4), branch_id=it.branch_id,
                    product_id=it.product_id, name=it.name, days_used=it.days_used, price_min=it.price_min,
                    price_max=it.price_max, current_price=it.current_price, unit_cost=it.unit_cost)  # fmt: skip
            else:
                it.q_value = _r(q, 4)
        items.sort(
            key=lambda i: (-(i.suggestion.expected_impact if i.suggestion else -1e18), i.branch_id, i.product_id)
        )
        sugg = [i.suggestion for i in items if i.suggestion]
        for sg in sugg:
            sg.currency = money_currency(snap.capabilities)  # the figure names its currency (C-053)
        result = PriceElasticityResult(
            run=EngineRun(run_id=ctx.run_id, tenant_id=snap.tenant_id, engine_name=self.name,
                          engine_version=self.version, input_snapshot_id=snap.snapshot_id,
                          period=Period(start=snap.window[0], end=snap.window[1])),
            currency=money_currency(snap.capabilities), window_days=WINDOW_DAYS, step_pct=STEP_PCT,
            summary=ElasticitySummary(items=len(items), tests_run=len(tests), fdr_q=FDR_Q, estimated=sum(i.status == "estimated" for i in items),
                                      suggestions=len(sugg), impact_days=IMPACT_DAYS,
                                      expected_impact=_basis_sum(sugg, "margin"),
                                      expected_impact_revenue_only=_basis_sum(sugg, "revenue")),  # fmt: skip
            expected_impact=ExpectedImpactInfo(
                status="on" if EXPECTED_IMPACT else "off",
                conditions=ImpactConditions(min_days=IMPACT_MIN_DAYS, min_price_spread_pct=IMPACT_MIN_SPREAD_PCT,
                                            min_level_days=IMPACT_MIN_LEVEL_DAYS,
                                            max_interval_width=MAX_HIGH_WIDTH) if EXPECTED_IMPACT else None),
            items=items, data_origin=snap.capabilities.data_origin or "unknown",
        )  # fmt: skip
        return EngineOutput(data={"price_elasticity": items}, result=result.model_dump(mode="json"))

    def _item(
        self,
        branch: str,
        product: str,
        name: str | None,
        rows: pd.DataFrame,
        end: pd.Timestamp,
        tests: dict[tuple[str, str], float] | None = None,
    ) -> ElasticityItem:
        d = rows[rows["qty"] > 0].assign(date=lambda x: x["business_date"], price=lambda x: x["net_sales"] / x["qty"])
        base: dict[str, Any] = dict(branch_id=branch, product_id=product, name=name, days_used=len(d))
        if d.empty:
            return ElasticityItem(status="not_enough_data", reason="no_sales", **base)
        recent = d[d["date"] > end - pd.Timedelta(days=IMPACT_DAYS)]
        price = float(recent["net_sales"].sum() / recent["qty"].sum()) if len(recent) else None
        cost = (
            float(recent["cost"].sum() / recent["qty"].sum()) if len(recent) and recent["cost"].notna().all() else None
        )
        spread: dict[str, Any] = dict(price_min=_r(float(d["price"].min())), price_max=_r(float(d["price"].max())), current_price=_r(price),
                      unit_cost=_r(cost))  # fmt: skip
        est = estimate(d)
        if isinstance(est, str):
            return ElasticityItem(status="not_enough_data", reason=est, **base, **spread)
        e, se, t, n = est
        if tests is not None and e < 0:
            tests[(branch, product)] = p_value(t)  # tested: counted whether or not it clears the gates below
        if e >= 0 or abs(t) < MIN_T:  # a positive slope is a promotion or a season, not demand
            return ElasticityItem(status="not_enough_data", reason="unreliable_estimate", **base, **spread)
        lo, hi = e - Z95 * se, e + Z95 * se
        conf = "high" if abs(t) >= 3 and hi - lo <= MAX_HIGH_WIDTH else "medium"
        failed = impact_checks(d, lo, hi) if EXPECTED_IMPACT else []
        suggestion = None
        if EXPECTED_IMPACT and price and not failed:  # off by default: no money figure leaves the engine (C-053)
            suggestion = self._suggest(price, cost, float(recent["qty"].sum()), e, lo, hi)
            if suggestion is not None:
                suggestion.period = Period(start=(end - pd.Timedelta(days=IMPACT_DAYS - 1)).date(), end=end.date())
        return ElasticityItem(status="estimated", elasticity=_r(e), ci_low=_r(lo), ci_high=_r(hi), confidence=conf,
                              suggestion=suggestion, impact_checks_failed=failed, **base, **spread)  # fmt: skip

    @staticmethod
    def _suggest(
        price: float, cost: float | None, units: float, e: float, lo: float, hi: float
    ) -> PriceSuggestion | None:
        best: PriceSuggestion | None = None
        for step in (STEP_PCT / 100, -STEP_PCT / 100):
            vals = [impact(price, cost, units, x, step) for x in (e, lo, hi)]
            if min(vals) > 0 and (best is None or vals[0] > best.expected_impact):  # positive across the whole range
                best = PriceSuggestion(change_pct=round(step * 100, 1), suggested_price=round(price * (1 + step), 2),
                                       expected_impact=round(vals[0], 2), impact_low=round(min(vals), 2),
                                       impact_high=round(max(vals), 2), impact_basis="margin" if cost else "revenue",
                                       impact_days=IMPACT_DAYS, measure="gross_profit" if cost else "revenue",
                                       assumptions=["price_effect_constant", "volume_of_last_period",
                                                    "other_factors_unchanged", "net_price_before_tax"])  # fmt: skip
        return best
