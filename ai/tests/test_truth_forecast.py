"""The sales forecast against numbers worked out from the raw rows, on branches in every state a real client has
(docs/plans/AI_FULL_CHECK.md, forecast part). SYNTHETIC: this checks the arithmetic and the rules, not real accuracy.

Every branch sells WEEK (Monday first) times small noise, unless its name says otherwise."""

from __future__ import annotations

import math
from datetime import date

import numpy as np
import pandas as pd
import pytest

from contracts.results import ForecastResult
from engines.forecast.engine import ForecastEngine
from tests.mini_tenant import build, ctx, day, source

WEEK = (100, 110, 120, 130, 170, 160, 90)  # sales by weekday, Monday first
NOISE = 0.10
START, DAYS = "2024-08-05", 126  # a Monday; no Ramadan and no Eid inside or in the 14 days after
LAST = day(START, DAYS - 1)
FRIDAY = 4


def _amounts(branch: str, noise: float = NOISE) -> dict[pd.Timestamp, float]:
    rng = np.random.default_rng(sum(map(ord, branch)))
    days = pd.date_range(START, periods=DAYS)
    return {d: round(10 * WEEK[d.day_of_week] * math.exp(noise * rng.normal() - noise**2 / 2), 2) for d in days}


def _tenant() -> tuple[object, dict[str, dict[pd.Timestamp, float]]]:
    """(snapshot, branch -> day -> what the POS sent)."""
    sent = {b: _amounts(b) for b in ("N1", "N2", "N3", "GAP", "LATE", "CUT", "YOUNG", "NEWBORN", "STOPPED", "NOFRI")}
    sent["EVEN"] = _amounts("EVEN", noise=0.0)
    last = pd.Timestamp(LAST)
    rng = np.random.default_rng(5)
    for k in rng.choice(np.arange(5, DAYS - 5), 12, replace=False):  # 12 days never arrived
        sent["GAP"].pop(pd.Timestamp(START) + pd.Timedelta(days=int(k)))
    sent["CUT"] = {d: v for d, v in sent["LATE"].items() if d <= last - pd.Timedelta(days=5)}
    sent["LATE"] = {d: v if d in sent["CUT"] else round(v * 0.2, 2) for d, v in sent["LATE"].items()}  # part of the day
    for b, n in (("YOUNG", 30), ("NEWBORN", 9)):
        sent[b] = {d: v for d, v in sent[b].items() if d > last - pd.Timedelta(days=n)}
    sent["STOPPED"] = {d: v for d, v in sent["STOPPED"].items() if d <= last - pd.Timedelta(days=30)}
    sent["NOFRI"] = {d: v for d, v in sent["NOFRI"].items() if d.day_of_week != FRIDAY}
    sent["DAYOFF"] = dict(sent["NOFRI"])  # the same branch, but .NET declares its hours and confirms its days
    until = {b: LAST for b in sent} | {b: day(LAST, -5) for b in ("LATE", "CUT")}
    # 12 orders a day: the forecast reads the day's total, the order count only says the shop was open
    rows = {
        b: (lambda d, s=s: [(9 + k, "P", 1, s[d] / 12) for k in range(12)] if d in s else []) for b, s in sent.items()
    }
    snap = build(
        rows, START, DAYS, sources=[source(b, u) for b, u in until.items()], no_hours=("GAP", "STOPPED", "NOFRI")
    )
    return snap, sent


@pytest.fixture(scope="module")
def world():
    snap, sent = _tenant()
    daily = (
        snap.tables["sales-lines"].groupby(["branch_id", "business_date"])["net_amount"].sum()
    )  # as rounded per line
    out = ForecastEngine().run(ctx(snap))
    assert out.status == "completed", out.warnings
    res = ForecastResult.model_validate(out.result)
    truth = {b: {pd.Timestamp(d): float(v) for d, v in g.droplevel(0).items()} for b, g in daily.groupby(level=0)}
    return res, truth, out


def _branch(res, b):
    return next(x for x in res.branches if x.branch_id == b)


def _points(res, b):
    return [p for p in res.points if p.branch_id == b]


