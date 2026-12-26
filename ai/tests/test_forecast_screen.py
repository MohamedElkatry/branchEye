"""Forecast screen (C-041). SYNTHETIC data (the multi-POS mock): checks the mechanics only, never accuracy."""

from __future__ import annotations

from datetime import date, timedelta

import pandas as pd
import pytest

from connect import i18n
from contracts.data import Capabilities
from contracts.results import DAY_TAGS, PLANNING_NOTE_KINDS, ForecastScreenResult
from data import occasions as occ
from data.quality import run_quality
from data.snapshot import Snapshot
from engines.base import EngineOutput, RunContext
from engines.forecast.engine import ForecastEngine
from engines.forecast.models import SEASONAL_NAIVE
from engines.forecast_screen import engine as fs
from mock_dotnet import multi_pos

BRANCHES = ["fdx:JED-02", "fdx:RUH-01", "sq:DXB-07"]


@pytest.fixture(scope="module")
def snap() -> Snapshot:
    tables = dict(multi_pos.load_tables(16 * 7))  # a copy: load_tables is cached and shared by other test modules
    tables.pop("alert-thresholds")
    caps = Capabilities(**multi_pos.capabilities(16 * 7))
    return Snapshot(snapshot_id="s", capabilities=caps, tables=tables, quality=run_quality(tables, caps))


def _ctx(snap: Snapshot, fc: EngineOutput | None) -> RunContext:
    return RunContext(run_id="r", snapshot=snap, outputs={} if fc is None else {"forecast": fc})


def _fc(snap: Snapshot, values: dict[str, list[float]], status: dict | None = None, summary=None,
        orders: bool = False, excluded: tuple[str, ...] = ()) -> EngineOutput:  # fmt: skip
    """A forecast output as the forecast engine hands it downstream, with chosen points."""
    start = pd.Timestamp(snap.window[1]) + pd.Timedelta(days=1)
    rows = []
    for b, vals in values.items():
        for h, v in enumerate(vals, 1):
            day = start + pd.Timedelta(days=h - 1)
            rows.append({"branch_id": b, "date": day.date(), "horizon_days": h, "target": "net_sales", "point": v,
                         "lower": v * 0.8, "upper": v * 1.2, "interval_level": 0.8,
                         "day_status": (status or {}).get((b, h), "expected_open")})  # fmt: skip
    branches = [{"branch_id": b, "status": "forecast", "training_cutoff": snap.window[1].isoformat()} for b in values]
    branches += [
        {"branch_id": b, "status": "excluded", "training_cutoff": snap.window[1].isoformat()} for b in excluded
    ]
    extra = []
    if orders:
        pts = [{**r, "target": "orders", "point": r["point"] / 50} for r in rows]
        extra = [("forecasts", {"target": "orders", "points": pts})]
    data = {"daily": pd.DataFrame(rows), "branches": []}
    if summary is not None:
        data["accuracy"] = summary
    result = {"run": {"run_id": "fc_run"}, "branches": branches, "horizon_days": max(map(len, values.values())),
              "data_origin": "demo", "validation_label": "DEMO DATA — NOT PRODUCTION VALIDATED"}  # fmt: skip
    return EngineOutput(data=data, result=result, extra_results=extra)


def _result(out: EngineOutput) -> ForecastScreenResult:
    assert out.status == "completed", out.warnings
    return ForecastScreenResult.model_validate(out.result)


def _scope(res: ForecastScreenResult, branch: str | None):
    return next(s for s in res.scopes if s.branch_id == branch)


# ---------------------------------------------------------------- with the real forecast engine
def test_screen_from_the_served_forecast(snap, monkeypatch) -> None:
    monkeypatch.setattr(ForecastEngine, "evaluated_models", (SEASONAL_NAIVE,))
    monkeypatch.setattr(ForecastEngine, "targets", ("net_sales", "orders"))
    monkeypatch.setattr(ForecastEngine, "use_accuracy", False)
    fc = ForecastEngine().run(RunContext(run_id="f", snapshot=snap, outputs={}))
    res = _result(fs.ForecastScreenEngine().run(_ctx(snap, fc)))
    points = fc.data["daily"]
    assert res.forecast_run_id == fc.result["run"]["run_id"] and res.orders_status == "available"
    assert res.validation_label == fc.result["validation_label"] and not res.production_validated
    for b in sorted(points["branch_id"].astype(str).unique()):
        s = _scope(res, b)
        mine = points[points["branch_id"].astype(str) == b].sort_values("date")
        assert s.first_day == mine["date"].iloc[0]  # the day after the training cutoff
        assert s.first_day_net_sales == round(float(mine["point"].iloc[0]), 2)  # copied, never recomputed
        assert [d.net_sales for d in s.days] == [round(float(v), 2) for v in mine["point"]]
        assert s.first_day_orders is not None and s.accuracy.status == "off"
    net = _scope(res, None)
    for d in net.days:  # the network is the sum of the branches on days every branch has a point
        day = points[pd.to_datetime(points["date"]).dt.date == d.date]
        assert day["branch_id"].nunique() == len(net.branches_included)
        assert d.net_sales == pytest.approx(day["point"].sum(), abs=0.05) and d.lower is None
    for s in res.scopes:
        for n in s.notes:
            assert i18n.render(n.text_key, n.params, "en") and i18n.render(n.text_key, n.params, "ar")
            assert i18n.MESSAGES[n.title_key]["ar"]


