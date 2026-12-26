"""Occasion planning (C-046): Ramadan, Eid and the other calendar occasions coming up, per branch, published to
POST /ai/results/occasion-plans. For any year and date: the spans come from data/occasions.py (the calendar tables),
labelled `expected` until the start is announced and `confirmed` after (the Saudi moon sighting).

    BE_OCCASION_PLANS   "1" (default): on. "0": skipped.

Per branch and occasion that starts within LOOKAHEAD_DAYS of the snapshot's last day (or is under way):
  forecast     the served forecast's days inside the occasion (forecast screen result): daily average sales and orders vs
               the window's other open days, %
  last time    the previous occurrence of the same occasion inside the snapshot, final days only: daily average sales and
               orders vs the BASELINE_DAYS days before it (no occasion day in them), %. Needs MIN_OCCASION_DAYS days
               and MIN_BASELINE_DAYS baseline days, else none (never a guess)
  hours        the busiest hour (orders) on the baseline and on the occasion's days last time, when hourly data exists
  hints        staffing and stock hints from those numbers only (HINT_PCT): extra staff, fewer staff, the peak moves,
               more or less stock; `no_history` when nothing is known. Suggestions only; the AI orders and rosters nothing.
Never uses a day after the snapshot's last day as an actual.
"""

from __future__ import annotations

import os
from datetime import date, timedelta
from typing import Any

import pandas as pd

from contracts.common import Period
from contracts.results import (
    EngineRun,
    OccasionForecast,
    OccasionHint,
    OccasionLastTime,
    OccasionPlan,
    OccasionPlansResult,
)
from data import occasions as occ
from engines.base import Engine, EngineOutput, RunContext

ENABLED = os.environ.get("BE_OCCASION_PLANS", "1").strip() != "0"
LOOKAHEAD_DAYS = 60
BASELINE_DAYS = 28
BASELINE_LOOKBACK_DAYS = 120  # how far back the quiet days may be found (Ramadan alone is 30 days)
SPAN_MARGIN_DAYS = 45  # the calendar runs past the lookahead so a span that starts inside it is whole
MIN_OCCASION_DAYS = 2
MIN_BASELINE_DAYS = 14
HINT_PCT = 10.0  # a change this large (up or down) triggers a staffing or stock hint
MAX_PER_BRANCH = 6


def _pct(now: float | None, before: float | None) -> float | None:
    return None if now is None or not before else round((now - before) / before * 100, 1)


