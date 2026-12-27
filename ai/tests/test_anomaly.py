"""Anomaly engine (M3 insights): unusual sales days. Planted spikes and drops in a 26-week version of the multi-POS
mock (SYNTHETIC: these check the mechanics and report precision / recall on planted events, never product
accuracy)."""

from __future__ import annotations

from datetime import date

from dataclasses import replace

import pandas as pd
import pytest

from contracts.data import Capabilities
from data.quality import run_quality
from data.snapshot import Snapshot
from engines.anomaly import engine as anomaly
from engines.base import RunContext
from mock_dotnet import multi_pos

WEEKS = 26
# (branch, first day, days, factor): spikes and drops inside the reported window (the last LOOKBACK_DAYS)
PLANTED = [
    ("fdx:RUH-01", "2024-07-10", 1, 2.2),
    ("fdx:RUH-01", "2024-08-01", 2, 0.35),
    ("fdx:RUH-01", "2024-08-20", 1, 0.4),
    ("fdx:JED-02", "2024-07-05", 1, 0.3),
    ("fdx:JED-02", "2024-07-24", 1, 2.5),
    ("fdx:JED-02", "2024-08-15", 3, 1.9),
    ("sq:DXB-07", "2024-07-15", 1, 0.3),
    ("sq:DXB-07", "2024-08-07", 1, 2.4),
]


def _snapshot(planted=PLANTED, drop_days=()) -> Snapshot:
    days = WEEKS * 7
    tables = {k: (v.copy() if v is not None else v) for k, v in multi_pos.load_tables(days).items()}
    s = tables["sales-lines"]
    d = pd.to_datetime(s["business_date"])
    for branch, first, n, factor in planted:
        hit = (s["branch_id"] == branch) & d.between(
            pd.Timestamp(first), pd.Timestamp(first) + pd.Timedelta(days=n - 1)
        )
        s.loc[hit, "qty"] = s.loc[hit, "qty"] * factor  # qty and amount together: each line stays consistent
        s.loc[hit, "net_amount"] = (s.loc[hit, "qty"] * s.loc[hit, "unit_price"]).round(2)
    for branch, day in drop_days:  # a day with no sales at all: missing, never a drop
        s = s[~((s["branch_id"] == branch) & (s["business_date"] == day))]
    tables["sales-lines"] = s
    caps = Capabilities(**multi_pos.capabilities(days))
    return Snapshot(snapshot_id="t", capabilities=caps, tables=tables, quality=run_quality(tables, caps))


def _run(snap: Snapshot, reader=None):
    return anomaly.AnomalyEngine().run(RunContext(run_id="r", snapshot=snap, outputs={}, results_reader=reader))


@pytest.fixture(scope="module")
def multi_snapshot() -> Snapshot:
    """The multi-POS mock as served: 28 days."""
    tables = multi_pos.load_tables()
    caps = Capabilities(**multi_pos.capabilities())
    return Snapshot(snapshot_id="m", capabilities=caps, tables=tables, quality=run_quality(tables, caps))


@pytest.fixture(scope="module")
def planted_run():
    return _run(_snapshot())


def _events(signals):
    return [(s.scope.branch_id, s.period.start, s.period.end, s.details["direction"]) for s in signals]


def _matches(planted, sig) -> bool:
    branch, first, n, factor = planted
    start = date.fromisoformat(first)
    end = (pd.Timestamp(first) + pd.Timedelta(days=n - 1)).date()
    direction = "spike" if factor > 1 else "drop"
    return sig[0] == branch and sig[1] <= end and start <= sig[2] and sig[3] == direction


def test_planted_unusual_days_are_found_with_few_false_alarms(planted_run) -> None:
    out = planted_run
    assert out.status == "completed" and out.result is None  # signals only: no new .NET result shape
    sigs = _events(out.signals)
    found = [p for p in PLANTED if any(_matches(p, s) for s in sigs)]
    true = [s for s in sigs if any(_matches(p, s) for p in PLANTED)]
    recall, precision = len(found) / len(PLANTED), len(true) / max(len(sigs), 1)
    print(f"\nSYNTHETIC planted events: recall {recall:.2f} ({len(found)}/{len(PLANTED)}), "
          f"precision {precision:.2f} ({len(true)}/{len(sigs)})")  # fmt: skip
    assert recall >= 0.9 and precision >= 0.8, (found, sigs)


