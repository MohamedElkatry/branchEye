"""Forecast screen (C-041): what the Forecast screen shows, per branch and for the network, published to
POST /ai/results/forecast-screen as one ForecastScreenResult. Built only from this run's served forecast; computes
nothing new about the future (every number is a forecast point, a sum of them, or a comparison with the snapshot's
final actual days).

    BE_FORECAST_SCREEN   "1" (default): on. "0": skipped.

Per scope (each forecast branch, and `network` = the sum of the branches):
  first day     the first forecast day (the screen's "tomorrow": the day after the training cutoff): net sales, orders
  vs last 7     first day vs the daily average of the last 7 final actual days, % (the screen's "vs weekly avg")
  next 7        the first 7 forecast days' total; "vs prior 7d" = sales per trading day of those days (not declared or
                suspected closed) vs the last 7 final trading days (like with like for a branch closed one weekday)
  days          the horizon: net sales (+ the published interval for a branch), orders, day_status (C-015) and tags:
                peak / quiet (the day is PEAK_PCT above / below the scope's horizon average), weekend (the country's
                official rest days), payday (the tenant's rule, data/calendar.py; SA default until .NET sends the
                tenant's, C-008), declared_closed / suspected_closure (the forecast's day_status)
  notes         Planning Notes in plain words (i18n keys + params): the busiest and quietest days, the week's trend,
                declared closures, weekdays that look closed but are not declared, payday. No Ramadan or Eid notes
                (launch scope, 24 Dec 2026): the forecast's own calendar handling is unchanged.
  accuracy      the error card: the engine's live accuracy (C-005, BE_FORECAST_ACCURACY), WAPE of the published 1-7
                day-ahead forecasts, `available` once MIN_SCORED_DAYS branch-days are scored for the scope; before
                that `collecting`, and `off` when live accuracy did not run. Never a backtest or demo figure.
Network: a day's total only when every forecast branch has a point that day (never a partial sum); excluded branches
are listed (branches_missing). Intervals are not summed (not additive). Orders: only when the forecast publishes the
`orders` target (C-002); otherwise null and orders_status `hidden`.
"""

from __future__ import annotations

import os
from datetime import date
from typing import Any

import pandas as pd

from contracts.common import Period
from contracts.data import money_currency
from contracts.results import (
    EngineRun,
    ForecastAccuracyCard,
    ForecastScreenDay,
    ForecastScreenResult,
    ForecastScreenScope,
    PlanningNote,
)
from data import calendar as cal
from data import occasions as occ
from engines.base import Engine, EngineOutput, RunContext
from engines.forecast import accuracy
from engines.forecast.calendar_features import SAUDI_PAYDAY_COUNTRIES

ENABLED = os.environ.get("BE_FORECAST_SCREEN", "1").strip() != "0"
MIN_SCORED_DAYS = 28  # live branch-days needed before the error card shows a number
COMPARE_DAYS = 7
PEAK_PCT = 10.0  # a day this far above / below the scope's horizon average is tagged peak / quiet
TREND_PCT = 5.0  # next 7 vs last 7 beyond this: a week_up / week_down note


def _pct(now: float | None, before: float | None) -> float | None:
    return None if now is None or not before else round((now - before) / before * 100, 1)


def accuracy_card(summary: pd.DataFrame | None, branch: str, as_of: date) -> ForecastAccuracyCard:
    """The scope's row of the live accuracy summary (horizon 1-7, every segment); `branch` "all" for the network."""
    if summary is None:
        return ForecastAccuracyCard(status="off", message_key="forecast.accuracy.off")
    if summary.empty or "branch_id" not in summary:  # live accuracy ran but scored nothing yet
        summary = pd.DataFrame(columns=["branch_id", "horizon_bucket", "segment", "n", "wape"])
    rows = summary[(summary["branch_id"] == branch) & (summary["horizon_bucket"] == "1-7")]
    rows = rows[rows["segment"] == "all"]
    n = int(rows["n"].iloc[0]) if len(rows) else 0
    wape = float(rows["wape"].iloc[0]) if len(rows) else float("nan")
    ready = n >= MIN_SCORED_DAYS and pd.notna(wape)
    status = "available" if ready else "collecting"
    return ForecastAccuracyCard(
        status=status,
        value=round(wape, 1) if ready else None,
        scored_days=n,
        min_scored_days=MIN_SCORED_DAYS,
        read_days=accuracy.READ_DAYS,
        as_of=as_of,
        message_key=f"forecast.accuracy.{status}",
    )


