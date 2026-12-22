"""Task 2 (pre-launch hardening): every day state stays distinct, and a forecast day that is not a normal trading day
says so (C-015 `day_status`), so no number on a doubtful day reads as a normal demand forecast.

History states (engines/forecast/data_checks.py): closed (declared), zero_sales (confirmed open, no sales), missing
(no data, no confirmation), partial, and suspected closure (an undeclared weekday that is usually empty: its days stay
missing, the weekday is reported). Forecast days: declared_closed, suspected_closure, expected_open, schedule_unknown.
Review findings fixed here: F7 (a branch that stopped selling forecast only past days), F10 (two sales sources: the
lagging one's half-received days were trusted), F12 (a sale before opening hid a late start). SYNTHETIC data."""

from __future__ import annotations

from datetime import date, timedelta
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from contracts.data import Capabilities, DataSource
from contracts.results import DAY_STATUSES, ForecastPoint
from data.quality import QualityReport
from data.snapshot import Snapshot
from engines.forecast.closures import BranchMeta, Closure, branch_meta
from engines.forecast.data_checks import MAX_DAYS_BEHIND, branch_frame, check_branch, classify_days
from engines.forecast.engine import HORIZON_DAYS, ForecastEngine, forecast_points

END = date(2023, 6, 30)  # a Friday
FRIDAY = 4


def _frame(days: int, end: date = END) -> pd.DataFrame:
    idx = pd.date_range(pd.Timestamp(end) - pd.Timedelta(days=days - 1), periods=days, freq="D")
    f = pd.DataFrame({"value": 1000.0 + 100.0 * idx.day_of_week, "first_hour": 8.0, "last_hour": 20.0}, index=idx)
    return _sync(f)


def _sync(f: pd.DataFrame) -> pd.DataFrame:
    f["lines"] = (~f["value"].isna()).astype(float) * 10
    f["positive_amount"] = f["value"].clip(lower=0).fillna(0.0)
    f["negative_amount"] = f["value"].clip(upper=0).fillna(0.0)
    return f


def _serve(frame: pd.DataFrame, meta: BranchMeta, end: date = END):
    """One branch through forecast_branch with seasonal naive only (the light context the parallel workers use)."""
    from engines.forecast.models import SEASONAL_NAIVE

    engine = ForecastEngine()
    engine.evaluated_models = (SEASONAL_NAIVE,)
    ctx = SimpleNamespace(marts=None, snapshot=SimpleNamespace(window=(frame.index.min().date(), end)))
    return engine.forecast_branch(ctx, "b1", meta, (), frame=frame)


# ---------------------------------------------------------------- history: the states stay distinct
def test_every_history_state_is_distinct_and_missing_is_never_closed():
    f = _frame(70)
    closed_day, zero_day = f.index[-10], f.index[-11]
    f.loc[[closed_day, zero_day, f.index[-1]], "value"] = np.nan
    f = _sync(f)
    meta = BranchMeta(opens_hour=8, closes_hour=20, data_until=zero_day.date(), closures=(Closure(closed_day.date()),))
    cls = classify_days(f, END, meta)
    assert cls[closed_day] == "closed"  # declared
    assert cls[zero_day] == "zero_sales"  # declared open, source complete, no lines: a genuine zero
    assert cls[f.index[-2]] == "partial"  # sales lines after data_until: the source has not finished the day
    assert cls[f.index[-1]] == "missing"  # no lines after data_until: no confirmation, never closed or zero
    assert classify_days(f, END, BranchMeta(data_until=zero_day.date()))[zero_day] == "missing"  # no hours: no zero
    assert check_branch(f, END, meta).checks.day_counts.closed == 1


def test_a_suspected_closure_is_reported_and_its_days_stay_missing():
    f = _frame(70)
    f.loc[f.index.day_of_week == FRIDAY, "value"] = np.nan  # undeclared, always empty, nothing confirms the days
    check = check_branch(_sync(f), END, BranchMeta(opens_hour=8, closes_hour=20))
    assert check.checks.possibly_closed_weekdays == [FRIDAY]
    assert set(check.day_class[f.index.day_of_week == FRIDAY]) == {"missing"}  # never "closed", never 0
    assert check.checks.day_counts.closed == 0 and any("possibly closed" in w for w in check.warnings)


# ---------------------------------------------------------------- forecast days: day_status
def test_forecast_days_carry_their_status():
    f = _frame(84)
    f.loc[f.index.day_of_week == FRIDAY, "value"] = np.nan
    branch, points, warnings = _serve(_sync(f), BranchMeta(opens_hour=8, closes_hour=20))
    assert branch.status != "excluded" and len(points) == HORIZON_DAYS
    for p in points:
        expected = "suspected_closure" if p.date.weekday() == FRIDAY else "expected_open"
        assert p.day_status == expected, p
    assert any("possibly closed" in w for w in warnings)  # the branch-level warning stays


