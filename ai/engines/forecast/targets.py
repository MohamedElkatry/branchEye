"""Step 5b / C-002: forecast targets besides net_sales: `orders` and `aov` (BE_FORECAST_TARGETS).

    BE_FORECAST_TARGETS   comma-separated, from TARGETS; default "net_sales" (the 0.14.0 output, unchanged).
                          "net_sales,orders,aov" publishes one ForecastResult per target in the same run.

    net_sales  the engine as it is (the result `result`)
    orders     the same pipeline on the daily order count (data checks, candidates incl. the pooled and foundation
               models fitted on orders, backtest, selection, rule 7 gate, bias correction, conformal intervals),
               unit "count". Validated on the second public benchmark, whose target is a daily count.
    aov        forecast net_sales / forecast orders per branch-day (C-002: AOV published as the ratio of the two
               forecasts, so the three always agree), for branches served in both. Unit "money". A day whose orders
               forecast is 0 (a declared closure) has no AOV point. No interval (a ratio of two intervals is not an
               80% interval) and no backtest of its own: the branch says so in its selection reason and intervals.

A target the tenant's data cannot support (no order counts) is not published; the run warns why. Off by default:
.NET stores one ForecastResult per target (C-002), and the flag is turned on once it does.
"""

from __future__ import annotations

import os
from collections.abc import Mapping

from contracts.results import TARGETS, ForecastBranch, ForecastPoint

UNITS = {"net_sales": "money", "orders": "count", "aov": "money"}
AOV_MODEL = "net_sales_over_orders"


def parse(env: Mapping[str, str]) -> tuple[str, ...]:
    raw = [t.strip() for t in env.get("BE_FORECAST_TARGETS", "net_sales").split(",") if t.strip()]
    bad = [t for t in raw if t not in TARGETS]
    if bad:
        raise ValueError(f"BE_FORECAST_TARGETS: unknown targets {bad}; known: {list(TARGETS)}")
    if "aov" in raw and "orders" not in raw:
        raise ValueError("BE_FORECAST_TARGETS: aov needs orders (it is forecast net_sales / forecast orders)")
    return tuple(t for t in TARGETS if t in raw or t == "net_sales")  # net_sales is always forecast


# net_sales only by default (C-002 pending in .NET's store; CHANGELOG, accuracy round 2)
ENABLED_TARGETS = parse(os.environ)


def config() -> dict[str, object]:
    return {"TARGETS": list(ENABLED_TARGETS), "AOV_MODEL": AOV_MODEL}


def aov(
    sales_branches: list[ForecastBranch],
    sales_points: list[ForecastPoint],
    order_branches: list[ForecastBranch],
    order_points: list[ForecastPoint],
    version: str,
) -> tuple[list[ForecastBranch], list[ForecastPoint]]:
    """AOV branches and points from the two served forecasts (see the module doc)."""
    from engines.forecast.intervals import no_intervals

    served_orders = {b.branch_id: b for b in order_branches if b.status != "excluded"}
    orders_at = {(p.branch_id, p.date): p for p in order_points}
    sales_by_branch: dict[str, list[ForecastPoint]] = {}
    for p in sales_points:
        sales_by_branch.setdefault(p.branch_id, []).append(p)
    branches: list[ForecastBranch] = []
    points: list[ForecastPoint] = []
    for b in sales_branches:
        o = served_orders.get(b.branch_id)
        if b.status == "excluded" or o is None:
            why = "net_sales not forecast" if b.status == "excluded" else "orders not forecast"
            branches.append(b.model_copy(update=dict(status="excluded", model=None, reasons=[*b.reasons, why])))
            continue
        reason = (
            f"AOV = forecast net_sales ({b.model}) / forecast orders ({o.model}); not backtested on its own, no "
            "interval (a ratio of two intervals is not an 80% interval)"
        )
        update = dict(served=AOV_MODEL, decision="not_backtested", reason=reason)
        selection = b.selection.model_copy(update=update) if b.selection else None
        branches.append(
            b.model_copy(
                update=dict(
                    model=AOV_MODEL,
                    model_version=f"{AOV_MODEL}@{version}",
                    backtests=[],
                    selection=selection,
                    intervals=no_intervals(reason),
                )
            )
        )
        for p in sales_by_branch.get(b.branch_id, []):
            q = orders_at.get((p.branch_id, p.date))
            if q is None or q.point <= 0:
                continue  # closed, or no orders forecast that day: no AOV point
            points.append(
                p.model_copy(
                    update=dict(
                        target="aov", point=round(p.point / q.point, 2), method="model", source_date=None,
                        source_value=None, lower=None, upper=None, interval_level=None,
                    )
                )
            )  # fmt: skip
    return branches, points