class ForecastScreenEngine(Engine):
    name = "forecast_screen"
    version = "0.1.0"
    depends_on = ("forecast",)
    requires = ("sales",)
    result_kind = "forecast-screen"

    def run(self, ctx: RunContext) -> EngineOutput:
        if not ENABLED:
            return EngineOutput(status="skipped", warnings=["forecast_screen: off (BE_FORECAST_SCREEN=0)"])
        fc, snap = ctx.upstream("forecast"), ctx.snapshot
        if fc is None or fc.result is None or fc.data.get("daily") is None or fc.data["daily"].empty:
            return EngineOutput(status="skipped", warnings=["forecast_screen: no forecast this run"])
        points = fc.data["daily"].assign(
            date=lambda d: pd.to_datetime(d["date"]), branch_id=lambda d: d["branch_id"].astype(str)
        )
        orders = self._orders(fc)
        summary = fc.data.get("accuracy")
        excluded = sorted(str(b["branch_id"]) for b in fc.result["branches"] if b["status"] == "excluded")
        cutoffs = {str(b["branch_id"]): b["training_cutoff"] for b in fc.result["branches"]}
        branches = sorted(points["branch_id"].unique())
        actual = self._actuals(ctx)
        warnings: list[str] = []
        tags = self._calendar_tags(ctx, points, branches, warnings)
        as_of = snap.window[1]
        ccy = money_currency(snap.capabilities)
        info = {str(b["branch_id"]): b for b in fc.result["branches"]}
        scopes = [
            self._scope(ctx, b, [b], points, orders, actual, tags, summary, cutoffs, as_of, ccy, excluded=[])
            for b in branches
        ]
        for scope in scopes:  # a new branch (short history) says so
            row = info.get(str(scope.branch_id), {})
            if row.get("status") == "short_history":
                scope.status, scope.status_reasons = "short_history", [str(r) for r in row.get("reasons", [])]
        known = (
            {str(b) for b in ctx.snapshot.tables["branches"]["branch_id"]}
            if "branches" in ctx.snapshot.tables
            else set()
        )
        for b in sorted((set(info) | known) - set(branches)):  # C-056: no branch disappears from the screen
            scopes.append(self._unserved(b, info.get(b), summary, as_of))
        scopes.sort(key=lambda sc: str(sc.branch_id))
        scopes.append(self._scope(ctx, None, branches, points, orders, actual, tags, summary, cutoffs, as_of, ccy,
                                  sorted(set(excluded) | {str(sc.branch_id) for sc in scopes if sc.status in (
                                      "excluded", "not_forecast")})))  # fmt: skip
        result = ForecastScreenResult(
            run=EngineRun(
                run_id=ctx.run_id,
                tenant_id=snap.tenant_id,
                engine_name=self.name,
                engine_version=self.version,
                input_snapshot_id=snap.snapshot_id,
                period=Period(start=snap.window[0], end=snap.window[1]),
                warnings=warnings,
            ),
            forecast_run_id=fc.result["run"]["run_id"],
            currency=ccy,
            as_of=as_of,
            horizon_days=int(fc.result["horizon_days"]),
            orders_status="available" if orders is not None else "hidden",
            scopes=scopes,
            data_origin=fc.result.get("data_origin", "unknown"),
            validation_label=fc.result.get("validation_label"),
        )
        return EngineOutput(result=result.model_dump(mode="json"), warnings=warnings)

    @staticmethod
    def _unserved(
        branch: str, row: dict[str, Any] | None, summary: pd.DataFrame | None, as_of: date
    ) -> ForecastScreenScope:
        """A branch the forecast did not serve (excluded, or no result at all): a row with its status and why, never
        a silent absence (C-056). No day, no number."""
        status = "excluded" if row is not None else "not_forecast"
        reasons = [str(r) for r in (row or {}).get("reasons", [])] or (["no_forecast_result"] if row is None else [])
        cut = (row or {}).get("training_cutoff")
        return ForecastScreenScope(
            scope="branch", branch_id=branch, status=status, status_reasons=reasons, branches_included=[],
            branches_missing=[branch], data_until=cut, accuracy=accuracy_card(summary, branch, as_of),
        )  # fmt: skip

    # ------------------------------------------------------------ inputs
    @staticmethod
    def _orders(fc: EngineOutput) -> pd.DataFrame | None:
        """The orders forecast points, when the forecast published the orders target (C-002)."""
        for kind, payload in fc.extra_results:
            if kind == "forecasts" and payload.get("target") == "orders" and payload.get("points"):
                frame = pd.DataFrame(payload["points"])
                return frame.assign(date=pd.to_datetime(frame["date"]), branch_id=frame["branch_id"].astype(str))
        return None

    @staticmethod
    def _actuals(ctx: RunContext) -> pd.DataFrame:
        """Final actual net sales per branch-day (missing days and days after the source's final day left out)."""
        d = ctx.marts.branch_daily
        keep = ~d["is_missing_day"].astype(bool) & d["is_final"].astype(bool)
        return d.loc[keep, ["branch_id", "business_date", "net_sales"]].assign(
            branch_id=lambda x: x["branch_id"].astype(str)
        )

    @staticmethod
    def _calendar_tags(
        ctx: RunContext, points: pd.DataFrame, branches: list[str], warnings: list[str]
    ) -> dict[str, dict[pd.Timestamp, list[str]]]:
        """Per branch, the weekend and payday tags of each forecast day (once per country and payday rule)."""
        start, end = points["date"].min().date(), points["date"].max().date()
        built: dict[tuple[str | None, int | None], dict[pd.Timestamp, list[str]]] = {}
        out: dict[str, dict[pd.Timestamp, list[str]]] = {}
        for b in branches:
            country = ctx.marts.branch_countries.get(b)  # the payday rule as branch_meta sets it: SA's 27th, else none
            key = (country, cal.DEFAULT_PAYDAY if country in SAUDI_PAYDAY_COUNTRIES else None)
            if key not in built:
                try:
                    c = occ.occasion_frame(start, end, key[0], ctx.snapshot.window[1], key[1])
                    marks = (*occ.FLAGS, *occ.OCCASIONS, "confirmed")  # "confirmed": the day follows an announced start
                    built[key] = {
                        day: [m for m in marks if bool(row[m])]
                        for day, row in zip(c.index, c.to_dict("records"), strict=True)
                    }
                except Exception as exc:  # noqa: BLE001 (no tags is better than no screen)
                    warnings.append(f"forecast_screen: no calendar tags ({type(exc).__name__})")
                    built[key] = {}
            out[b] = built[key]
        return out

    # ------------------------------------------------------------ one scope
    def _scope(self, ctx: RunContext, branch: str | None, members: list[str], points: pd.DataFrame,
               orders: pd.DataFrame | None, actual: pd.DataFrame, tags: dict[str, dict[pd.Timestamp, list[str]]],
               summary: pd.DataFrame | None, cutoffs: dict[str, Any], as_of: date, currency: str,
               excluded: list[str]) -> ForecastScreenScope:  # fmt: skip
        p = points[points["branch_id"].isin(members)]
        sales = self._complete_sum(p, "point", members)
        one = p.set_index("date").sort_index() if branch is not None else None  # a branch: interval and day status
        ords = (
            None if orders is None else self._complete_sum(orders[orders["branch_id"].isin(members)], "point", members)
        )
        open_days = [d for d in sales.index if self._at(one, "day_status", d) != "declared_closed"]
        average = float(sales[open_days].mean()) if open_days else None
        days: list[ForecastScreenDay] = []
        for day, value in sales.items():
            status = self._at(one, "day_status", day)
            day_tags = [t for t in (*occ.FLAGS, *occ.OCCASIONS) if all(t in tags[m].get(day, ()) for m in members)]
            seen = any(t in occ.OCCASIONS for t in day_tags)
            confirmed = seen and all("confirmed" in tags[m].get(day, ()) for m in members)
            if average and status != "declared_closed":
                pct = (value - average) / average * 100
                day_tags += ["peak"] if pct >= PEAK_PCT else ["quiet"] if pct <= -PEAK_PCT else []
            if status in ("declared_closed", "suspected_closure"):
                day_tags.append(status)
            days.append(ForecastScreenDay(
                date=day.date(), net_sales=round(float(value), 2), lower=self._at(one, "lower", day),
                upper=self._at(one, "upper", day), interval_level=self._at(one, "interval_level", day),
                orders=None if ords is None or day not in ords.index else round(float(ords[day]), 1),
                day_status=status, tags=day_tags,
                occasion_status=("confirmed" if confirmed else "expected") if seen else None,
            ))  # fmt: skip
        act = self._complete_sum(actual[actual["branch_id"].isin(members)], "net_sales", members, "business_date")
        last7 = act[act.index <= pd.Timestamp(as_of)].tail(COMPARE_DAYS)
        last7_avg = float(last7.mean()) if len(last7) == COMPARE_DAYS else None  # the last 7 trading days
        first = days[0] if days else None
        next7 = round(sum(d.net_sales for d in days[:COMPARE_DAYS]), 2) if len(days) >= COMPARE_DAYS else None
        # like with like: the next 7 days that are trading days (not declared or suspected closed for any member)
        shut = (
            set(p.loc[p["day_status"].isin(["declared_closed", "suspected_closure"]), "date"])
            if "day_status" in p
            else set()
        )
        trading = (
            [d.net_sales for d in days[:COMPARE_DAYS] if pd.Timestamp(d.date) not in shut] if next7 is not None else []
        )
        next7_avg = sum(trading) / len(trading) if trading else None
        trend = _pct(next7_avg, last7_avg)
        known = [pd.Timestamp(cutoffs[m]).date() for m in members if cutoffs.get(m)]
        return ForecastScreenScope(
            scope="branch" if branch is not None else "network",
            branch_id=branch,
            status="available",  # a served forecast says so (the contract default is not_forecast)
            branches_included=members,
            branches_missing=excluded,
            data_until=max(known) if known else None,
            first_day=first.date if first else None,
            first_day_net_sales=first.net_sales if first else None,
            first_day_orders=first.orders if first else None,
            vs_last_7_day_avg_pct=_pct(first.net_sales if first else None, last7_avg),  # fmt: skip
            next_7_net_sales=next7,
            vs_prior_7_pct=trend,
            accuracy=accuracy_card(summary, branch or "all", as_of),
            days=days,
            notes=self._notes(days, average, next7_avg, last7_avg, trend, currency),
        )

    @staticmethod
    def _notes(days: list[ForecastScreenDay], average: float | None, next7: float | None, last7: float | None,
               trend: float | None, currency: str) -> list[PlanningNote]:  # fmt: skip
        """Planning Notes, in the screen's order: the week, the busiest and quietest days, closures, payday."""
        notes: list[PlanningNote] = []

        def note(kind: str, dates: list[date], text: str | None = None, **params: Any) -> None:
            notes.append(PlanningNote(kind=kind, title_key=f"forecast.note.title.{kind}",
                                      text_key=f"forecast.note.{text or kind}", params=params, dates=dates))  # fmt: skip

        if trend is not None and next7 is not None and last7 is not None and abs(trend) >= TREND_PCT:
            note("week_up" if trend > 0 else "week_down", [], pct=abs(trend), next_avg=round(next7, 2),
                 last_avg=round(last7, 2), currency=currency)  # fmt: skip
        tagged = {t: [d for d in days if t in d.tags] for t in ("peak", "quiet", "declared_closed",
                                                                "suspected_closure", "payday")}  # fmt: skip
        if average:
            for kind, tag, pick in (("peak_day", "peak", max), ("quiet_day", "quiet", min)):
                found = tagged[tag]
                if found:
                    d = pick(found, key=lambda x: x.net_sales)
                    note(kind, [d.date], date=d.date.isoformat(), net_sales=d.net_sales, currency=currency,
                         pct=round(abs(d.net_sales - average) / average * 100, 1))  # fmt: skip
        for key in occ.OCCASIONS:  # an occasion in the window: one note per run of consecutive days
            run: list[ForecastScreenDay] = []
            hits: list[ForecastScreenDay | None] = [x for x in days if key in x.tags]
            for item in [*hits, None]:
                if item is not None and (not run or (item.date - run[-1].date).days == 1):
                    run.append(item)
                    continue
                if run:
                    inside = {x.date for x in run}
                    others = [x.net_sales for x in days if x.date not in inside and x.day_status != "declared_closed"]
                    total = sum(x.net_sales for x in run)
                    vs = _pct(total / len(run), sum(others) / len(others)) if others else None
                    status = "confirmed" if all(x.occasion_status == "confirmed" for x in run) else "expected"
                    extra = {} if vs is None else {"pct": abs(vs), "direction": "above" if vs >= 0 else "below"}
                    note("occasion", [x.date for x in run], None if extra else "occasion_alone", occasion=key,
                         occasion_status=status, start=run[0].date.isoformat(), end=run[-1].date.isoformat(),
                         count=len(run), net_sales=round(total, 2), currency=currency, **extra)  # fmt: skip
                run = [item] if item is not None else []
        for kind, tag in (("declared_closure", "declared_closed"), ("suspected_closure", "suspected_closure"),
                          ("payday", "payday")):  # fmt: skip
            if tagged[tag]:
                dates = [d.date for d in tagged[tag]]
                note(kind, dates, count=len(dates), days=", ".join(x.isoformat() for x in dates))
        return notes

    @staticmethod
    def _complete_sum(frame: pd.DataFrame, col: str, members: list[str], day: str = "date") -> pd.Series:
        """Per day, the sum over `members`, only on days every member has a value (never a partial total)."""
        if frame.empty:
            return pd.Series(dtype=float)
        g = frame.groupby(day)
        sums, counts = g[col].sum(), g["branch_id"].nunique()
        return sums[counts == len(members)].sort_index()

    @staticmethod
    def _at(frame: pd.DataFrame | None, col: str, day: pd.Timestamp) -> Any:
        """A branch's published value on a day (None for the network, a missing column or an empty value)."""
        if frame is None or col not in frame or day not in frame.index or pd.isna(frame.at[day, col]):
            return None
        value = frame.at[day, col]
        return value if isinstance(value, str) else round(float(value), 2) if col != "interval_level" else float(value)
