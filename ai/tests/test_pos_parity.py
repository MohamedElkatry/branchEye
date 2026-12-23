"""Task 3 (pre-launch hardening): the source format alone never changes the AI's answer.

The same business events delivered as a Foodics-like, a Square-like and a CSV-import source
(tests/pos_parity_fixtures.py, `pos_parity_fixture.v1`) give the same canonical facts, the same quality-gate result,
the same forecast-ready daily series and the same forecasts, before and after late transactions arrive. Two
non-compliant renderings pin what the contract must forbid. CONTRACT FIXTURES, SYNTHETIC: the provider normalisers are
.NET's and are NOT end-to-end verified here (docs/handoff/POS_READINESS_L1_L8.md, level L7)."""

from __future__ import annotations

from datetime import timedelta

import pandas as pd
import pytest

from contracts.data import SalesLine
from engines.forecast.closures import branch_meta
from engines.forecast.data_checks import branch_frame
from tests import pos_parity_fixtures as fx

pytest.importorskip("statsmodels")
pytestmark = pytest.mark.timeout(900)
SOURCES = tuple(fx.SOURCES)


def _key(branch_id: str) -> str:
    return branch_id.split(":", 1)[1]


@pytest.fixture(scope="module")
def lines():
    return fx.events()


@pytest.fixture(scope="module")
def snaps(lines):
    return {(s, d): fx.snapshot(s, d, lines) for s in SOURCES for d in ("first", "all")}


@pytest.fixture(scope="module")
def runs(snaps):
    from engines.base import RunContext
    from engines.forecast.engine import ForecastEngine

    return {k: ForecastEngine().run(RunContext(run_id="parity", snapshot=s, outputs={})) for k, s in snaps.items()}


def _daily_facts(sales: pd.DataFrame) -> pd.DataFrame:
    s = sales.assign(branch=sales["branch_id"].map(_key), negative=sales["net_amount"].clip(upper=0))
    g = s.groupby(["branch", "business_date"])
    return pd.DataFrame(
        {
            "net_amount": g["net_amount"].sum(),
            "discount": g["discount"].sum(),
            "qty": g["qty"].sum(),
            "orders": g["order_id"].nunique(),
            "negative": g["negative"].sum(),
            "first_time": g["time"].min(),
        }
    )


# ---------------------------------------------------------------- canonical records and the quality gate
def test_every_rendering_is_valid_canonical_data_and_passes_the_same_gate(snaps):
    codes = {}
    for (source, delivered), snap in snaps.items():
        sales = snap.tables["sales-lines"]
        for row in sales.head(300).to_dict("records"):
            SalesLine.model_validate(row)
        assert snap.quality.passed, (source, snap.quality.errors)
        codes[(source, delivered)] = sorted(w.split(":")[0] for w in snap.quality.warnings)
    for delivered in ("first", "all"):
        assert len({tuple(codes[(s, delivered)]) for s in SOURCES}) == 1, codes


def test_the_same_events_give_the_same_daily_facts_in_every_source(snaps):
    for delivered in ("first", "all"):
        facts = {s: _daily_facts(snaps[(s, delivered)].tables["sales-lines"]) for s in SOURCES}
        ref = facts["foodics_like"]
        assert len(ref) > 300 and (ref["negative"] < 0).any() and (ref["discount"] > 0).any()
        for s in SOURCES[1:]:
            pd.testing.assert_frame_equal(facts[s], ref, check_exact=True)  # exact: amounts are multiples of 0.25
    lines_per_source = {s: len(snaps[(s, "all")].tables["sales-lines"]) for s in SOURCES}
    assert lines_per_source["square_like"] > lines_per_source["foodics_like"]  # one line per unit: more rows


def test_voids_never_appear_and_refunds_land_on_their_own_business_date(snaps, lines):
    voided = {f"{x.branch}:{x.order}" for x in lines if x.voided}
    refunds = [x for x in lines if x.order.startswith("R-") and not x.late]
    assert voided and refunds
    for source in SOURCES:
        sales = snaps[(source, "all")].tables["sales-lines"]
        orders = set(sales["branch_id"].map(_key) + ":" + sales["order_id"].str.split(":", n=1).str[1])
        assert not voided & orders  # never a sales line, in any source
        for r in refunds[:20]:
            row = sales[sales["order_id"].str.endswith(r.order)]
            assert (row["business_date"] == r.business_date).all() and (row["net_amount"] < 0).all()


def test_after_midnight_sales_belong_to_the_previous_business_date(snaps, lines):
    late_night = [x for x in lines if x.branch == "JED-02" and x.local_time.hour < fx.CUTOFF_HOURS and not x.voided]
    assert late_night  # the fixture has them
    for source in SOURCES:
        snap = snaps[(source, "all")]
        meta = branch_meta(snap)
        jed = next(b for b in meta if b.endswith("JED-02"))
        from data.marts import Marts

        marts = Marts(snap)
        frame = branch_frame(marts.branch_daily, marts.sales, jed, meta=meta[jed])
        day = pd.Timestamp(late_night[0].business_date)
        assert frame.loc[day, "last_hour"] >= 24  # 01:xx counted as 25 on the evening it belongs to


