"""Code review (high) fixes on Phase 1 and the M3 insights, each with a failing test first. Hand-made or demo data."""

from __future__ import annotations

import copy
from datetime import date

import pandas as pd
import pytest

from connect import insight_builder as ib
from contracts.data import DataSource
from data.marts import Marts
from data.quality import run_quality


@pytest.fixture(scope="module")
def snapshot():
    """The in-repo synthetic tenant with all 13 tables (tests/synthetic_tenant.py), so CI runs these tests: the
    coffee_chain demo data is git-ignored."""
    from tests.synthetic_tenant import snapshot as synthetic

    return synthetic()


def _with(snapshot, **tables):
    later = copy.copy(snapshot)
    later.tables = {**snapshot.tables, **tables}
    return later


def test_only_sales_sources_decide_when_the_data_is_complete(snapshot) -> None:
    """An ERP (expenses only) reporting an older data_until must not make recent sales days non-final."""
    branches = [str(b) for b in snapshot.tables["branches"]["branch_id"]]
    later = copy.copy(snapshot)
    later.capabilities = snapshot.capabilities.model_copy(
        update={
            "sources": [
                DataSource(source_id="pos", branch_ids=branches, capabilities=list(snapshot.capabilities.available)),
                DataSource(source_id="erp", kind="erp", branch_ids=branches, capabilities=["expenses"],
                           data_until=date(2024, 2, 10)),
            ]
        }
    )  # fmt: skip
    assert Marts(later).branch_daily["is_final"].all()


def test_a_product_that_stopped_selling_keeps_its_earlier_menu_class() -> None:
    from engines.base import RunContext
    from engines.product_performance import engine as pp
    from tests.test_product_performance import _snapshot

    snap = _snapshot(decline=("fdx:RUH-01", "fdx:P2", 0.0))  # no sales at all in the last 28 days
    out = pp.ProductPerformanceEngine().run(RunContext(run_id="r", snapshot=snap, outputs={}))
    (d,) = [s for s in out.signals if s.type == "product_decline"]
    assert d.observed == 0 and d.details["menu_class"] in ("star", "plowhorse", "puzzle", "dog")
    (ins,) = ib.build_insights([d])
    assert ins.params["recommendation_key"] != "recommendation.product_declining.unknown"


@pytest.mark.parametrize("table", ["purchases", "bom"])
def test_repeated_purchase_or_recipe_lines_warn_and_never_block(snapshot, table) -> None:
    t = {k: v.copy() for k, v in snapshot.tables.items()}
    t[table] = pd.concat([t[table], t[table].iloc[[0]]], ignore_index=True)
    r = run_quality(t)
    assert r.passed and any(table in w and "duplicate keys" in w for w in r.warnings)


def test_an_item_without_price_rows_uses_its_declared_base_cost(snapshot) -> None:
    t = snapshot.tables
    item = t["bom"]["item_id"].value_counts().index[0]
    m = Marts(_with(snapshot, **{"item-prices": t["item-prices"][t["item-prices"]["item_id"] != item]}))
    base = float(t["items"].set_index("item_id").loc[item, "base_unit_cost"])
    assert m.item_price_wide is not None and (m.item_price_wide[item] == base).all()
    assert (m.branch_daily.loc[~m.branch_daily["is_missing_day"], "cost_coverage"] == 1).all()


def _budget(snapshot, monkeypatch, months: pd.DataFrame):
    from engines.base import RunContext

    monkeypatch.setattr(ib, "BUDGET_ENABLED", True)
    return ib.budget_insights(RunContext(run_id="r", snapshot=_with(snapshot, budgets=months), outputs={}))


def test_under_budget_reports_only_the_latest_final_month(snapshot, monkeypatch) -> None:
    month = Marts(snapshot).branch_month
    final = month[month["is_final"]]
    b = str(final["branch_id"].iloc[0])
    rows = final[final["branch_id"].astype(str) == b]
    budgets = pd.DataFrame({"month": rows["month"], "branch_id": b, "net_sales_budget": rows["net_sales"] * 2})
    out = _budget(snapshot, monkeypatch, budgets)
    assert [i.params["month"] for i in out] == [rows["month"].max()]