def test_one_signal_per_event(planted_run) -> None:
    sigs = [s for s in planted_run.signals if any(_matches(p, _events([s])[0]) for p in PLANTED if p[2] > 1)]
    by_event = {}
    for p in [p for p in PLANTED if p[2] > 1]:
        by_event[p] = [s for s in sigs if _matches(p, _events([s])[0])]
    assert all(len(v) == 1 for v in by_event.values()), by_event
    three = by_event[("fdx:JED-02", "2024-08-15", 3, 1.9)][0]
    assert (three.period.end - three.period.start).days == 2 and three.details["days"] == 3


def test_a_signal_carries_the_numbers_behind_it(planted_run) -> None:
    s = planted_run.signals[0]
    assert s.type == "unusual_day" and s.engine == "anomaly" and s.metric == "net_sales"
    assert s.observed is not None and s.expected is not None and s.expected > 0
    assert s.details["basis"] == "same_weekday_median" and abs(s.details["peak_z"]) >= anomaly.Z_FLAG
    assert s.severity in ("medium", "high")


def test_a_missing_day_is_never_flagged() -> None:
    out = _run(_snapshot(planted=[], drop_days=[("fdx:RUH-01", "2024-08-05")]))
    assert not any(s.scope.branch_id == "fdx:RUH-01" and s.period.start <= date(2024, 8, 5) <= s.period.end
                   for s in out.signals)  # fmt: skip


def test_a_declared_closed_day_is_never_flagged(monkeypatch) -> None:
    from engines.forecast.closures import BranchMeta

    real = anomaly.branch_meta

    def closed_mondays(snapshot):
        metas = real(snapshot)
        return {b: BranchMeta(closed_weekdays=frozenset({0})) for b in metas} | {
            "fdx:RUH-01": BranchMeta(closed_weekdays=frozenset({0}))
        }

    monkeypatch.setattr(anomaly, "branch_meta", closed_mondays)
    out = _run(_snapshot(planted=[("fdx:RUH-01", "2024-08-05", 1, 0.2)]))  # a Monday
    assert not any(s.period.start <= date(2024, 8, 5) <= s.period.end and s.scope.branch_id == "fdx:RUH-01"
                   for s in out.signals)  # fmt: skip


def test_too_little_history_gives_no_signals(multi_snapshot) -> None:
    out = _run(multi_snapshot)  # the mock's 28 days: under the minimum history
    assert out.status == "completed" and out.signals == []


def test_the_served_forecast_is_the_expected_value_when_published() -> None:
    snap = _snapshot(planted=[("fdx:JED-02", "2024-08-07", 1, 2.5)])
    from data.marts import Marts

    daily = Marts(snap).branch_daily
    jed = daily[(daily["branch_id"] == "fdx:JED-02") & (daily["business_date"] >= "2024-07-01")]
    truth = jed.set_index("business_date")["net_sales"]
    truth.loc[pd.Timestamp("2024-08-07")] /= 2.5  # the forecast knew the normal level, not the spike
    import numpy as np

    truth = truth * (1 + 0.05 * np.sin(np.arange(len(truth))))  # a forecast has errors (else the MAD is 0)

    class Reader:
        def published_results(self, kind, **filters):
            assert kind == "forecasts"
            return [
                {
                    "run": {"run_id": "f1", "created_at": "2024-06-30T00:00:00Z"},
                    "target": "net_sales",
                    "branches": [{"branch_id": "fdx:JED-02", "training_cutoff": "2024-06-30"}],
                    "points": [
                        {"branch_id": "fdx:JED-02", "date": d.date().isoformat(), "point": float(v)}
                        for d, v in truth.items()
                    ],
                }
            ]

    out = _run(snap, Reader())
    hit = [s for s in out.signals if s.scope.branch_id == "fdx:JED-02" and s.period.start == date(2024, 8, 7)]
    assert hit and hit[0].details["basis"] == "forecast" and hit[0].details["direction"] == "spike"


