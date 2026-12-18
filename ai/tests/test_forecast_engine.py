"""Forecast engine F0: day classification (declared vs inferred closures, genuine zeros, refunds, voids,
partial days), data checks, the seasonal-naive baseline with traceability, the result contract and provenance,
no look-ahead, determinism, fallbacks and tenant isolation."""

from dataclasses import replace
from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest

from clients.dotnet_client import DotNetClient
from connect.orchestrator import Orchestrator
from contracts.results import ForecastResult
from data.marts import Marts
from data.snapshot import build_snapshot
from engines.base import RunContext
from engines.forecast.baselines import seasonal_naive, weekday_mean
from engines.forecast.closures import BranchMeta, Closure, apply_declared_closures
from engines.forecast.data_checks import (
    MIN_DAYS_FOR_MODELS,
    MIN_OBSERVED_DAYS,
    branch_frame,
    check_branch,
    classify_days,
    outlier_dates,
)
from engines.forecast.engine import HORIZON_DAYS, ForecastEngine
from engines.registry import all_engines

END = date(2023, 6, 30)  # a Friday
CUT = pd.Timestamp(END)
OPEN = BranchMeta(opens_hour=8, closes_hour=20)  # declared hours only
COMPLETE = BranchMeta(opens_hour=8, closes_hour=20, data_until=END)  # declared hours + source confirms complete


@pytest.fixture(scope="module", autouse=True)
def _fast_engine():
    """Engine runs here check F0/F1 behaviour, so only seasonal naive is evaluated (and therefore served).
    Every model, and F3 selection, is run by the engine in tests/test_forecast_models.py / _selection.py."""
    from engines.forecast.models import SEASONAL_NAIVE

    saved = ForecastEngine.evaluated_models
    ForecastEngine.evaluated_models = (SEASONAL_NAIVE,)
    yield
    ForecastEngine.evaluated_models = saved


def _frame(days: int, end: date = END, values=None, first_hour=8.0, last_hour=20.0) -> pd.DataFrame:
    """A branch history. NaN value = a day without any sales lines."""
    idx = pd.date_range(pd.Timestamp(end) - pd.Timedelta(days=days - 1), periods=days, freq="D")
    vals = np.asarray(values if values is not None else 1000.0 + 100.0 * idx.day_of_week, dtype=float)
    f = pd.DataFrame({"value": vals, "first_hour": first_hour, "last_hour": last_hour}, index=idx)
    return _sync(f)


def _sync(f: pd.DataFrame) -> pd.DataFrame:
    """Recompute line counts and amounts after a test edits `value` (no lines where value is NaN)."""
    f["lines"] = (~f["value"].isna()).astype(float) * 10
    f["positive_amount"] = f["value"].clip(lower=0).fillna(0.0)
    f["negative_amount"] = f["value"].clip(upper=0).fillna(0.0)
    return f


def _usable(frame: pd.DataFrame, meta=None) -> pd.Series:
    return check_branch(frame, END, meta).usable(frame)


def _run(snapshot):
    return ForecastEngine().run(RunContext(run_id="run_test", snapshot=snapshot, outputs={}))


@pytest.fixture(scope="module")
def coffee_out(snapshot):
    return _run(snapshot)


@pytest.fixture(scope="module")
def multi_snapshot(mock_http):
    return build_snapshot(
        DotNetClient("http://mock", "multi-pos-token", page_size=20000, http=mock_http, tenant_id="demo-multi-pos")
    )


# ---------------------------------------------------------------- closures: declared vs inferred
def test_an_empty_pos_day_is_missing_never_closed():
    f = _frame(60)
    f.iloc[30, 0] = np.nan
    cls = classify_days(_sync(f), END, OPEN)
    assert cls.iloc[30] == "missing" and (cls == "normal").sum() == 59


def test_a_usually_empty_weekday_is_only_reported_as_possibly_closed():
    f = _frame(70)
    f.loc[f.index.day_of_week == 4, "value"] = np.nan  # never any sales on Fridays
    c = check_branch(_sync(f), END)
    assert set(c.day_class[f.index.day_of_week == 4]) == {"missing"}
    assert c.checks.possibly_closed_weekdays == [4] and c.checks.day_counts.closed == 0
    assert any("possibly closed" in w for w in c.warnings)