def test_a_branch_that_repeats_its_week_is_forecast_exactly(world) -> None:
    res, _, _ = world
    pts = _points(res, "EVEN")
    assert [p.date for p in pts] == [d.date() for d in pd.date_range(day(LAST, 1), periods=14)]
    for p in pts:
        assert p.point == pytest.approx(10 * WEEK[p.date.weekday()], rel=0.01), p


def test_noisy_branches_are_forecast_near_their_true_level(world) -> None:
    """The best possible forecast is the true level itself; ten percent of noise leaves the fitted one within a few
    %."""
    res, _, _ = world
    for b in ("N1", "N2", "N3", "GAP"):
        err = [p.point / (10 * WEEK[p.date.weekday()]) - 1 for p in _points(res, b)]
        assert abs(np.mean(err)) < 0.06 and max(map(abs, err)) < 0.25, (b, np.round(err, 3))


def _naive(known: dict[pd.Timestamp, float], origin: pd.Timestamp, target: pd.Timestamp) -> float:
    """The last value on the same weekday at or before the origin."""
    d = target
    while d > origin or d not in known:
        d -= pd.Timedelta(days=7)
    return known[d]


@pytest.mark.parametrize("branch", ["N1", "N2", "GAP"])
def test_the_published_accuracy_is_the_raw_rows_accuracy(world, branch) -> None:
    """Seasonal naive over the holdout, by hand: three origins a week apart, the last 14 days before the end; WAPE is
    sum |error| / sum |actual|, MASE divides by the usual week-on-week change known at each origin."""
    res, truth, _ = world
    y, last = truth[branch], pd.Timestamp(LAST)
    err, act, scaled, n = 0.0, 0.0, [], 0
    origins = [last - pd.Timedelta(days=k) for k in (28, 21, 14)]
    for o in origins:
        known = {d: v for d, v in y.items() if d <= o}
        steps = [
            abs(v - known[d - pd.Timedelta(days=7)]) for d, v in known.items() if d - pd.Timedelta(days=7) in known
        ]
        for h in range(1, 15):
            t = o + pd.Timedelta(days=h)
            if t not in y:
                continue  # a day that never arrived is not scored: unknown, not zero
            e = abs(y[t] - _naive(known, o, t))
            err, act, n = err + e, act + y[t], n + 1
            scaled.append(e / (sum(steps) / len(steps)))
    got = next(x for x in _branch(res, branch).backtests if x.method == "seasonal_naive")
    assert got.folds_holdout == 3 and sum(h.n for h in got.horizons if h.split == "holdout") == n
    assert got.holdout_wape == pytest.approx(err / act * 100, abs=0.01)
    assert got.holdout_mase == pytest.approx(sum(scaled) / len(scaled), abs=0.001)


def test_what_is_served_beat_the_simple_forecast_on_days_nobody_tuned_on(world) -> None:
    res, _, _ = world
    for b in res.branches:
        if b.selection is None or b.selection.decision not in ("selected", "fallback_baseline"):
            continue
        scores = {x.method: x for x in b.backtests}
        assert b.model == b.selection.served and scores[b.model].holdout_mase < scores["seasonal_naive"].holdout_mase
        ranked = sorted((c.selection_mase, c.method) for c in b.selection.candidates if c.stable)
        assert ranked[0][1] == b.selection.chosen  # chosen on the selection folds only


def test_partial_days_change_nothing(world) -> None:
    """LATE sent a fifth of each of its last 5 days, CUT sent nothing of them: the same forecast, from the same day
    on."""
    res, _, _ = world
    late, cut = _points(res, "LATE"), _points(res, "CUT")
    assert late[0].date == pd.Timestamp(day(LAST, -4)).date()
    assert [(p.date, p.point, p.lower, p.upper) for p in late] == [(p.date, p.point, p.lower, p.upper) for p in cut]


def test_too_little_too_old_or_enough_history(world) -> None:
    res, _, _ = world
    status = {b.branch_id: b.status for b in res.branches}
    assert (status["YOUNG"], status["NEWBORN"], status["STOPPED"]) == ("short_history", "excluded", "excluded")
    for b in ("NEWBORN", "STOPPED"):
        assert _branch(res, b).reasons and not _points(res, b)
    kinds = {x.method: x.model_kind for x in _branch(res, "YOUNG").backtests}
    assert kinds.get(_branch(res, "YOUNG").model, "baseline") == "baseline"
    assert np.mean([p.point for p in _points(res, "YOUNG")]) == pytest.approx(10 * np.mean(WEEK), rel=0.1)