# ---------------------------------------------------------------- with a chosen forecast
def test_comparisons_use_the_last_seven_final_actual_days(snap) -> None:
    res = _result(fs.ForecastScreenEngine().run(_ctx(snap, _fc(snap, {"fdx:RUH-01": [1000.0] * 14}))))
    s = _scope(res, "fdx:RUH-01")
    d = RunContext(run_id="x", snapshot=snap, outputs={}).marts.branch_daily
    d = d[(d["branch_id"] == "fdx:RUH-01") & ~d["is_missing_day"] & d["is_final"]].sort_values("business_date")
    last7 = float(d["net_sales"].tail(7).sum())
    assert s.vs_last_7_day_avg_pct == round((1000 - last7 / 7) / (last7 / 7) * 100, 1)
    assert s.next_7_net_sales == 7000.0 and s.vs_prior_7_pct == round((1000 - last7 / 7) / (last7 / 7) * 100, 1)
    assert res.orders_status == "hidden" and s.first_day_orders is None  # no orders target published
    assert res.metric_source == "ai_working"


def test_peak_quiet_closure_tags_and_notes(snap) -> None:
    vals = [1000.0, 1000.0, 1500.0, 1000.0, 600.0, 1000.0, 0.0] + [1000.0] * 7
    status = {("fdx:RUH-01", 7): "declared_closed", ("fdx:RUH-01", 10): "suspected_closure"}
    s = _scope(_result(fs.ForecastScreenEngine().run(_ctx(snap, _fc(snap, {"fdx:RUH-01": vals}, status)))),
               "fdx:RUH-01")  # fmt: skip
    tags = {d.date: d.tags for d in s.days}
    days = [d.date for d in s.days]
    assert "peak" in tags[days[2]] and "quiet" in tags[days[4]]
    assert "declared_closed" in tags[days[6]] and "quiet" not in tags[days[6]]  # a closed day is never "quiet"
    assert "suspected_closure" in tags[days[9]]
    kinds = {n.kind: n for n in s.notes}
    assert kinds["peak_day"].dates == [days[2]] and kinds["quiet_day"].dates == [days[4]]
    assert kinds["declared_closure"].params["count"] == 1 and "suspected_closure" in kinds
    average = sum(v for i, v in enumerate(vals) if i != 6) / 13  # declared closed days leave the average
    assert kinds["peak_day"].params["pct"] == round((1500 - average) / average * 100, 1)
    assert all(t in DAY_TAGS for d in s.days for t in d.tags)
    assert all(n.kind in PLANNING_NOTE_KINDS for n in s.notes)


def test_weekend_and_payday_tags_follow_the_country(snap) -> None:
    out = fs.ForecastScreenEngine().run(_ctx(snap, _fc(snap, {"fdx:RUH-01": [1000.0] * 28})))
    s = _scope(_result(out), "fdx:RUH-01")
    weekend = [d.date for d in s.days if "weekend" in d.tags]
    assert weekend and all(d.weekday() in (4, 5) for d in weekend)  # Saudi weekend: Friday, Saturday
    paydays = [d.date for d in s.days if "payday" in d.tags]
    assert all(d.day in (24, 25, 26, 27) for d in paydays)  # the 27th, moved back off the weekend


def test_network_never_sums_a_partial_day_and_lists_excluded_branches(snap) -> None:
    fc = _fc(snap, {"fdx:RUH-01": [100.0] * 14, "fdx:JED-02": [50.0] * 10}, excluded=("sq:DXB-07",))
    net = _scope(_result(fs.ForecastScreenEngine().run(_ctx(snap, fc))), None)
    assert len(net.days) == 10 and all(d.net_sales == 150.0 for d in net.days)
    assert net.branches_missing == ["sq:DXB-07"] and net.branches_included == ["fdx:JED-02", "fdx:RUH-01"]