class OccasionPlanEngine(Engine):
    name = "occasion_plans"
    version = "0.1.0"
    depends_on = ()  # C-055: no engine reads the metrics output (every engine reads the shared marts), so a failed
    # metrics run must not skip it; `metrics` stays an ordering dependency
    optional_deps = ("metrics", "forecast_screen")
    requires = ("sales",)
    result_kind = "occasion-plans"

    def run(self, ctx: RunContext) -> EngineOutput:
        if not ENABLED:
            return EngineOutput(status="skipped", warnings=["occasion_plans: off (BE_OCCASION_PLANS=0)"])
        snap, m = ctx.snapshot, ctx.marts
        first, last = snap.window
        screen = None if "forecast_screen" in ctx.unpublished else ctx.upstream("forecast_screen")
        scopes = {s["branch_id"]: s for s in (screen.result["scopes"] if screen and screen.result else [])
                  if s.get("branch_id")}  # fmt: skip
        frames: dict[str | None, pd.DataFrame] = {}
        items: list[OccasionPlan] = []
        warnings: list[str] = []
        for branch in sorted(str(b) for b in m.branch_daily["branch_id"].astype(str).unique()):
            country = m.branch_countries.get(branch)
            if country not in frames:
                try:
                    frames[country] = occ.occasion_frame(
                        first, last + timedelta(days=LOOKAHEAD_DAYS + SPAN_MARGIN_DAYS), country, last
                    )
                except Exception as exc:  # noqa: BLE001 (no calendar is better than no plans)
                    warnings.append(f"occasion_plans: no calendar ({type(exc).__name__})")
                    frames[country] = pd.DataFrame()
            frame = frames[country]
            spans = occ.spans(frame)
            horizon = last + timedelta(days=LOOKAHEAD_DAYS)  # an occasion is listed by its start, in full
            coming = [s for s in spans if s.end > last and s.start <= horizon]
            for span in sorted(coming, key=lambda s: s.start)[:MAX_PER_BRANCH]:
                past = [p for p in spans if p.key == span.key and p.end <= last and p.start > first]
                items.append(self._plan(ctx, branch, span, past[-1] if past else None, frame, scopes.get(branch), last))
        result = OccasionPlansResult(
            run=EngineRun(run_id=ctx.run_id, tenant_id=snap.tenant_id, engine_name=self.name,
                          engine_version=self.version, input_snapshot_id=snap.snapshot_id,
                          period=Period(start=first, end=last), warnings=warnings),
            lookahead_days=LOOKAHEAD_DAYS,
            items=items,
            data_origin=snap.capabilities.data_origin or "unknown",
        )  # fmt: skip
        return EngineOutput(data={"occasion_plans": items}, result=result.model_dump(mode="json"), warnings=warnings)

    # ------------------------------------------------------------ one branch and occasion
    def _plan(self, ctx: RunContext, branch: str, span: occ.Span, past: occ.Span | None, frame: pd.DataFrame,
              scope: dict[str, Any] | None, last: date) -> OccasionPlan:  # fmt: skip
        fc = self._forecast(scope, span)
        lt, hour_then, hour_base = (
            (None, None, None) if past is None else self._last_time(ctx, branch, past, frame, last)
        )
        hints = self._hints(fc, lt, hour_then, hour_base)
        return OccasionPlan(branch_id=branch, occasion=span.key, status="confirmed" if span.confirmed else "expected",
                            start=span.start, end=span.end, days_until=(span.start - last).days, forecast=fc,
                            last_time=lt, busiest_hour_now=hour_base, busiest_hour_last_time=hour_then,
                            hints=hints)  # fmt: skip

    @staticmethod
    def _forecast(scope: dict[str, Any] | None, span: occ.Span) -> OccasionForecast | None:
        if scope is None:
            return None
        days = [
            d
            for d in scope["days"]
            if span.key in d["tags"]
            and span.start <= date.fromisoformat(d["date"]) <= span.end
            and d["day_status"] != "declared_closed"  # a closure's zero sales is not the occasion's effect
        ]
        rest = [
            d
            for d in scope["days"]
            if d["date"] not in {x["date"] for x in days} and d["day_status"] != "declared_closed"
        ]
        if not days or not rest:
            return None

        def avg(rows: list[dict[str, Any]], col: str) -> float | None:
            vals = [r[col] for r in rows if r.get(col) is not None]
            return sum(vals) / len(vals) if len(vals) == len(rows) else None  # a partial average is never shown

        return OccasionForecast(days=len(days), sales_change_pct=_pct(avg(days, "net_sales"), avg(rest, "net_sales")),
                                orders_change_pct=_pct(avg(days, "orders"), avg(rest, "orders")))  # fmt: skip

    def _last_time(self, ctx: RunContext, branch: str, past: occ.Span, frame: pd.DataFrame, last: date
                   ) -> tuple[OccasionLastTime | None, int | None, int | None]:  # fmt: skip
        d = ctx.marts.branch_daily
        d = d[(d["branch_id"].astype(str) == branch) & d["is_final"].astype(bool) & ~d["is_missing_day"].astype(bool)
              & (d["business_date"] <= pd.Timestamp(last))]  # fmt: skip
        any_occasion = frame[list(occ.OCCASIONS)].any(axis=1)
        on = d["business_date"].between(pd.Timestamp(past.start), pd.Timestamp(past.end))
        # the latest BASELINE_DAYS days without any occasion before the span, looking back far enough to pass Ramadan
        quiet = ~d["business_date"].isin(any_occasion.index[any_occasion])
        earlier = d[
            quiet
            & (d["business_date"] < pd.Timestamp(past.start))
            & (d["business_date"] >= pd.Timestamp(past.start) - pd.Timedelta(days=BASELINE_LOOKBACK_DAYS))
        ]
        base = d["business_date"].isin(earlier.sort_values("business_date")["business_date"].tail(BASELINE_DAYS))
        if on.sum() < MIN_OCCASION_DAYS or base.sum() < MIN_BASELINE_DAYS:
            return None, None, None
        o, b = d[on], d[base]
        lt = OccasionLastTime(start=past.start, end=past.end, days_compared=int(on.sum()), baseline_days=int(base.sum()),
                              sales_change_pct=_pct(float(o["net_sales"].mean()), float(b["net_sales"].mean())),
                              orders_change_pct=_pct(float(o["orders"].mean()), float(b["orders"].mean())))  # fmt: skip
        h = ctx.marts.branch_hourly
        h = h[h["branch_id"].astype(str) == branch]

        def busiest(days: pd.DataFrame) -> int | None:
            rows = h[h["business_date"].isin(days["business_date"])]
            by_hour = rows.groupby("hour")["orders"].sum()
            return int(by_hour.idxmax()) if len(by_hour) and by_hour.sum() > 0 else None

        return lt, busiest(o), busiest(b)

    @staticmethod
    def _hints(fc: OccasionForecast | None, lt: OccasionLastTime | None, then: int | None, base: int | None
               ) -> list[OccasionHint]:  # fmt: skip
        """Hints from the forecast's change where it exists, else from last time's; never from nothing."""
        src, basis = (fc, "forecast") if fc and fc.sales_change_pct is not None else (lt, "last_time")
        sales = src.sales_change_pct if src else None
        orders = src.orders_change_pct if src else None
        if sales is None and orders is None:
            return [OccasionHint(kind="no_history", text_key="occasion.hint.no_history")]
        out: list[OccasionHint] = []
        if orders is not None and abs(orders) >= HINT_PCT:
            out.append(OccasionHint(kind="staff_up" if orders > 0 else "staff_down", text_key="occasion.hint.staff_"
                                    + ("up" if orders > 0 else "down"), params={"pct": abs(orders), "basis": basis}))  # fmt: skip
        if then is not None and base is not None and then != base:
            out.append(OccasionHint(kind="peak_shift", text_key="occasion.hint.peak_shift",
                                    params={"from_hour": base, "to_hour": then}))  # fmt: skip
        if sales is not None and abs(sales) >= HINT_PCT:
            out.append(OccasionHint(kind="stock_up" if sales > 0 else "stock_down", text_key="occasion.hint.stock_"
                                    + ("up" if sales > 0 else "down"), params={"pct": abs(sales), "basis": basis}))  # fmt: skip
        return out
