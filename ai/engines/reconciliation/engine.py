"""POS vs ERP daily differences (C-049): per branch and day the POS's net sales against the ERP's, the gap, and probable
causes as hypotheses with evidence. Published to POST /ai/results/reconciliation. Feeds the Reconciliation screen.

    BE_RECONCILIATION   "1" (default): on. "0": skipped.

Needs the ERP daily sales dataset (`erp-daily-sales`, capability `erp_sales`; a proposed .NET contract). Over the last
WINDOW_DAYS days up to the snapshot's last day (final POS days only):
  status       matched (the gap is within TOLERANCE_PCT of the POS figure), discrepancy, pos_only / erp_only (the other side
               has nothing for that day: unknown is never zero)
  hypotheses   deterministic checks, each with its numbers; ranked by confidence
               missing_pos_day / missing_erp_day  one side has no row that day
               discounts          the gap is within DISCOUNT_MATCH_PCT of the POS discounts that day
               systematic_ratio   the ERP/POS ratio of the branch's days is stable (a tax or rounding rule), and this day
                                  follows it
               day_shift          the gap cancels with the next day's (a business-day cutoff), so the pair matches
Nothing is resolved by the AI; a person closes a discrepancy in .NET.
"""

from __future__ import annotations

import os
from datetime import timedelta

import pandas as pd

from contracts.common import Period
from contracts.data import money_currency
from contracts.results import (
    EngineRun,
    Evidence,
    ReconciliationResult,
    ReconDay,
    ReconHypothesis,
    ReconScope,
)
from engines.base import Engine, EngineOutput, RunContext

ENABLED = os.environ.get("BE_RECONCILIATION", "1").strip() != "0"
WINDOW_DAYS = 31
TOLERANCE_PCT = 0.5  # default: a gap this small (% of the POS figure) is a match
DISCOUNT_MATCH_PCT = 5.0  # the gap equals the day's discounts within this share of them
RATIO_SPREAD_PCT = 0.5  # the ERP/POS ratio is "stable" when its spread across days stays within this
MIN_RATIO_DAYS = 7
GRACE_DAYS = int(os.environ.get("BE_RECON_GRACE_DAYS", "2"))  # the newest days an ERP may not have posted yet (C-062)
MAX_HYPOTHESES = 3


def _r(v: float | None, n: int = 2) -> float | None:
    return None if v is None or pd.isna(v) else round(float(v), n)