def test_accuracy_card_is_the_engines_live_figure_or_says_why_not(snap) -> None:
    summary = pd.DataFrame([
        {"branch_id": "all", "horizon_bucket": "1-7", "segment": "all", "n": 40, "wape": 12.345},
        {"branch_id": "fdx:RUH-01", "horizon_bucket": "1-7", "segment": "all", "n": 20, "wape": 9.0},
        {"branch_id": "fdx:RUH-01", "horizon_bucket": "all", "segment": "all", "n": 40, "wape": 3.0},
    ])  # fmt: skip
    res = _result(fs.ForecastScreenEngine().run(_ctx(snap, _fc(snap, {"fdx:RUH-01": [100.0] * 14}, summary=summary))))
    net, ruh = _scope(res, None).accuracy, _scope(res, "fdx:RUH-01").accuracy
    assert net.status == "available" and net.value == 12.3 and net.scored_days == 40 and net.metric == "wape"
    assert ruh.status == "collecting" and ruh.value is None and ruh.scored_days == 20  # 20 < 28: no number yet
    assert i18n.render(ruh.message_key, ruh.model_dump(), "ar")
    off = fs.accuracy_card(None, "all", snap.window[1])
    assert off.status == "off" and off.value is None


def test_skips_without_a_forecast_and_when_switched_off(snap, monkeypatch) -> None:
    assert fs.ForecastScreenEngine().run(_ctx(snap, None)).status == "skipped"
    monkeypatch.setattr(fs, "ENABLED", False)
    assert fs.ForecastScreenEngine().run(_ctx(snap, _fc(snap, {"fdx:RUH-01": [1.0] * 14}))).status == "skipped"


def test_a_broken_calendar_only_drops_the_tags(snap, monkeypatch) -> None:
    def boom(*a, **k):
        raise RuntimeError("calendar table missing")

    monkeypatch.setattr(fs.cal, "build_calendar", boom)
    out = fs.ForecastScreenEngine().run(_ctx(snap, _fc(snap, {"fdx:RUH-01": [1000.0] * 14})))
    s = _scope(_result(out), "fdx:RUH-01")
    assert s.days and not any("weekend" in d.tags for d in s.days)
    assert any("no calendar tags" in w for w in out.warnings)


def test_empty_live_accuracy_is_collecting_not_a_crash(snap) -> None:
    """Review finding: live accuracy on, nothing scored yet (a new tenant): the summary is an empty frame."""
    res = _result(fs.ForecastScreenEngine().run(_ctx(snap, _fc(snap, {"fdx:RUH-01": [1.0] * 14},
                                                              summary=pd.DataFrame()))))  # fmt: skip
    card = _scope(res, None).accuracy
    assert card.status == "collecting" and card.scored_days == 0 and card.value is None


def test_a_closed_weekday_is_compared_like_with_like(snap) -> None:
    """Review finding: a declared-closed day at 0 in the next 7 made a flat branch look 14% down."""
    d = RunContext(run_id="x", snapshot=snap, outputs={}).marts.branch_daily
    d = d[(d["branch_id"] == "fdx:RUH-01") & ~d["is_missing_day"] & d["is_final"]].sort_values("business_date")
    avg = float(d["net_sales"].tail(7).mean())
    vals = [avg] * 14
    vals[3] = vals[10] = 0.0
    status = {("fdx:RUH-01", 4): "declared_closed", ("fdx:RUH-01", 11): "declared_closed"}
    s = _scope(_result(fs.ForecastScreenEngine().run(_ctx(snap, _fc(snap, {"fdx:RUH-01": vals}, status)))),
               "fdx:RUH-01")  # fmt: skip
    assert s.vs_prior_7_pct == 0.0 and not [n for n in s.notes if n.kind in ("week_up", "week_down")]
    assert s.next_7_net_sales == round(avg * 6, 2)  # the calendar total still counts the closed day as 0


# ---------------------------------------------------------------- Ramadan, Eid and the Saudi calendar (any year)
def _with_window(monkeypatch, end: date) -> None:
    """The snapshot ends on `end`: the forecast starts the day after (as_of for the calendar is that last day)."""
    monkeypatch.setattr(Snapshot, "window", property(lambda self: (end - timedelta(days=90), end)))


def _occasion_span(year: int, key: str, as_of: date) -> occ.Span:
    frame = occ.occasion_frame(date(year, 1, 1), date(year, 12, 31), "SA", as_of)
    return next(s for s in occ.spans(frame) if s.key == key)