# ---------------------------------------------------------------- forecast-ready series and forecasts
def test_forecast_ready_series_are_identical(snaps):
    from data.marts import Marts

    for delivered in ("first", "all"):
        frames = {}
        for source in SOURCES:
            snap = snaps[(source, delivered)]
            meta, marts = branch_meta(snap), Marts(snap)
            for b in meta:
                f = branch_frame(marts.branch_daily, marts.sales, b, meta=meta[b])
                # the line count differs (one line per unit in square_like); only lines > 0 is used
                frames[(source, _key(b))] = f.assign(lines=f["lines"] > 0)
            assert meta[next(iter(meta))].data_until == (fx.END if delivered == "all" else fx.END - timedelta(days=3))
        for spec in fx.BRANCHES:
            ref = frames[("foodics_like", spec.key)]
            for source in SOURCES[1:]:
                pd.testing.assert_frame_equal(frames[(source, spec.key)], ref, check_exact=True)


def _normalised(result: dict) -> tuple[list, list]:
    branches = [{**b, "branch_id": _key(b["branch_id"]), "source_id": None} for b in result["branches"]]
    points = [{**p, "branch_id": _key(p["branch_id"])} for p in result["points"]]
    return branches, points


def test_forecasts_are_identical_whatever_the_source(runs):
    for delivered in ("first", "all"):
        ref = runs[("foodics_like", delivered)]
        assert ref.result is not None and ref.result["points"]
        served = [b for b in ref.result["branches"] if b["status"] != "excluded"]
        assert len(served) == len(fx.BRANCHES)
        for source in SOURCES[1:]:
            out = runs[(source, delivered)]
            assert _normalised(out.result) == _normalised(ref.result), (source, delivered)
            assert out.result["provenance"]["config_hash"] == ref.result["provenance"]["config_hash"]


def test_late_transactions_change_only_the_days_they_belong_to(runs):
    first, full = runs[("csv_like", "first")], runs[("csv_like", "all")]
    late_window = {str(fx.END - timedelta(days=d)) for d in range(fx.LATE_DAYS)}
    for b_first, b_full in zip(first.result["branches"], full.result["branches"], strict=True):
        assert set(map(str, b_first["checks"]["partial_dates"])) == late_window  # unconfirmed days, not zeros
        assert b_full["checks"]["partial_dates"] == []


# ---------------------------------------------------------------- what the contract must forbid
def test_an_order_discount_sent_as_its_own_negative_line_changes_the_data_checks(lines, runs):
    """Same daily net amount, so the same forecast numbers; but the branch's data checks count negative lines that are
    not refunds. The contract must carry discounts on the item lines (`discount`), never as separate lines."""
    from engines.base import RunContext
    from engines.forecast.engine import ForecastEngine

    snap = fx.snapshot("foodics_like", "all", lines, sales=fx.order_discount_line(lines))
    out = ForecastEngine().run(RunContext(run_id="parity", snapshot=snap, outputs={}))
    ref = runs[("foodics_like", "all")]
    assert [p["point"] for p in out.result["points"]] == [p["point"] for p in ref.result["points"]]
    neg = {b["branch_id"]: b["checks"]["negative_line_days"] for b in out.result["branches"]}
    neg_ref = {b["branch_id"]: b["checks"]["negative_line_days"] for b in ref.result["branches"]}
    assert neg != neg_ref and all(neg[b] >= neg_ref[b] for b in neg)


def test_a_void_sent_as_a_zero_line_turns_a_genuine_zero_into_unusable_activity(lines):
    """A day whose only order was voided: compliant sources send nothing, and with declared hours and a complete source
    that day is a genuine zero (trained on as 0). A zero-amount void line makes it `zero_net_activity` (not used)."""
    from data.marts import Marts
    from engines.forecast.data_checks import classify_days

    day = fx.END - timedelta(days=30)
    clean = [x for x in lines if not (x.branch == "RUH-01" and x.business_date == day)]
    results = {}
    for name, sales in (("compliant", None), ("void_line", fx.void_as_zero_line(lines, "RUH-01", day))):
        snap = fx.snapshot("foodics_like", "all", clean, sales=sales)
        meta, marts = branch_meta(snap), Marts(snap)
        f = branch_frame(marts.branch_daily, marts.sales, "fdx:RUH-01", meta=meta["fdx:RUH-01"])
        results[name] = classify_days(f, fx.END, meta["fdx:RUH-01"])[pd.Timestamp(day)]
    assert results == {"compliant": "zero_sales", "void_line": "zero_net_activity"}