def test_a_declared_weekly_closure_is_closed():
    f = _frame(70)
    f.loc[f.index.day_of_week == 4, "value"] = np.nan
    meta = BranchMeta(closed_weekdays=frozenset({4}))
    c = check_branch(_sync(f), END, meta)
    assert set(c.day_class[f.index.day_of_week == 4]) == {"closed"}
    assert c.checks.declared_closed_weekdays == [4] and c.checks.possibly_closed_weekdays == []


def test_declared_closure_dates_are_point_in_time():
    f = _frame(60)
    f.iloc[[10, 20], 0] = np.nan
    f = _sync(f)
    d10, d20 = f.index[10].date(), f.index[20].date()
    meta = BranchMeta(
        closures=(Closure(d10, declared_on=d10 - timedelta(days=5)), Closure(d20, declared_on=END))
    )  # announced only at the end
    assert classify_days(f, END, meta).iloc[[10, 20]].tolist() == ["closed", "closed"]  # live: all known
    as_of = d20 + timedelta(days=3)
    assert classify_days(f, as_of, meta, as_of=as_of).iloc[[10, 20]].tolist() == ["closed", "missing"]
    assert Closure(d20).known_by(d20) and not Closure(d20).known_by(d20 - timedelta(days=1))


# ---------------------------------------------------------------- zeros and inferred net-amount classes
def test_a_genuine_zero_needs_declared_hours_and_a_complete_source():
    f = _frame(60)
    f.iloc[30, 0] = np.nan  # no lines at all that day
    f = _sync(f)
    assert classify_days(f, END, COMPLETE).iloc[30] == "zero_sales"
    assert classify_days(f, END, OPEN).iloc[30] == "missing"  # completeness unknown
    assert classify_days(f, END, BranchMeta(data_until=END)).iloc[30] == "missing"  # hours unknown
    shut = replace(COMPLETE, closed_weekdays=frozenset({f.index[30].weekday()}))
    assert classify_days(f, END, shut).iloc[30] == "closed"
    assert _usable(f, COMPLETE).loc[f.index[30]] == 0.0  # used for training as 0


def test_zero_and_negative_net_days_are_inferred_from_amounts_not_labelled_refunds():
    f = _frame(60)
    f.iloc[5, 0], f.iloc[6, 0] = 0.0, -40.0  # lines that net to 0; net below 0
    f = _sync(f)
    f.iloc[7, f.columns.get_loc("negative_amount")] = -25.0  # a normal day with a negative line
    original = f.copy()
    c = check_branch(f, END, COMPLETE)
    assert c.day_class.iloc[5] == "zero_net_activity" and c.day_class.iloc[6] == "negative_net_sales"
    assert c.day_class.iloc[7] == "normal"
    assert c.checks.day_counts.zero_net_activity == 1 and c.checks.day_counts.negative_net_sales == 1
    assert c.checks.classification_basis == "inferred_from_amounts"
    assert c.checks.negative_line_days == 2 and c.checks.negative_line_amount == -65.0  # sign kept
    assert any("inferred from amounts" in w for w in c.warnings)
    pd.testing.assert_frame_equal(f, original)  # amounts are never changed
    assert f.index[5] not in _usable(f, COMPLETE).index and f.index[6] not in _usable(f, COMPLETE).index


# ---------------------------------------------------------------- partial days
def test_sales_after_the_sources_last_complete_day_are_partial():
    c = check_branch(_frame(60), END, BranchMeta(data_until=END - timedelta(days=1)))
    assert c.checks.partial_dates == [END] and c.day_class.iloc[-1] == "partial"


def test_short_day_is_partial_only_with_declared_hours_and_a_complete_source():
    f = _frame(60)
    f.iloc[-8, 0] *= 0.3  # low sales, full hours: a slow day
    f.iloc[-1, 0] *= 0.3
    f.iloc[-1, f.columns.get_loc("last_hour")] = 12.0  # low sales and stopped at 12:00
    f = _sync(f)
    cls = classify_days(f, END, COMPLETE)
    assert cls.iloc[-8] == "normal" and cls.iloc[-1] == "partial"
    assert classify_days(f, END).iloc[-1] == "normal"  # timestamps alone: never partial
    assert classify_days(f, END, OPEN).iloc[-1] == "normal"  # hours but completeness unknown