def test_the_switch_turns_the_engine_off(monkeypatch, multi_snapshot) -> None:
    monkeypatch.setattr(anomaly, "ENABLED", False)
    out = _run(multi_snapshot)
    assert out.status == "skipped" and "BE_INSIGHTS_ANOMALY" in out.warnings[0]


def test_a_spike_on_eid_is_a_calendar_day_not_an_unusual_day() -> None:
    """Eid al-Adha 1445 (eve 15 Jun 2024, day 1 on 16 Jun): a planted Eid spike is expected trade, not news.
    Point in time: the calendar is built with the overrides known at the snapshot's end."""
    out = _run(_snapshot(planted=[("fdx:JED-02", "2024-06-16", 2, 2.5), ("sq:DXB-07", "2024-06-15", 1, 2.5)]))
    on_eid = [s for s in out.signals if s.period.start <= date(2024, 6, 22) and s.period.end >= date(2024, 6, 15)]
    assert on_eid == [], [(s.scope.branch_id, s.period) for s in on_eid]
    assert out.result is None


@pytest.mark.parametrize(
    ("country", "day", "skipped"),
    [
        ("SA", date(2024, 9, 23), True),  # National Day
        ("SA", date(2024, 2, 22), True),  # Founding Day
        ("AE", date(2024, 9, 23), False),  # not the UAE's national day
        ("SA", date(2024, 3, 11), True),  # 1 Ramadan 1445
        ("SA", date(2024, 4, 9), True),  # the eve of Eid al-Fitr
        ("SA", date(2024, 4, 16), True),  # Eid al-Fitr day 7
        ("SA", date(2024, 4, 18), False),  # after the Eid window
        ("SA", date(2024, 3, 20), False),  # an ordinary Ramadan day: reported as usual
    ],
)
def test_calendar_days_are_left_out(country, day, skipped) -> None:
    days = anomaly.calendar_days(date(2024, 1, 1), date(2024, 12, 31), country, (), date(2024, 12, 31))
    assert (pd.Timestamp(day) in days) is skipped


def test_a_declared_public_holiday_is_left_out() -> None:
    days = anomaly.calendar_days(date(2024, 1, 1), date(2024, 1, 31), None, (date(2024, 1, 7),), date(2024, 1, 31))
    assert pd.Timestamp("2024-01-07") in days


def test_a_tiny_branch_gets_no_sales_signal_and_the_alerts_say_unchecked() -> None:
    """P2-1: under MIN_DAILY_ORDERS orders on a median day, a drop or spike is noise: no signal, never "all clear"."""
    snap = _snapshot()
    big = [s.scope.branch_id for s in _run(snap).signals]
    lines = snap.tables["sales-lines"]
    tiny = lines[lines["branch_id"] == "fdx:RUH-01"]
    keep = tiny.groupby("business_date")["order_id"].transform(
        lambda x: x.map({o: i for i, o in enumerate(x.unique())})
    )
    tables = {**snap.tables, "sales-lines": pd.concat([lines[lines["branch_id"] != "fdx:RUH-01"], tiny[keep < 3]])}
    small = replace(snap, tables=tables, quality=run_quality(tables, snap.capabilities))
    out = _run(small)
    assert "fdx:RUH-01" not in [s.scope.branch_id for s in out.signals]
    assert any("fdx:RUH-01" in w and "orders" in w for w in out.warnings)
    assert big is not None
    from engines.alerts import engine as al

    ctx = RunContext(run_id="r", snapshot=small, outputs={"anomaly": out})
    checks = al.AlertsEngine()._checks(ctx, al.Thresholds(pd.DataFrame()))
    assert checks[("fdx:RUH-01", "sales_drop")] == "insufficient_data"