def test_a_branch_month_that_started_mid_month_is_not_compared_with_a_full_budget(snapshot, monkeypatch) -> None:
    s = snapshot.tables["sales-lines"]
    b = str(s["branch_id"].iloc[0])
    late = s[~((s["branch_id"].astype(str) == b) & (pd.to_datetime(s["business_date"]) < "2024-01-20"))]
    budgets = pd.DataFrame({"month": ["2024-01"], "branch_id": [b], "net_sales_budget": [10**9]})
    snap = _with(snapshot, **{"sales-lines": late, "budgets": budgets})
    monkeypatch.setattr(ib, "BUDGET_ENABLED", True)
    from engines.base import RunContext

    month = Marts(snap).branch_month
    assert not month[(month["branch_id"].astype(str) == b) & (month["month"] == "2024-01")]["is_complete_month"].any()
    assert ib.budget_insights(RunContext(run_id="r", snapshot=snap, outputs={})) == []


def test_the_anomaly_engine_reads_only_recent_published_forecasts() -> None:
    from engines.anomaly import engine as anomaly
    from engines.base import RunContext
    from tests.test_anomaly import _snapshot

    asked: list[dict] = []

    class Reader:
        def published_results(self, kind, **filters):
            asked.append(filters)
            return []

    snap = _snapshot(planted=[])
    anomaly.AnomalyEngine().run(RunContext(run_id="r", snapshot=snap, outputs={}, results_reader=Reader()))
    (f,) = asked
    since = date.fromisoformat(f["issued_from"])
    window_end = snap.window[1]
    assert f["target"] == "net_sales"
    assert (window_end - since).days == anomaly.SCALE_DAYS + anomaly.LOOKBACK_DAYS + anomaly.FORECAST_HORIZON_DAYS


def test_no_unusual_day_without_a_positive_expected_value() -> None:
    from engines.anomaly.engine import events, score_branch

    days = pd.date_range("2026-01-01", periods=120)
    sales = pd.Series(100.0, index=days)
    sales[days.day_of_week == 2] = 0.0  # Wednesdays sell nothing...
    sales.iloc[-2] = 5000.0 if days[-2].day_of_week == 2 else sales.iloc[-2]
    wed = days[days.day_of_week == 2][-1]
    sales[wed] = 900.0  # ...then one does: expected 0, no percentage can be stated
    daily = pd.DataFrame({"business_date": days, "net_sales": sales.to_numpy(), "is_missing_day": False,
                          "is_final": True})  # fmt: skip
    found = events(score_branch(daily, set(), {}), days[0])
    assert not any(e["expected"].sum() <= 0 for e in found)


# ---------------------------------------------------------------- code review (high) of 0e7b6f3..7ac939d
def test_a_product_dominating_its_branch_is_compared_with_the_rest_of_the_branch() -> None:
    from engines.base import RunContext
    from engines.product_performance import engine as pp
    from tests.test_product_performance import DAYS, _run

    from contracts.data import Capabilities
    from data.snapshot import Snapshot
    from mock_dotnet import multi_pos

    tables = {k: (v.copy() if v is not None else v) for k, v in multi_pos.load_tables(DAYS).items()}
    s = tables["sales-lines"]
    import numpy as np

    rng = np.random.default_rng(9)
    ruh = s["branch_id"] == "fdx:RUH-01"
    s = s[~(ruh & s["product_id"].isin(["fdx:P2", "fdx:P3"]) & (rng.random(len(s)) > 0.15))]  # P1 ~ 80% of units
    end = pd.to_datetime(s["business_date"]).max()
    recent = (s["branch_id"] == "fdx:RUH-01") & (s["product_id"] == "fdx:P1")
    recent &= pd.to_datetime(s["business_date"]) > end - pd.Timedelta(days=28)
    s = s[~(recent & (rng.random(len(s)) > 0.6))]  # P1 -40%, the rest of the branch flat
    tables["sales-lines"] = s
    caps = Capabilities(**multi_pos.capabilities(DAYS))
    snap = Snapshot(snapshot_id="t", capabilities=caps, tables=tables, quality=run_quality(tables, caps))
    out = _run(snap)
    assert [(d.scope.branch_id, d.scope.product_id) for d in out.signals if d.type == "product_decline"] == [
        ("fdx:RUH-01", "fdx:P1")
    ]
    assert RunContext and pp