def test_overnight_branch_still_detects_a_partial_day():
    meta = BranchMeta(opens_hour=16, closes_hour=2, data_until=END)
    days = pd.date_range(end=CUT, periods=60, freq="D")
    daily = pd.DataFrame({"branch_id": "1", "business_date": days, "net_sales": 1000.0 + 100.0 * days.day_of_week})
    rows = [(d, h, 100.0) for d in days[:-1] for h in (16, 23, 0, 1)]  # trades 16:00 .. 01:59
    rows += [(days[-1], 16, 100.0), (days[-1], 18, 100.0)]  # last day stopped at 18:00
    sales = pd.DataFrame(rows, columns=["business_date", "hour", "net_amount"]).assign(branch_id="1")
    daily.loc[daily.index[-1], "net_sales"] *= 0.3
    frame = branch_frame(daily, sales, "1", meta=meta)
    assert frame["last_hour"].iloc[0] == 25  # 01:00 counts as 25 for an overnight branch
    cls = classify_days(frame, END, meta)
    assert cls.iloc[-1] == "partial" and (cls.iloc[:-1] == "normal").all()


def test_classification_never_looks_ahead():
    f = _frame(90, values=1000.0 + np.arange(90) * 5)
    cut = END - timedelta(days=20)
    before = classify_days(f, cut, COMPLETE)
    g = f.copy()
    g.loc[g.index > pd.Timestamp(cut), "value"] = np.nan  # change only the future
    pd.testing.assert_series_equal(classify_days(_sync(g), cut, COMPLETE), before)


def test_branch_frame_counts_lines_amounts_and_hours():
    daily = pd.DataFrame(
        {
            "branch_id": ["1", "1", "2"],
            "business_date": pd.to_datetime(["2023-01-01", "2023-01-03", "2023-01-01"]),
            "net_sales": [10.0, 30.0, 99.0],
        }
    )
    sales = pd.DataFrame(
        {
            "branch_id": ["1", "1", "1", "1"],
            "business_date": pd.to_datetime(["2023-01-01", "2023-01-01", "2023-01-01", "2023-01-03"]),
            "hour": [7, 19, 12, 9],
            "net_amount": [8.0, 4.0, -2.0, 30.0],
        }
    )
    f = branch_frame(daily, sales, "1")
    assert list(f.index.day) == [1, 2, 3] and np.isnan(f["value"].iloc[1]) and f["lines"].iloc[1] == 0
    assert (f["lines"].iloc[0], f["positive_amount"].iloc[0], f["negative_amount"].iloc[0]) == (3, 12.0, -2.0)
    assert f["first_hour"].iloc[0] == 7 and f["last_hour"].iloc[0] == 19


# ---------------------------------------------------------------- data checks
def test_too_little_history_is_excluded():
    c = check_branch(_frame(MIN_OBSERVED_DAYS - 1), END)
    assert c.status == "excluded" and c.checks.quality_status == "excluded" and "need at least" in c.reasons[0]


def test_short_history_uses_baseline_only():
    c = check_branch(_frame(30), END)
    assert c.status == "short_history" and str(MIN_DAYS_FOR_MODELS) in c.reasons[0]
    assert check_branch(_frame(MIN_DAYS_FOR_MODELS), END).status == "forecast"


def test_stale_branch_is_excluded_only_when_the_source_confirms_completeness():
    f = _frame(120)
    f.iloc[-10:, 0] = -5.0  # 10 days with lines but nothing usable
    c = check_branch(_sync(f), END, COMPLETE)
    assert c.status == "excluded" and "last 10 confirmed open days" in c.reasons[0]


def test_confirmed_genuine_zeros_are_usable_not_stale():
    """Regression: no positive sales on confirmed open, complete days is real data (zero), not staleness."""
    f = _frame(120, end=END - timedelta(days=10))  # no lines at all for the last 10 days
    c = check_branch(f, END, COMPLETE)
    assert c.status == "forecast" and c.checks.quality_status == "ok"
    assert c.checks.day_counts.zero_sales == 10 and c.checks.last_usable_date == END
    assert (c.usable(f).iloc[-10:] == 0.0).all()


def test_observed_data_elsewhere_only_marks_a_branch_possibly_stale():
    f = _frame(120, end=END - timedelta(days=10))
    c = check_branch(f, END, replace(OPEN, observed_until=END))  # other branches of the source have data
    assert c.status == "forecast" and c.checks.quality_status == "stale"
    assert c.checks.completeness_basis == "observed" and any("possibly stale" in w for w in c.warnings)