@pytest.mark.parametrize("year", [2027, 2030])  # any year: the dates come from the calendar tables
def test_ramadan_and_the_last_ten_nights_are_expected_notes_in_any_year(snap, monkeypatch, year) -> None:
    ramadan = _occasion_span(year, "ramadan", date(year - 1, 12, 1))
    last10 = _occasion_span(year, "ramadan_last_10", date(year - 1, 12, 1))
    # a window that ends 3 days before Ramadan, then one that ends 3 days before the last ten nights
    for end, key, span in ((ramadan.start - timedelta(days=3), "ramadan", ramadan),
                           (last10.start - timedelta(days=3), "ramadan_last_10", last10)):  # fmt: skip
        _with_window(monkeypatch, end)
        res = _result(
            fs.ForecastScreenEngine().run(_ctx(snap, _fc(snap, {"fdx:RUH-01": [1000.0 + 10 * h for h in range(14)]})))
        )
        scope = _scope(res, "fdx:RUH-01")
        tagged = [d for d in scope.days if key in d.tags]
        assert tagged and all(d.occasion_status == "expected" for d in tagged)
        assert tagged[0].date == span.start and all(span.start <= d.date <= span.end for d in tagged)
        notes = [n for n in scope.notes if n.kind == "occasion" and n.params["occasion"] == key]
        assert len(notes) == 1 and notes[0].params["occasion_status"] == "expected"
        assert notes[0].dates == [d.date for d in tagged]
        for lang in ("en", "ar"):  # texts and tag labels exist in both languages, and say it is only expected
            text = i18n.render(notes[0].text_key, notes[0].params, lang)
            assert i18n.render(notes[0].title_key, {}, lang) and i18n.render(f"forecast.tag.{key}", {}, lang)
            assert ("expected" if lang == "en" else "متوقع") in text


def test_a_confirmed_start_says_confirmed_and_eid_is_found(snap, monkeypatch) -> None:
    confirmed_year = 2026  # the committed Saudi moon-sighting announcements cover this Ramadan
    ramadan = _occasion_span(confirmed_year, "ramadan", date(confirmed_year, 12, 31))
    assert ramadan.confirmed
    _with_window(monkeypatch, ramadan.start - timedelta(days=1))  # announced the day before: the engine knows it
    res = _result(fs.ForecastScreenEngine().run(_ctx(snap, _fc(snap, {"fdx:RUH-01": [1000.0] * 14}))))
    note = next(n for n in _scope(res, "fdx:RUH-01").notes if n.kind == "occasion")
    assert note.params["occasion_status"] == "confirmed"
    assert "confirmed" in i18n.render(note.text_key, note.params, "en") and "مؤكد" in i18n.render(
        note.text_key, note.params, "ar"
    )
    eid = _occasion_span(2030, "eid_fitr", date(2029, 12, 1))
    _with_window(monkeypatch, eid.start - timedelta(days=2))
    res = _result(fs.ForecastScreenEngine().run(_ctx(snap, _fc(snap, {"fdx:RUH-01": [1000.0] * 14}))))
    keys = {n.params["occasion"] for n in _scope(res, "fdx:RUH-01").notes if n.kind == "occasion"}
    assert "eid_fitr" in keys


def test_no_occasion_notes_outside_the_window_or_for_countries_without_the_calendar(snap, monkeypatch) -> None:
    ramadan = _occasion_span(2027, "ramadan", date(2026, 12, 1))
    _with_window(monkeypatch, ramadan.start - timedelta(days=60))  # a quiet stretch: nothing falls in 14 days
    res = _result(fs.ForecastScreenEngine().run(_ctx(snap, _fc(snap, {"fdx:RUH-01": [1000.0] * 14}))))
    scope = _scope(res, "fdx:RUH-01")
    in_window = [d for d in scope.days if any(t in occ.OCCASIONS for t in d.tags)]
    assert not [n for n in scope.notes if n.kind == "occasion"] or in_window  # a note only when a day is tagged
    _with_window(monkeypatch, ramadan.start - timedelta(days=3))
    res = _result(fs.ForecastScreenEngine().run(_ctx(snap, _fc(snap, {"sq:DXB-07": [1000.0] * 14}))))
    assert [n for n in _scope(res, "sq:DXB-07").notes if n.kind == "occasion"]  # UAE: Hijri fallback (expected only)
    assert all(d.occasion_status == "expected" for d in _scope(res, "sq:DXB-07").days if d.occasion_status)
    us = occ.occasion_frame(ramadan.start, ramadan.start + timedelta(days=13), "US", date(2026, 12, 1))
    assert not us[list(occ.OCCASIONS)].any().any() and us["weekend"].any()