def test_without_declared_hours_the_schedule_is_unknown_and_declared_closures_say_so():
    f = _frame(84)
    soon = END + timedelta(days=3)
    meta = BranchMeta(closed_weekdays=frozenset({FRIDAY}), closures=(Closure(soon, declared_on=END),))
    f.loc[f.index.day_of_week == FRIDAY, "value"] = np.nan
    _, points, _ = _serve(_sync(f), meta)
    by_day = {p.date: p for p in points}
    assert by_day[soon].day_status == "declared_closed" and by_day[soon].point == 0.0
    assert by_day[soon].method == "declared_closure"
    fridays = [p for p in points if p.date.weekday() == FRIDAY]
    assert fridays and all(p.day_status == "declared_closed" and p.point == 0.0 for p in fridays)
    assert {p.day_status for p in points if p.date != soon and p.date.weekday() != FRIDAY} == {"schedule_unknown"}


def test_a_declared_closure_date_on_a_model_forecast_is_labelled_a_closure_not_a_model():
    """Before C-015 the dated closure was set to 0 but kept method "model" when the served model has no trace."""
    idx = pd.date_range("2023-07-01", periods=3)
    raw = pd.DataFrame({"point": [0.0, 120.0, 130.0]}, index=idx)
    pts = forecast_points("b1", raw, frozenset(), closed_dates=frozenset({date(2023, 7, 1)}), declared_hours=True)
    assert [(p.method, p.day_status) for p in pts] == [
        ("declared_closure", "declared_closed"),
        ("model", "expected_open"),
        ("model", "expected_open"),
    ]


def test_day_status_is_an_open_documented_set():
    schema = ForecastPoint.model_json_schema()["properties"]["day_status"]
    assert "x-known-values" in str(schema) and set(DAY_STATUSES) <= set(str(schema).split("'"))
    base = dict(branch_id="b", date=END, horizon_days=1, target="net_sales", point=1.0, method="model")
    assert ForecastPoint(**base).day_status is None  # older producers: still valid
    with pytest.raises(ValueError, match="unknown forecast day status"):
        ForecastPoint(**base, day_status="closed_maybe")


# ---------------------------------------------------------------- F7: a branch that stopped selling
def test_a_branch_that_stopped_selling_long_ago_is_excluded_not_forecast_into_the_past():
    """Confirmed by the source (data_until): excluded, measured against that date. Unconfirmed: never excluded on
    the snapshot's last day alone (one stray future-dated line moves it: independent review), but `stale`."""
    f = _frame(120, end=END - timedelta(days=40))  # last sale 40 days before the snapshot end
    confirmed = check_branch(f, END, BranchMeta(data_until=END))
    assert confirmed.status == "excluded"
    assert any("before the source's confirmed 2023-06-30: every forecast day would already be past" in r
               for r in confirmed.reasons)  # fmt: skip
    branch, points, warnings = _serve(f, BranchMeta(data_until=END))
    assert branch.status == "excluded" and points == []
    unconfirmed = check_branch(f, END, BranchMeta())
    assert unconfirmed.status != "excluded" and unconfirmed.checks.quality_status == "stale"
    assert any(w.startswith("possibly stopped:") for w in unconfirmed.warnings)


def test_a_branch_lagging_less_than_the_horizon_still_forecasts_from_its_cutoff():
    f = _frame(120, end=END - timedelta(days=MAX_DAYS_BEHIND - 1))
    assert check_branch(f, END, BranchMeta()).status != "excluded"
    _, points, _ = _serve(f, BranchMeta())
    assert points and max(p.date for p in points) > END  # at least one day still ahead of the snapshot


def test_max_days_behind_is_the_forecast_horizon():
    assert MAX_DAYS_BEHIND == HORIZON_DAYS


# ---------------------------------------------------------------- F10: two sales sources on one branch
def _snapshot(sources: list[DataSource]) -> Snapshot:
    caps = Capabilities(tenant_id="t", available=["sales"], sources=sources)
    lines = pd.DataFrame({"branch_id": ["b1", "b1"], "business_date": ["2023-06-29", "2023-06-30"],
                          "net_amount": [10.0, 12.0]})  # fmt: skip
    branches = pd.DataFrame([{"branch_id": "b1", "opens": "08:00", "closes": "20:00"}])
    return Snapshot("s", caps, {"sales-lines": lines, "branches": branches}, QualityReport())


def test_with_two_sales_sources_a_day_is_complete_only_when_both_delivered_it():
    a = DataSource(source_id="foodics", branch_ids=["b1"], capabilities=["sales"], data_until=date(2023, 6, 30))
    b = DataSource(
        source_id="csv", kind="file", branch_ids=["b1"], capabilities=["sales"], data_until=date(2023, 6, 25)
    )
    assert branch_meta(_snapshot([a, b]))["b1"].data_until == date(2023, 6, 25)  # two live sources: the earliest
    assert branch_meta(_snapshot([b, a]))["b1"].data_until == date(2023, 6, 25)  # order does not matter
    one = branch_meta(_snapshot([a]))["b1"]
    assert one.data_until == date(2023, 6, 30) and one.source_id == "foodics"  # a single source: unchanged