def test_unconfirmed_days_do_not_make_a_branch_stale():
    f = _frame(120, end=END - timedelta(days=10))
    assert check_branch(f, END).status == "forecast"  # no declared hours: open days unconfirmed
    late_source = replace(OPEN, data_until=END - timedelta(days=9))  # source only complete 9 days ago
    assert check_branch(f, END, late_source).status == "forecast"


def test_declared_closures_do_not_count_as_open_days():
    f = _frame(120)
    f.iloc[-9:, 0] = np.nan  # 9 days shut for Eid, declared
    f = _sync(f)
    eid = tuple(Closure(d.date(), declared_on=f.index[-30].date()) for d in f.index[-9:])
    shut = check_branch(f, END, replace(COMPLETE, closures=eid))
    assert shut.status == "forecast" and shut.checks.day_counts.closed == 9
    unconfirmed = check_branch(f, END, replace(OPEN, observed_until=END))  # undeclared, unconfirmed: 9 missing
    assert unconfirmed.checks.quality_status == "stale" and unconfirmed.checks.day_counts.missing == 9


def test_void_days_count_as_open_days_without_usable_sales():
    f = _frame(120)
    f.iloc[-10:, 0] = 0.0  # only voided lines for 10 days
    c = check_branch(_sync(f), END, COMPLETE)
    assert c.status == "excluded" and "last 10 confirmed open days" in c.reasons[0]


def test_unknown_completeness_is_reported():
    c = check_branch(_frame(90), END)
    assert c.checks.completeness_basis == "unknown" and any("completeness unknown" in w for w in c.warnings)
    assert check_branch(_frame(90), END, COMPLETE).checks.completeness_basis == "source_data_until"


def test_missing_and_unusual_days_are_reported_not_removed():
    idx = pd.date_range(end=pd.Timestamp(END), periods=120, freq="D")
    noisy = (1000.0 + 100.0 * idx.day_of_week) * np.random.default_rng(0).uniform(0.9, 1.1, 120)
    f = _frame(120, values=noisy)
    f.iloc[5:40, 0] = np.nan  # 35 of 120 days missing (29%)
    f.iloc[-3, 0] *= 20  # one huge day
    c = check_branch(_sync(f), END, BranchMeta(opens_hour=8, closes_hour=20, observed_until=END))
    assert c.status == "forecast" and c.checks.quality_status == "warning"
    assert c.checks.day_counts.missing == 35
    assert c.checks.outlier_dates == [f.index[-3].date()]
    assert any("no confirmation" in w for w in c.warnings) and any("unusual" in w for w in c.warnings)


def test_clean_branch_with_a_complete_source_is_ok():
    c = check_branch(_frame(90), END, COMPLETE)
    assert c.checks.quality_status == "ok" and c.warnings == []


def test_outliers_need_enough_days_of_that_weekday():
    s = _frame(20)["value"]
    s.iloc[-1] *= 50
    assert outlier_dates(s) == []  # 3 per weekday: too few to judge


# ---------------------------------------------------------------- seasonal naive + traceability
def test_seasonal_naive_repeats_last_same_weekday_and_says_where_from():
    f = seasonal_naive(_usable(_frame(28)), [], CUT, 14)
    assert f.index[0] == CUT + pd.Timedelta(days=1) and len(f) == 14
    assert all(r.point == 1000.0 + 100.0 * d.day_of_week for d, r in f.iterrows())
    assert set(f["method"]) == {"last_week"}
    first = f.iloc[0]
    assert first.source_date == (END - timedelta(days=6)) and first.source_value == first.point


def test_seasonal_naive_skips_an_unusable_day_to_the_week_before():
    fr = _frame(28)
    fr.iloc[-7, 0] = np.nan  # last week's Saturday missing
    fr.iloc[-14, 0] = 555.0
    fr = _sync(fr)
    f = seasonal_naive(_usable(fr), [], CUT, 7)
    assert f.iloc[0].point == 555.0 and f.iloc[0].method == "earlier_week"
    assert f.iloc[0].source_date == fr.index[-14].date()