@pytest.mark.parametrize(("branch", "other"), [("NOFRI", "schedule_unknown"), ("DAYOFF", "expected_open")])
def test_a_weekly_day_off_nobody_declared_is_marked(world, branch, other) -> None:
    """The branch has never sold on a Friday: its Fridays may not be shown like any other day, least of all when the
    source confirms that those days really were empty."""
    res, _, out = world
    marks = {p.date.weekday(): p.day_status for p in _points(res, branch)}
    assert marks.pop(FRIDAY) == "suspected_closure" and set(marks.values()) == {other}
    assert _branch(res, branch).checks.possibly_closed_weekdays == [FRIDAY]
    assert any(f"branch {branch}: " in w and "possibly closed" in w for w in out.warnings)


def test_the_80_percent_range_holds_about_80_percent(world) -> None:
    """The sales are made from a known distribution, so the chance that a day falls inside its range is a formula."""
    from statistics import NormalDist

    res, _, _ = world
    chances = []
    for b in ("N1", "N2", "N3"):
        for p in _points(res, b):
            if p.lower is None:
                continue
            assert 0 <= p.lower <= p.point <= p.upper and p.interval_level == 0.8
            z = [
                (math.log(x / (10 * WEEK[p.date.weekday()])) + NOISE**2 / 2) / NOISE if x > 0 else -9
                for x in (p.lower, p.upper)
            ]
            chances.append(NormalDist().cdf(z[1]) - NormalDist().cdf(z[0]))
    assert len(chances) >= 14 and 0.68 <= np.mean(chances) <= 0.92, np.round(chances, 2)


def test_the_result_names_what_it_came_from(world) -> None:
    res, _, out = world
    assert (res.provenance.tenant_id, res.provenance.input_snapshot_id) == ("mini", "mini-mini")
    assert res.provenance.data_window.end == date.fromisoformat(LAST)
    assert _branch(res, "LATE").training_cutoff == date.fromisoformat(day(LAST, -5))
    assert res.production_validated is False and res.validation_label
    assert {p.target for p in res.points} == {"net_sales"} and res.currency == "SAR"
    assert all(math.isfinite(p.point) and p.point >= 0 for p in res.points)


def test_the_future_never_reaches_the_past() -> None:
    """The last 28 days are rewritten to three times their size: every score of the earlier folds stays the same."""
    a = _amounts("N1")
    late = pd.Timestamp(LAST) - pd.Timedelta(days=28)
    b = {d: v * (3 if d > late else 1) for d, v in a.items()}
    scores = []
    for sales in (a, b):
        snap = build({"A": lambda d, s=sales: [(9 + k, "P", 1, s[d] / 12) for k in range(12)]}, START, DAYS)
        res = ForecastResult.model_validate(ForecastEngine().run(ctx(snap)).result)
        scores.append({x.method: (x.selection_wape, x.selection_mase) for x in _branch(res, "A").backtests})
    assert scores[0] == scores[1] and len(scores[0]) >= 5


# Saudi dates as announced (Supreme Court), from public calendars, not from this repo
KNOWN = {
    "ramadan": ["2023-03-23", "2024-03-11", "2025-03-01", "2026-02-18"],
    "eid_al_fitr": ["2023-04-21", "2024-04-10", "2025-03-30", "2026-03-20"],
    "eid_al_adha": ["2023-06-28", "2024-06-16", "2025-06-06", "2026-05-27"],
}


def test_ramadan_and_the_eids_fall_on_their_real_days_in_every_year() -> None:
    from engines.forecast.calendar_features import day_flags
    from engines.forecast.closures import BranchMeta

    flags = day_flags(BranchMeta(country="SA"), pd.Timestamp("2023-01-01"), pd.Timestamp("2026-12-31"))
    for name, firsts in KNOWN.items():
        for first in firsts:
            d = date.fromisoformat(first)
            assert name in flags[d][0], (name, first, flags[d])
            before = flags.get(pd.Timestamp(day(first, -2)).date(), ([], ""))[0]
            assert name not in before, (name, first, "two days early")