class ReconciliationEngine(Engine):
    name = "reconciliation"
    version = "0.1.0"
    depends_on = ()  # C-055: no engine reads the metrics output (every engine reads the shared marts), so a failed
    # metrics run must not skip it; `metrics` stays an ordering dependency
    optional_deps = ("metrics",)
    requires = ("sales", "erp_sales")
    result_kind = "reconciliation"

    def run(self, ctx: RunContext) -> EngineOutput:
        if not ENABLED:
            return EngineOutput(status="skipped", warnings=["reconciliation: off (BE_RECONCILIATION=0)"])
        snap, m = ctx.snapshot, ctx.marts
        erp = snap.tables.get("erp-daily-sales")
        if erp is None:
            return EngineOutput(status="skipped", warnings=["reconciliation: erp-daily-sales not served"])
        end = pd.Timestamp(snap.window[1])
        start = end - pd.Timedelta(days=WINDOW_DAYS - 1)
        e = erp.assign(branch_id=erp["branch_id"].astype(str), business_date=pd.to_datetime(erp["business_date"]))
        e = (
            e[e["business_date"].between(start, end)]
            .groupby(["branch_id", "business_date"], as_index=False)["net_sales"]
            .sum()
        )
        d = m.branch_daily.assign(branch_id=lambda x: x["branch_id"].astype(str))
        pos = d[d["is_final"].astype(bool) & ~d["is_missing_day"].astype(bool) & d["business_date"].between(start, end)]
        pos = pos[["branch_id", "business_date", "net_sales"]]
        # an ERP day after the branch's last final POS day is not "missing in the POS": the POS day is not closed yet
        last_final = pos.groupby("branch_id")["business_date"].max()
        e = e[e["business_date"] <= e["branch_id"].map(last_final).fillna(pd.Timestamp.max)]
        both = pos.merge(e, on=["branch_id", "business_date"], how="outer", suffixes=("_pos", "_erp"))
        branches = sorted(both["branch_id"].unique())
        discounts = self._discounts(m.sales, start, end)
        days: list[ReconDay] = []
        for b in branches:
            days += self._branch(
                b, both[both["branch_id"] == b].sort_values("business_date"), discounts.get(b, {}), snap.window[1]
            )
        scopes = [self._scope(b, [x for x in days if x.branch_id == b], snap.window[1]) for b in branches]
        scopes.append(self._scope(None, days, snap.window[1]))
        result = ReconciliationResult(
            run=EngineRun(run_id=ctx.run_id, tenant_id=snap.tenant_id, engine_name=self.name,
                          engine_version=self.version, input_snapshot_id=snap.snapshot_id,
                          period=Period(start=snap.window[0], end=snap.window[1])),
            currency=money_currency(snap.capabilities), window_days=WINDOW_DAYS, grace_days=GRACE_DAYS, tolerance_pct=TOLERANCE_PCT,
            scopes=scopes, days=days, data_origin=snap.capabilities.data_origin or "unknown",
        )  # fmt: skip
        return EngineOutput(data={"reconciliation": days}, result=result.model_dump(mode="json"))

    @staticmethod
    def _discounts(sales: pd.DataFrame, start: pd.Timestamp, end: pd.Timestamp) -> dict[str, dict[pd.Timestamp, float]]:
        if "discount" not in sales:
            return {}
        s = sales[sales["business_date"].between(start, end)]
        g = s.groupby([s["branch_id"].astype(str), "business_date"])["discount"].sum()
        out: dict[str, dict[pd.Timestamp, float]] = {}
        for (b, day), v in g.items():
            out.setdefault(str(b), {})[day] = float(v)
        return out

    def _branch(self, branch: str, g: pd.DataFrame, disc: dict[pd.Timestamp, float], last: object) -> list[ReconDay]:
        ratios = (g["net_sales_erp"] / g["net_sales_pos"]).replace([float("inf")], float("nan")).dropna()
        stable = (
            len(ratios) >= MIN_RATIO_DAYS
            and (ratios.max() - ratios.min()) / abs(ratios.median()) * 100 <= RATIO_SPREAD_PCT
        )
        med = float(ratios.median()) if len(ratios) else None
        gap = (g["net_sales_erp"] - g["net_sales_pos"]).where(g["net_sales_pos"].notna() & g["net_sales_erp"].notna())
        gaps = dict(zip(g["business_date"], gap, strict=True))
        pos_by = dict(zip(g["business_date"], g["net_sales_pos"], strict=True))
        out = []
        for _, r in g.iterrows():
            day = r["business_date"]
            p, q = r["net_sales_pos"], r["net_sales_erp"]
            if pd.isna(p) or pd.isna(q):
                status = "erp_only" if pd.isna(p) else "pos_only"
                diff = pct = None
            else:
                diff = float(q - p)
                pct = diff / float(p) * 100 if p else None
                status = "matched" if diff == 0 or (pct is not None and abs(pct) <= TOLERANCE_PCT) else "discrepancy"
            if status in ("discrepancy", "pos_only") and (last - day.date()).days < GRACE_DAYS:  # type: ignore[operator]
                status = "pending"  # the ERP may simply not have posted it yet: not judged, no hypotheses (C-062)
            hyps: list[ReconHypothesis] = []
            if status not in ("matched", "pending"):
                hyps = self._hypotheses(day, status, diff, p, q, disc.get(day), stable, med, gaps, pos_by)
            out.append(ReconDay(
                branch_id=branch, business_date=day.date(), status=status, pos_net_sales=_r(p), erp_net_sales=_r(q),
                difference=_r(diff), difference_pct=_r(pct), hypotheses=hyps[:MAX_HYPOTHESES]))  # fmt: skip
        return out

    @staticmethod
    def _hypotheses(day: pd.Timestamp, status: str, diff: float | None, p: float, q: float, disc: float | None,
                    stable: bool, med: float | None, gaps: dict, pos_by: dict) -> list[ReconHypothesis]:  # fmt: skip
        period = Period(start=day.date(), end=day.date())
        found: list[tuple[int, ReconHypothesis]] = []

        def add(kind: str, score: int, conf: str, params: dict, ev: list[Evidence]) -> None:
            found.append((score, ReconHypothesis(kind=kind, rank=1, text_key=f"reconciliation.hypothesis.{kind}", params=params,
                                                 confidence=conf, evidence=ev)))  # fmt: skip

        if status == "erp_only":
            add(
                "missing_pos_day",
                3,
                "high",
                {"erp": _r(q)},
                [Evidence(metric="erp_net_sales", unit="money", value=_r(q), period=period, source="erp-daily-sales")],
            )
        if status == "pos_only":
            add(
                "missing_erp_day",
                3,
                "high",
                {"pos": _r(p)},
                [Evidence(metric="pos_net_sales", unit="money", value=_r(p), period=period, source="sales-lines")],
            )
        if diff is not None and p:
            if disc and abs(abs(diff) - disc) / disc * 100 <= DISCOUNT_MATCH_PCT and diff < 0:
                add(
                    "discounts",
                    2,
                    "medium",
                    {"discounts": _r(disc), "difference": _r(diff)},
                    [
                        Evidence(
                            metric="discounts",
                            unit="money",
                            value=_r(disc),
                            baseline=_r(abs(diff)),
                            period=period,
                            source="sales-lines",
                        )
                    ],
                )
            if stable and med and abs(q / p / med - 1) * 100 <= RATIO_SPREAD_PCT and abs(med - 1) * 100 > TOLERANCE_PCT:
                add(
                    "systematic_ratio",
                    3,
                    "high",
                    {"ratio": _r(med, 4)},
                    [
                        Evidence(
                            metric="erp_to_pos_ratio",
                            unit="ratio",
                            value=_r(q / p, 4),
                            baseline=_r(med, 4),
                            period=period,
                            source="erp-daily-sales",
                        )
                    ],
                )
            # the cutoff may have moved this day's sales to the next day or the next day's to this one: either side
            # of a cancelling pair gets the hypothesis
            pair = next(
                (
                    (o, gaps[o])
                    for o in (day + timedelta(days=1), day - timedelta(days=1))
                    if gaps.get(o) is not None
                    and not pd.isna(gaps[o])
                    and abs(diff + gaps[o]) / p * 100 <= TOLERANCE_PCT
                ),
                None,
            )
            if pair is not None and abs(diff) / p * 100 > TOLERANCE_PCT:
                nxt, g2 = pair
                add(
                    "day_shift",
                    2,
                    "medium",
                    {"next_day": nxt.date().isoformat(), "difference": _r(diff), "next_difference": _r(g2)},
                    [
                        Evidence(
                            metric="difference_sum_with_next_day",
                            unit="money",
                            value=_r(diff + g2),
                            baseline=_r(diff),
                            period=Period(start=min(day, nxt).date(), end=max(day, nxt).date()),
                            source="erp-daily-sales",
                        )
                    ],
                )
        found.sort(key=lambda t: -t[0])
        return [h.model_copy(update={"rank": i}) for i, (_, h) in enumerate(found, 1)]

    @staticmethod
    def _scope(branch: str | None, days: list[ReconDay], last: object) -> ReconScope:
        both = [d for d in days if d.difference is not None and d.status != "pending"]
        pos = sum(d.pos_net_sales or 0.0 for d in both)
        erp = sum(d.erp_net_sales or 0.0 for d in both)
        openers = [d for d in days if d.status not in ("matched", "pending")]
        oldest = min((d.business_date for d in openers), default=None)
        return ReconScope(
            scope="branch" if branch else "network", branch_id=branch, days_compared=len(both),
            pos_net_sales=_r(pos) if both else None, erp_net_sales=_r(erp) if both else None,
            variance=_r(erp - pos) if both else None, variance_pct=_r((erp - pos) / pos * 100) if both and pos else None,
            match_rate_pct=_r(sum(d.status == "matched" for d in both) / len(both) * 100, 1) if both else None,
            pending_days=sum(d.status == "pending" for d in days), open_discrepancies=len(openers), oldest_open_days=None if oldest is None else (last - oldest).days,  # type: ignore[operator]
        )  # fmt: skip