def test_a_genuine_zero_is_a_valid_source_day():
    fr = _frame(28)
    fr.iloc[-7, 0] = np.nan  # complete source, declared open: real zero
    f = seasonal_naive(_usable(_sync(fr), COMPLETE), [], CUT, 7)
    assert f.iloc[0].point == 0.0 and f.iloc[0].method == "last_week"


def test_declared_weekly_closure_forecasts_zero_and_an_inferred_one_does_not():
    fr = _frame(70)
    fr.loc[fr.index.day_of_week == 5, "value"] = np.nan  # no Saturday sales
    fr = _sync(fr)
    declared = seasonal_naive(_usable(fr), [5], CUT, 7)
    sat = declared[declared.index.day_of_week == 5].iloc[0]
    assert sat.point == 0.0 and sat.method == "declared_closed_weekday" and sat.source_date is None
    inferred = seasonal_naive(_usable(fr), [], CUT, 7)  # not declared: never 0 from empty days
    assert inferred[inferred.index.day_of_week == 5].iloc[0].method == "recent_mean"


def test_seasonal_naive_falls_back_to_recent_mean_for_an_unseen_weekday():
    usable = _frame(28)["value"]
    usable = usable[usable.index.day_of_week != 0]  # no usable Monday at all
    f = seasonal_naive(usable, [], CUT, 7)
    mon = f[f.index.day_of_week == 0].iloc[0]
    assert mon.method == "recent_mean" and mon.point == pytest.approx(usable.iloc[-7:].mean())


def test_declared_closure_dates_in_the_horizon_are_point_in_time():
    base = seasonal_naive(_usable(_frame(28)), [], CUT, 7)
    day = END + timedelta(days=2)
    meta = BranchMeta(closures=(Closure(day, declared_on=END + timedelta(days=1)),))
    assert apply_declared_closures(base, meta, as_of=END).loc[pd.Timestamp(day), "point"] > 0  # not known yet
    shut = apply_declared_closures(base, meta, as_of=None).loc[pd.Timestamp(day)]  # live run
    assert shut.point == 0.0 and shut.method == "declared_closure"


def test_baselines_never_look_past_the_cutoff():
    usable = _usable(_frame(60))
    cutoff = CUT - pd.Timedelta(days=14)
    before = seasonal_naive(usable, [], cutoff, 14)
    mean_before = weekday_mean(usable, [], cutoff, 14)
    usable[usable.index > cutoff] = 1e9  # change only the future
    pd.testing.assert_frame_equal(seasonal_naive(usable, [], cutoff, 14), before)
    pd.testing.assert_frame_equal(weekday_mean(usable, [], cutoff, 14), mean_before)


# ---------------------------------------------------------------- the engine
def test_engine_result_matches_the_contract(coffee_out, snapshot):
    assert coffee_out.status == "completed"
    res = ForecastResult.model_validate(coffee_out.result)
    assert res.contract_version == "forecast.v1" and res.unit == "money" and res.currency == "USD"
    assert res.run.tenant_id == snapshot.tenant_id and res.run.input_snapshot_id == snapshot.snapshot_id
    prov = res.provenance
    assert prov.tenant_id == snapshot.tenant_id and prov.input_snapshot_id == snapshot.snapshot_id
    assert (prov.data_window.start, prov.data_window.end) == snapshot.window
    assert [s.source_id for s in prov.sources] == ["maven-pos"]
    assert {b.branch_id for b in res.branches} == {"3", "5", "8"}
    assert all(
        b.status == "forecast"
        and b.model == "seasonal_naive"
        and b.training_cutoff == END
        and b.checks.quality_status == "ok"
        and b.checks.completeness_basis == "observed"
        and b.source_id == "maven-pos"
        and b.observed_until == END
        and len(b.training_data_hash or "") == 64
        for b in res.branches
    )
    assert len(res.points) == 3 * HORIZON_DAYS
    assert {p.date for p in res.points} == {END + timedelta(days=h) for h in range(1, HORIZON_DAYS + 1)}
    accepted = {b.branch_id for b in res.branches if b.intervals and b.intervals.accepted}
    assert all((p.lower is not None) == (p.branch_id in accepted) for p in res.points)  # F4: only if accepted