def test_a_broken_calendar_table_is_a_warning_not_a_failed_engine(monkeypatch) -> None:
    from engines.anomaly import engine as anomaly
    from engines.base import RunContext
    from tests.test_anomaly import _snapshot

    def broken(*a, **k):
        raise ValueError("sa_school_holidays.csv: a regional row")

    monkeypatch.setattr(anomaly.cal, "build_calendar", broken)
    out = anomaly.AnomalyEngine().run(RunContext(run_id="r", snapshot=_snapshot(), outputs={}))
    assert out.status == "completed" and any("calendar" in w for w in out.warnings)
    assert len(out.signals) >= 7  # the planted events are still found


def test_ramadan_is_its_own_regime_not_a_month_of_drops() -> None:
    """Sales 35% lower all Ramadan (11 Mar to 9 Apr 2024): no day of it is reported as unusual."""
    import numpy as np

    from engines.anomaly.engine import calendar_info, events, score_branch

    days = pd.date_range("2023-11-01", "2024-05-31")
    rng = np.random.default_rng(1)
    sales = pd.Series(1000 * (1 + 0.05 * rng.standard_normal(len(days))), index=days)
    skip, ramadan = calendar_info(days[0].date(), days[-1].date(), "SA", days[-1].date())
    sales[sales.index.isin(list(ramadan))] *= 0.65
    daily = pd.DataFrame({"business_date": days, "net_sales": sales.to_numpy(), "is_missing_day": False,
                          "is_final": True})  # fmt: skip
    found = events(score_branch(daily, set(), {}, calendar=skip, ramadan=ramadan), days[0])
    in_ramadan = [e for e in found if e.index.isin(list(ramadan)).any()]
    assert len(ramadan) >= 29 and in_ramadan == [], [(e.index.min(), e.index.max()) for e in in_ramadan]


def test_an_outage_on_eid_is_still_reported() -> None:
    from engines.anomaly import engine as anomaly
    from engines.base import RunContext
    from tests.test_anomaly import _snapshot

    out = anomaly.AnomalyEngine().run(
        RunContext(run_id="r", snapshot=_snapshot(planted=[("fdx:JED-02", "2024-06-17", 1, 0.05)]), outputs={})
    )
    hit = [s for s in out.signals if s.scope.branch_id == "fdx:JED-02" and s.period.start == date(2024, 6, 17)]
    assert hit and hit[0].details["direction"] == "drop"


def test_saudi_moon_sightings_apply_to_saudi_branches_only(monkeypatch) -> None:
    from engines.anomaly import engine as anomaly

    seen: list = []
    real = anomaly.cal.build_calendar

    def spy(*a, **k):
        seen.append((a[2], k.get("overrides", "default")))
        return real(*a, **k)

    monkeypatch.setattr(anomaly.cal, "build_calendar", spy)
    for country in ("SA", "EG"):
        anomaly.calendar_info(date(2024, 1, 1), date(2024, 1, 31), country, date(2024, 1, 31))
    assert seen[0] == ("SA", anomaly.cal.OVERRIDES) and seen[1] == ("EG", None)


@pytest.mark.parametrize("country", ["KW", "QA", "BH", "OM", "JO"])
def test_other_hijri_countries_skip_eid_too(country) -> None:
    from engines.anomaly.engine import calendar_days

    assert pd.Timestamp("2024-06-16") in calendar_days(
        date(2024, 6, 1), date(2024, 6, 30), country, (), date(2024, 6, 30)
    )


def test_no_calendar_is_built_for_a_country_without_one(monkeypatch) -> None:
    from engines.anomaly import engine as anomaly

    monkeypatch.setattr(anomaly.cal, "build_calendar", lambda *a, **k: pytest.fail("built for DE"))
    assert anomaly.calendar_days(date(2024, 1, 1), date(2024, 1, 31), "DE", (), date(2024, 1, 31)) == set()
