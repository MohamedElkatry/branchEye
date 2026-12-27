"""Pre-launch 3, phase B: BE_FORECAST_CALENDAR is the one gate for every model's calendar inputs.

Until 0.15.1 the pooled LightGBM took the Ramadan, last-ten-nights, Eid and payday dummies whatever the flag said
(`features_for(..., force=True)`, calendar_features.py and pooled.py:353 at de91b2a). Now, with the flag off, moving
Ramadan and Eid changes no forecast value of any model: per-branch or pooled, serial or in the parallel workers. The
points still say which days are Ramadan and Eid (calendar_events / calendar_status, C-027). With the flag on, the
same move does change the models that take the calendar, which shows the tests can see it.

The dates are moved by Saudi moon-sighting announcements in a config file (BE_CALENDAR_OVERRIDES, C-028): each Hijri
month start one day from Umm al-Qura. That is a real way the dates change, and the spawned workers read it too.
SYNTHETIC data (eval/runtime_scale) with a planted Ramadan and Eid effect: mechanics, not accuracy.
"""

from __future__ import annotations

from datetime import timedelta

import numpy as np
import pandas as pd
import pytest

from data import calendar as cal
from engines.forecast import calendar_features as cf
from engines.forecast import parallel

pytest.importorskip("statsmodels")
pytest.importorskip("lightgbm")
pytestmark = pytest.mark.timeout(900)

END = "2026-03-15"  # the history holds most of Ramadan 1447; the 14 forecast days its end and Eid al-Fitr
DAYS = 130  # back to Nov 2025 (a short window keeps the pooled backtests fast)
PER_BRANCH = ("naive", "seasonal_naive", "auto_ets", "theta")  # ETS and Theta take the calendar when it is on
POOLED = "pooled_lightgbm"


def _moved_rows() -> str:
    """Ramadan 1447 two days later, Eid al-Fitr one day later than Umm al-Qura, each announced the evening before
    (Riyadh), later than the bundled table's own announcements, so they win."""
    rows = []
    for event, year, month, days in (
        ("ramadan", 1447, cal.RAMADAN, +2),  # announced before END: in the history and at every origin after it
        ("shawwal", 1447, cal.SHAWWAL, +1),  # Eid: announced after END, so known to the served forecast only
    ):
        start = cal.umm_al_qura_month_start(year, month) + timedelta(days=days)
        announced = start - timedelta(days=1)
        rows.append(f"{event},{year},{start},{announced}T20:00:00+03:00,test: moved one day")
    return ",".join(cal.OVERRIDE_COLUMNS) + "\n" + "\n".join(rows) + "\n"


def _snapshot(branches: int):
    """Saudi branches whose sales drop in Ramadan and jump on both Eids (Umm al-Qura dates), so a model that takes
    the calendar has something to learn from it."""
    from contracts.data import Branch, Capabilities, Product
    from data.quality import QualityReport
    from data.snapshot import Snapshot
    from eval.runtime_scale import sales_lines

    lines = sales_lines(branches, DAYS, end=END)
    day = pd.to_datetime(lines["business_date"]).dt.date
    factor = np.ones(len(lines))
    ramadan, eid = cal.umm_al_qura_month_start(1447, cal.RAMADAN), cal.umm_al_qura_month_start(1447, cal.SHAWWAL)
    factor[((day >= ramadan) & (day < eid)).to_numpy()] = 0.55
    factor[((day >= eid) & (day < eid + timedelta(days=3))).to_numpy()] = 1.8
    lines = lines.assign(unit_price=lines["unit_price"] * factor, net_amount=lines["net_amount"] * factor)
    ids = sorted(lines["branch_id"].unique())
    tables = {
        "sales-lines": lines,
        "products": pd.DataFrame([Product(product_id="p1", name="all", category="all", list_price=1.0).model_dump()]),
        "branches": pd.DataFrame([Branch(branch_id=b, name=b, country="SA").model_dump() for b in ids]),
    }
    caps = Capabilities(tenant_id="t-calendar-gate", available=["sales"], data_origin="synthetic")
    return Snapshot("s-calendar-gate", caps, tables, QualityReport())


@pytest.fixture(scope="module")
def snapshots():
    return {n: _snapshot(n) for n in (2, 3)}


def _run(snapshot, monkeypatch, tmp_path, *, calendar: bool, moved: bool, pooled: bool, workers: int = 1):
    from engines.base import RunContext
    from engines.forecast.engine import ForecastEngine
    from engines.forecast.models import CANDIDATES

    monkeypatch.setattr(cf, "CALENDAR", calendar)  # the workers get it with the module switches (parallel.py)
    if moved:
        path = tmp_path / "moved.csv"
        path.write_text(_moved_rows())
        monkeypatch.setenv(cal.CONFIG_OVERRIDES_ENV, str(path))  # the workers inherit the environment
    else:
        monkeypatch.delenv(cal.CONFIG_OVERRIDES_ENV, raising=False)
    monkeypatch.setattr(parallel, "WORKERS", workers)
    monkeypatch.setattr(parallel, "MIN_BRANCHES", 2)
    parallel.last_run.clear()
    engine = ForecastEngine()
    engine.use_pool, engine.use_foundation = pooled, False
    engine.evaluated_models = tuple(CANDIDATES[n] for n in PER_BRANCH)
    out = engine.run(RunContext(run_id="r", snapshot=snapshot, outputs={}))
    if workers > 1:
        assert parallel.last_run.get("workers") == workers  # really in the workers
    return out.result


CONTEXT = ("calendar_events", "calendar_status")  # C-027: shown whatever the flag says, so they follow the move