def test_every_point_traces_to_a_real_history_day(coffee_out, snapshot):
    daily = Marts(snapshot).branch_daily
    res = ForecastResult.model_validate(coffee_out.result)
    for p in res.points:
        assert p.method == "last_week" and p.source_date is not None and p.source_date <= END
        assert p.source_date.weekday() == p.date.weekday()
        src = daily[(daily["branch_id"] == p.branch_id) & (daily["business_date"] == pd.Timestamp(p.source_date))]
        assert p.point == p.source_value == pytest.approx(round(float(src["net_sales"].iloc[0]), 2))


def test_engine_is_deterministic(coffee_out, snapshot):
    again = _run(snapshot)
    strip = lambda r: {k: v for k, v in r.items() if k != "run"}  # noqa: E731  run envelope has a timestamp
    assert strip(again.result) == strip(coffee_out.result)


def test_silent_branch_without_confirmed_completeness_is_flagged_not_dropped(snapshot):
    """The demo POS reports no data_until: other branches having data does not prove branch 8's is complete."""
    sales = snapshot.tables["sales-lines"]
    last_10_days = pd.to_datetime(sales["business_date"]) > pd.Timestamp(END - timedelta(days=10))
    cut = (sales["branch_id"].astype(str) == "8") & last_10_days
    out = _run(replace(snapshot, tables={**snapshot.tables, "sales-lines": sales[~cut]}))
    res = ForecastResult.model_validate(out.result)
    by_id = {b.branch_id: b for b in res.branches}
    assert by_id["8"].status == "forecast" and by_id["8"].checks.quality_status == "stale"
    assert {p.branch_id for p in res.points} == {"3", "5", "8"}
    assert any("branch 8: possibly stale" in w for w in out.warnings)


def test_silent_branch_with_confirmed_completeness_trains_on_genuine_zeros(snapshot, monkeypatch):
    """The source confirms branch 8's last 10 days complete and the branch was open: they are real zeros."""
    import engines.forecast.engine as eng

    real = eng.branch_meta
    monkeypatch.setattr(
        eng, "branch_meta", lambda snap: {b: replace(m, data_until=END) for b, m in real(snap).items()}
    )  # the source now confirms coverage
    sales = snapshot.tables["sales-lines"]
    last_10_days = pd.to_datetime(sales["business_date"]) > pd.Timestamp(END - timedelta(days=10))
    cut = (sales["branch_id"].astype(str) == "8") & last_10_days
    out = _run(replace(snapshot, tables={**snapshot.tables, "sales-lines": sales[~cut]}))
    res = ForecastResult.model_validate(out.result)
    b8 = next(b for b in res.branches if b.branch_id == "8")
    assert b8.status == "forecast" and b8.checks.day_counts.zero_sales == 10
    assert all(p.point == 0.0 and p.method == "last_week" for p in res.points if p.branch_id == "8")


def test_unusable_days_on_confirmed_open_days_exclude_a_branch(snapshot, monkeypatch):
    import engines.forecast.engine as eng

    real = eng.branch_meta
    monkeypatch.setattr(eng, "branch_meta", lambda snap: {b: replace(m, data_until=END) for b, m in real(snap).items()})
    sales = snapshot.tables["sales-lines"].copy()
    last_10_days = pd.to_datetime(sales["business_date"]) > pd.Timestamp(END - timedelta(days=10))
    hit = (sales["branch_id"].astype(str) == "8") & last_10_days
    sales.loc[hit, "net_amount"] = -sales.loc[hit, "net_amount"].abs()  # lines, but every day nets negative
    out = _run(replace(snapshot, tables={**snapshot.tables, "sales-lines": sales}))
    res = ForecastResult.model_validate(out.result)
    by_id = {b.branch_id: b for b in res.branches}
    assert by_id["8"].status == "excluded" and by_id["8"].model is None and by_id["8"].backtests == []
    assert {p.branch_id for p in res.points} == {"3", "5"}
    assert any("branch 8 not forecast" in w for w in out.warnings)


def test_no_forecastable_branch_skips_the_engine(snapshot):
    sales = snapshot.tables["sales-lines"]
    recent = pd.to_datetime(sales["business_date"]) > pd.Timestamp(END - timedelta(days=10))
    out = _run(replace(snapshot, tables={**snapshot.tables, "sales-lines": sales[recent]}))
    assert out.status == "skipped" and out.result is None


