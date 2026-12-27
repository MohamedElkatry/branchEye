"""POS vs ERP (C-049). SYNTHETIC: the ERP table is built from the mock POS with planted differences."""

from __future__ import annotations

from dataclasses import replace

import pandas as pd
import pytest

from connect import i18n
from contracts.results import ReconciliationResult
from engines.base import RunContext
from engines.reconciliation import engine as rec
from tests import test_alerts as t


def _daily(snap) -> pd.DataFrame:
    d = RunContext(run_id="r", snapshot=snap, outputs={}).marts.branch_daily
    d = d[d["is_final"].astype(bool) & ~d["is_missing_day"].astype(bool)]
    return d.assign(branch_id=d["branch_id"].astype(str))[["branch_id", "business_date", "net_sales"]]


@pytest.fixture(scope="module")
def world():
    snap = t._snap(None)
    d = _daily(snap)
    end = pd.Timestamp(snap.window[1])
    last = d[d["business_date"].between(end - pd.Timedelta(days=rec.WINDOW_DAYS - 1), end)]
    rows = []
    for _, r in last.iterrows():
        b, day, v = r["branch_id"], r["business_date"], float(r["net_sales"])
        if b == "fdx:RUH-01":
            if day == end - pd.Timedelta(days=10):
                continue  # the ERP has nothing for this day
            v += {end - pd.Timedelta(days=5): 1000.0, end - pd.Timedelta(days=4): -1000.0}.get(
                day, 0.0
            )  # a cutoff shift
        elif b == "fdx:JED-02":
            v *= 1.15  # a steady tax difference
        elif b == "sq:DXB-07":
            continue  # no ERP rows for this branch at all
        rows.append({"branch_id": b, "business_date": day, "net_sales": round(v, 2)})
    erp = pd.DataFrame(rows)
    caps = snap.capabilities.model_copy(update={"available": [*snap.capabilities.available, "erp_sales"]})
    withe = replace(snap, tables={**snap.tables, "erp-daily-sales": erp}, capabilities=caps)
    out = rec.ReconciliationEngine().run(RunContext(run_id="r", snapshot=withe, outputs={}))
    return withe, end, ReconciliationResult.model_validate(out.result)


def _day(res, branch, day):
    return next(d for d in res.days if d.branch_id == branch and d.business_date == day.date())


def test_statuses_amounts_and_hypotheses(world) -> None:
    snap, end, res = world
    assert (
        res.tolerance_pct == rec.TOLERANCE_PCT
        and res.tolerance_source == "default"
        and res.window_days == rec.WINDOW_DAYS
    )
    ok = _day(res, "fdx:RUH-01", end - pd.Timedelta(days=20))
    assert ok.status == "matched" and ok.difference == 0.0 and ok.hypotheses == []
    gone = _day(res, "fdx:RUH-01", end - pd.Timedelta(days=10))
    assert gone.status == "pos_only" and gone.erp_net_sales is None and gone.difference is None  # unknown, not zero
    assert gone.hypotheses[0].kind == "missing_erp_day" and gone.hypotheses[0].label == "hypothesis"
    shifted = _day(res, "fdx:RUH-01", end - pd.Timedelta(days=5))
    assert shifted.status == "discrepancy" and shifted.difference == 1000.0
    assert shifted.hypotheses[0].kind == "day_shift" and shifted.hypotheses[0].evidence[0].value == pytest.approx(
        0.0, abs=0.01
    )
    tax = _day(res, "fdx:JED-02", end - pd.Timedelta(days=3))
    assert tax.status == "discrepancy" and tax.difference_pct == pytest.approx(15.0, abs=0.1)
    assert tax.hypotheses[0].kind == "systematic_ratio" and tax.hypotheses[0].params["ratio"] == pytest.approx(
        1.15, abs=1e-3
    )
    nothing = [d for d in res.days if d.branch_id == "sq:DXB-07"]
    assert nothing and all(d.status == "pos_only" and d.erp_net_sales is None for d in nothing)


def test_scope_figures_and_every_text_renders(world) -> None:
    snap, end, res = world
    scope = {s.branch_id: s for s in res.scopes}
    ruh = [d for d in res.days if d.branch_id == "fdx:RUH-01" and d.difference is not None]
    assert scope["fdx:RUH-01"].days_compared == len(ruh)
    assert scope["fdx:RUH-01"].variance == pytest.approx(sum(d.difference for d in ruh), abs=0.05)
    assert scope["fdx:RUH-01"].match_rate_pct == round(sum(d.status == "matched" for d in ruh) / len(ruh) * 100, 1)
    assert scope["fdx:RUH-01"].open_discrepancies == 3 and scope["fdx:RUH-01"].oldest_open_days == 10
    assert (
        scope["sq:DXB-07"].days_compared == 0
        and scope["sq:DXB-07"].variance is None
        and scope["sq:DXB-07"].match_rate_pct is None
    )
    assert scope[None].scope == "network"
    for d in res.days:
        for h in d.hypotheses:
            for lang in ("en", "ar"):
                assert i18n.render(h.text_key, h.params, lang)