def _values(result) -> list[dict]:
    """Every forecast value: each point with all its fields (point, interval, model, day status...) but the
    calendar context."""
    return [{k: v for k, v in p.items() if k not in CONTEXT} for p in result["points"]]


def _backtest(result, model: str) -> list:
    """A model's backtest record per branch: its errors on the folds (the calendar reaches them when it is on)."""
    return [[bt for bt in b["backtests"] if bt["method"] == model] for b in result["branches"]]


def _events(result) -> list:
    return [(p["date"], p["calendar_events"], p["calendar_status"]) for p in result["points"]]


def test_the_announcements_really_move_ramadan_and_eid(monkeypatch, tmp_path) -> None:
    from engines.forecast.closures import BranchMeta

    span = pd.Timestamp("2026-02-01"), pd.Timestamp(END) + pd.Timedelta(days=14)
    eid = cal.umm_al_qura_month_start(1447, cal.SHAWWAL)
    before = cf.day_flags(BranchMeta(country="SA"), *span)
    path = tmp_path / "moved.csv"
    path.write_text(_moved_rows())
    monkeypatch.setenv(cal.CONFIG_OVERRIDES_ENV, str(path))
    after = cf.day_flags(BranchMeta(country="SA"), *span)
    ramadan = cal.umm_al_qura_month_start(1447, cal.RAMADAN)
    assert ramadan in before and ramadan not in after  # Ramadan 1447 starts two days later
    assert before[eid][0] == ["eid_al_fitr"] and after[eid + timedelta(days=1)][0] == ["eid_al_fitr"]  # Eid a day later
    assert "eid_al_fitr" not in after.get(eid, ([], None))[0]


# ---------------------------------------------------------------- the flag OFF: no model sees the move
@pytest.mark.parametrize("pooled", [False, True], ids=["per_branch", "pooled"])
def test_with_the_flag_off_moving_ramadan_and_eid_changes_no_forecast_value(
    snapshots, monkeypatch, tmp_path, pooled
) -> None:
    usual = _run(snapshots[2], monkeypatch, tmp_path, calendar=False, moved=False, pooled=pooled)
    moved = _run(snapshots[2], monkeypatch, tmp_path, calendar=False, moved=True, pooled=pooled)
    assert _values(moved) == _values(usual)  # every point, interval and served model
    assert moved["branches"] == usual["branches"]  # every backtest, selection and interval report too
    assert _events(moved) != _events(usual)  # while the points still say where Ramadan is now (C-027)
    if pooled:
        assert any(_backtest(usual, POOLED))  # the pooled model was really backtested here


def test_with_the_flag_off_the_pooled_model_in_the_workers_ignores_the_move(snapshots, monkeypatch, tmp_path) -> None:
    """The pooled fits run in spawned workers (prefit): the flag reaches them with the module switches, the moved
    dates with the environment; at de91b2a the dummies were built there whatever the flag said."""
    usual = _run(snapshots[3], monkeypatch, tmp_path, calendar=False, moved=False, pooled=True, workers=2)
    moved = _run(snapshots[3], monkeypatch, tmp_path, calendar=False, moved=True, pooled=True, workers=2)
    assert _values(moved) == _values(usual) and moved["branches"] == usual["branches"]
    assert any(_backtest(usual, POOLED))


def test_with_the_flag_off_the_pooled_design_has_no_calendar_values(snapshots, monkeypatch) -> None:
    """The event columns stay (so a branch without a calendar is forecast exactly as before) but are NaN, as for a
    branch whose calendar is unknown; with the flag on they hold the dummies."""
    from data.marts import Marts
    from engines.forecast.closures import branch_meta
    from engines.forecast.data_checks import branch_frame
    from engines.forecast.pooled import PooledLightGBM

    snap = snapshots[2]
    marts, metas = Marts(snap), branch_meta(snap)
    frames = {b: branch_frame(marts.branch_daily, marts.sales, b, "net_sales", metas[b]) for b in metas}
    origin = pd.Timestamp(END)
    first = sorted(frames)[0]
    n_events = len(cf.EVENT_COLUMNS)

    def event_block(calendar: bool) -> np.ndarray:
        monkeypatch.setattr(cf, "CALENDAR", calendar)
        d = PooledLightGBM(frames, metas)._design(frames[first], metas[first], origin)
        assert d is not None
        return d.plain_features[:, 1 : 1 + n_events]  # weekday, then the event columns

    assert np.isnan(event_block(False)).all()
    on = event_block(True)
    assert not np.isnan(on).any() and on.sum() > 0  # Ramadan, Eid and payday days are marked


# ---------------------------------------------------------------- the flag ON: the same move is seen
@pytest.mark.parametrize("model", ["auto_ets", "theta", POOLED])
def test_with_the_flag_on_the_same_move_reaches_the_calendar_models(snapshots, monkeypatch, tmp_path, model) -> None:
    pooled = model == POOLED
    usual = _run(snapshots[2], monkeypatch, tmp_path, calendar=True, moved=False, pooled=pooled)
    moved = _run(snapshots[2], monkeypatch, tmp_path, calendar=True, moved=True, pooled=pooled)
    assert any(_backtest(usual, model)) and _backtest(moved, model) != _backtest(usual, model)  # backtested, moved


def test_baselines_never_see_the_calendar(snapshots, monkeypatch, tmp_path) -> None:
    usual = _run(snapshots[2], monkeypatch, tmp_path, calendar=True, moved=False, pooled=False)
    moved = _run(snapshots[2], monkeypatch, tmp_path, calendar=True, moved=True, pooled=False)
    for model in ("naive", "seasonal_naive"):
        assert _backtest(moved, model) == _backtest(usual, model)