def test_short_history_tenant_is_forecast_but_not_backtested(multi_snapshot):
    res = ForecastResult.model_validate(_run(multi_snapshot).result)
    assert res.evaluation_status == "not_backtested" and res.currency == "SAR"
    assert all(b.status == "short_history" and b.backtests == [] for b in res.branches)
    dxb = next(b for b in res.branches if b.branch_id == "sq:DXB-07")
    assert dxb.source_id == "square-uae" and dxb.data_until == date(2024, 3, 26)
    assert dxb.checks.completeness_basis == "source_data_until" and dxb.checks.day_counts.missing == 2


def test_tenants_never_mix(coffee_out, multi_snapshot):
    res = ForecastResult.model_validate(_run(multi_snapshot).result)
    assert res.run.tenant_id == res.provenance.tenant_id == "demo-multi-pos"
    ids = {b.branch_id for b in res.branches} | {p.branch_id for p in res.points}
    assert ids <= {"fdx:RUH-01", "fdx:JED-02", "sq:DXB-07"} and not ids & {"3", "5", "8"}
    assert {s.source_id for s in res.provenance.sources} <= {"foodics-ksa", "square-uae"}


def test_orchestrator_runs_forecast_after_metrics(snapshot):
    report = Orchestrator(all_engines()).run(snapshot, only=["forecast"])
    assert report.order == ["metrics", "forecast"]
    assert report.status == {"metrics": "completed", "forecast": "completed"}


def test_declared_future_closure_is_forecast_as_zero(snapshot, monkeypatch):
    import engines.forecast.engine as eng

    closure = Closure(END + timedelta(days=3), declared_on=END - timedelta(days=20))
    real = eng.branch_meta
    monkeypatch.setattr(
        eng, "branch_meta", lambda snap: {b: replace(m, closures=(closure,)) for b, m in real(snap).items()}
    )
    res = ForecastResult.model_validate(_run(snapshot).result)
    shut = [p for p in res.points if p.date == closure.day]
    assert len(shut) == 3 and all(
        p.point == 0 and p.method == "declared_closure" and p.source_date is None for p in shut
    )


def test_a_weekday_the_branch_started_trading_is_forecast_normally():
    f = _frame(182)
    fridays = f.index.day_of_week == 4
    f.loc[fridays & (f.index < pd.Timestamp("2023-06-02")), "value"] = np.nan  # empty Fridays, trading since June
    c = check_branch(_sync(f), END)
    assert c.checks.possibly_closed_weekdays == []
    fc = seasonal_naive(c.usable(f), [], CUT, 7)
    assert fc[fc.index.day_of_week == 4].iloc[0].point == 1400.0


# ---------------------------------------------------------------- local time and .NET compatibility
def test_hours_and_dates_are_the_branchs_local_values(multi_snapshot):
    """Sales time and business_date are local to Branch.timezone (contract). The engine never converts them, so
    a Dubai branch's hours compare with its own opening hours, not Riyadh's or UTC."""
    from engines.forecast.closures import branch_meta

    m = Marts(multi_snapshot)
    metas = branch_meta(multi_snapshot)
    branches = multi_snapshot.tables["branches"].set_index("branch_id")
    assert branches.loc["sq:DXB-07", "timezone"] == "Asia/Dubai"
    assert branches.loc["fdx:RUH-01", "timezone"] == "Asia/Riyadh"
    for bid, meta in metas.items():
        frame = branch_frame(m.branch_daily, m.sales, bid, meta=meta)
        traded = frame.dropna(subset=["first_hour"])
        assert traded["first_hour"].min() >= meta.opens_hour and traded["last_hour"].max() < meta.closes_hour
        local_days = set(pd.to_datetime(m.sales[m.sales["branch_id"] == bid]["business_date"]))
        assert set(traded.index) == local_days  # the branch's own business days, unshifted


def test_forecast_contract_has_no_closed_enums_for_dotnet():
    """Fields that may gain values are strings with x-known-values: a strict .NET deserializer keeps working."""
    import json

    from contracts.results import METHODS, ForecastPoint

    schema = ForecastResult.model_json_schema()
    assert '"enum"' not in json.dumps(schema)
    point = schema["$defs"]["ForecastPoint"]["properties"]["method"]
    assert point["type"] == "string" and point["x-known-values"] == list(METHODS)
    with pytest.raises(ValueError, match="unknown forecast method"):  # we still only SEND documented values
        ForecastPoint(branch_id="1", date=END, horizon_days=1, target="net_sales", point=1.0, method="guess")