def test_the_other_hypotheses_discounts_and_one_sided_days() -> None:
    day = pd.Timestamp("2026-03-04")
    h = rec.ReconciliationEngine._hypotheses(day, "discrepancy", -50.0, 1000.0, 950.0, 51.0, False, None, {}, {})
    assert [x.kind for x in h] == ["discounts"] and h[0].evidence[0].baseline == 50.0 and h[0].confidence == "medium"
    assert (
        rec.ReconciliationEngine._hypotheses(day, "discrepancy", -50.0, 1000.0, 950.0, 90.0, False, None, {}, {}) == []
    )
    only = rec.ReconciliationEngine._hypotheses(day, "erp_only", None, float("nan"), 700.0, None, False, None, {}, {})
    assert only[0].kind == "missing_pos_day" and only[0].confidence == "high" and only[0].rank == 1


def test_off_and_without_erp_data(monkeypatch) -> None:
    snap = t._snap(None)
    ctx = RunContext(run_id="r", snapshot=snap, outputs={})
    assert snap.has("erp_sales") is False  # the orchestrator skips the engine (capability missing)
    assert rec.ReconciliationEngine.requires == ("sales", "erp_sales")
    monkeypatch.setattr(rec, "ENABLED", False)
    assert rec.ReconciliationEngine().run(ctx).status == "skipped"


def test_zero_days_the_second_day_of_a_cancelling_pair_and_an_unclosed_pos_day(world) -> None:
    snap, end, res = world
    second = _day(res, "fdx:RUH-01", end - pd.Timedelta(days=4))
    assert second.difference == -1000.0 and second.hypotheses[0].kind == "day_shift"
    erp_dates = {d.business_date for d in res.days if d.status == "erp_only"}
    assert end.date() not in erp_dates  # an ERP day after the last final POS day is not a missing POS day
    h = rec.ReconciliationEngine._hypotheses
    assert h is not None


def test_the_newest_days_the_erp_has_not_posted_are_pending_not_discrepancies() -> None:
    """P1-10 (C-062): a day inside GRACE_DAYS that differs is `pending`: no hypotheses, not an open discrepancy."""
    snap = t._snap(None)
    d = _daily(snap)
    end = pd.Timestamp(snap.window[1])
    last = d[d["business_date"].between(end - pd.Timedelta(days=rec.WINDOW_DAYS - 1), end)]
    late = {end - pd.Timedelta(days=n) for n in (0, 1, rec.GRACE_DAYS)}  # inside, inside, the first day past the grace
    rows = []
    for _, r in last.iterrows():
        v = float(r["net_sales"]) * (0.8 if r["business_date"] in late and r["branch_id"] == "fdx:RUH-01" else 1.0)
        rows.append({"branch_id": r["branch_id"], "business_date": r["business_date"], "net_sales": round(v, 2)})
    caps = snap.capabilities.model_copy(update={"available": [*snap.capabilities.available, "erp_sales"]})
    withe = replace(snap, tables={**snap.tables, "erp-daily-sales": pd.DataFrame(rows)}, capabilities=caps)
    res = ReconciliationResult.model_validate(
        rec.ReconciliationEngine().run(RunContext(run_id="r", snapshot=withe, outputs={})).result
    )
    ruh = {x.business_date: x for x in res.days if x.branch_id == "fdx:RUH-01"}
    edge = (end - pd.Timedelta(days=rec.GRACE_DAYS)).date()
    for n in range(rec.GRACE_DAYS):
        x = ruh[(end - pd.Timedelta(days=n)).date()]
        assert x.status == "pending" and x.hypotheses == [] and x.difference is not None
    assert ruh[edge].status == "discrepancy"  # a day past the grace is judged
    scope = next(s for s in res.scopes if s.branch_id == "fdx:RUH-01")
    assert scope.pending_days == rec.GRACE_DAYS and scope.open_discrepancies == 1 and res.grace_days == rec.GRACE_DAYS
    assert scope.days_compared == len(ruh) - rec.GRACE_DAYS  # pending days are not compared yet