def test_a_history_import_or_an_unconfirmed_source_never_drags_completeness_back():
    """Independent review: a CSV history confirmed to its last day (months back) owes no later day, and a source
    with no data_until neither confirms nor holds back; both are named in the run's warnings."""
    from engines.forecast.closures import completeness_notes

    live = DataSource(source_id="foodics", branch_ids=["b1"], capabilities=["sales"], data_until=date(2023, 6, 30))
    history = DataSource(source_id="csv-history", kind="file", branch_ids=["b1"], capabilities=["sales"],
                         data_until=date(2023, 1, 31))  # fmt: skip
    unconfirmed = DataSource(source_id="csv", kind="file", branch_ids=["b1"], capabilities=["sales"])
    for sources in ([live, history], [history, live], [live, unconfirmed]):
        assert branch_meta(_snapshot(sources))["b1"].data_until == date(2023, 6, 30)
    notes = completeness_notes(_snapshot([live, history, unconfirmed]))
    assert any("csv-history (data_until 2023-01-31)" in n and "treated as ended" in n for n in notes)
    assert any(n.startswith("source csv reports no data_until") for n in notes)
    assert completeness_notes(_snapshot([live])) == []


def test_a_pos_source_that_sends_no_sales_does_not_veto_completeness():
    a = DataSource(source_id="foodics", branch_ids=["b1"], capabilities=["sales"], data_until=date(2023, 6, 30))
    inventory = DataSource(source_id="stock", branch_ids=["b1"], capabilities=["inventory"])  # kind pos, no sales
    assert branch_meta(_snapshot([a, inventory]))["b1"].data_until == date(2023, 6, 30)


def test_provenance_lists_each_sales_source_with_its_own_data_until():
    from contracts.results import ForecastBranch
    from engines.forecast.engine import provenance

    a = DataSource(source_id="foodics", branch_ids=["b1"], capabilities=["sales"], data_until=date(2023, 6, 30))
    b = DataSource(
        source_id="csv", kind="file", branch_ids=["b1"], capabilities=["sales"], data_until=date(2023, 6, 25)
    )
    snap = _snapshot([a, b])
    meta = branch_meta(snap)["b1"]
    served = [ForecastBranch.model_construct(status="forecast", branch_id="b1", source_id=meta.source_id,
                                             data_until=meta.data_until)]  # fmt: skip
    got = {(s.source_id, s.data_until) for s in provenance(snap, served).sources}
    assert got == {("foodics", date(2023, 6, 30)), ("csv", date(2023, 6, 25))}  # never foodics with csv's date


def test_lines_arriving_after_a_lagging_data_until_are_partial_and_the_branch_is_forecast_from_it():
    """Sales lines keep arriving but the source confirms nothing after 20 days ago: those days are partial (never
    trained on), and the branch is forecast from its confirmed date, the lagging design. It is not excluded: the
    snapshot's later days are unconfirmed lines, not a confirmed absence."""
    f = _frame(120)
    lag = END - timedelta(days=20)
    check = check_branch(f, END, BranchMeta(data_until=lag))
    assert check.status != "excluded" and check.checks.day_counts.partial == 20
    branch, points, warnings = _serve(f, BranchMeta(data_until=lag))
    assert branch.training_cutoff == lag and points[0].date == lag + timedelta(days=1)
    assert any("is before the snapshot end" in w for w in warnings)


# ---------------------------------------------------------------- F12: a sale before opening
def test_a_sale_before_opening_does_not_hide_a_late_start():
    days = pd.date_range("2023-05-01", "2023-06-30")
    rows = [(d, 9 + (i % 10), 100.0) for d in days for i in range(10)]  # 09:00 .. 18:00, 1000 a day
    late = days[-2]
    rows = [r for r in rows if r[0] != late] + [(late, 7, 5.0), (late, 15, 100.0), (late, 16, 100.0)]
    sales = pd.DataFrame(rows, columns=["business_date", "hour", "net_amount"]).assign(branch_id="b1")
    daily = sales.groupby(["branch_id", "business_date"], as_index=False)["net_amount"].sum()
    daily = daily.rename(columns={"net_amount": "net_sales"})
    meta = BranchMeta(opens_hour=9, closes_hour=18, data_until=days[-1].date())
    frame = branch_frame(daily, sales, "b1", meta=meta)
    assert frame.loc[late, "first_hour"] == 15  # the 07:00 sale is before opening
    assert classify_days(frame, days[-1].date(), meta)[late] == "partial"
    assert frame.loc[days[-3], "first_hour"] == 9  # an ordinary day is unchanged
    no_hours = branch_frame(daily, sales, "b1", meta=BranchMeta())
    assert no_hours.loc[late, "first_hour"] == 7  # without declared hours nothing is known about opening
