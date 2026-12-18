"""Rossmann Stage 2 (eval/forecast_rossmann.py): the point-in-time rules, the scoring, and the freeze.

Point in time: every adapter function at `as_of` must give the same answer when every row after `as_of` is
removed, i.e. it never read one. Scoring: WAPE / MASE / bias and the actual classes by hand. Freeze: a changed
engine refuses to run. Skipped without the Kaggle files (git-ignored), except pure-function tests."""

import json
from datetime import date

import numpy as np
import pandas as pd
import pytest

from eval import forecast_rossmann as E
from mock_dotnet import rossmann as R

needs_data = pytest.mark.skipif(not R.available(), reason="Rossmann files not in datasets/rossmann (Kaggle)")
A = date(2015, 6, 19)


@pytest.fixture(scope="module")
def raw():
    return R.load_raw()


@pytest.fixture
def truncated(raw, monkeypatch):
    """The adapter can only see rows up to A: if a function still gives the same answer, it never read past A."""
    cut = R.Raw(raw.train[raw.train["Date"] <= pd.Timestamp(A)].copy(), raw.store, None)
    monkeypatch.setattr(R, "load_raw", lambda: cut)
    return cut


# ---------------------------------------------------------------- point in time
@needs_data
def test_the_sample_uses_only_data_up_to_the_sample_date(raw, truncated):
    assert R.select_stores(raw, A).index.tolist() == R.select_stores(truncated, A).index.tolist()


@needs_data
def test_schedules_closures_and_lines_use_only_data_up_to_the_origin(raw, monkeypatch):
    stores = [28, 41, 262, 530, 574]
    full = (
        R.closed_weekdays(stores, A),
        R.closures(stores, A),
        R.contract_tables(stores, A)["sales-lines"],
        R.open_zero_days(stores, A),
    )
    cut = R.Raw(raw.train[raw.train["Date"] <= pd.Timestamp(A)].copy(), raw.store, None)
    monkeypatch.setattr(R, "load_raw", lambda: cut)
    again = (
        R.closed_weekdays(stores, A),
        R.closures(stores, A),
        R.contract_tables(stores, A)["sales-lines"],
        R.open_zero_days(stores, A),
    )
    assert full[0] == again[0]
    for a, b in zip(full[1:], again[1:], strict=True):
        pd.testing.assert_frame_equal(a, b)
    assert pd.to_datetime(full[2]["business_date"]).max() <= pd.Timestamp(A)


@needs_data
def test_a_weekly_schedule_needs_every_occurrence_closed_and_enough_weeks():
    early = R.closed_weekdays([551, 530], date(2013, 2, 10))  # 6 Sundays so far: not yet a schedule
    later = R.closed_weekdays([551, 530], date(2013, 3, 10))  # 10 Sundays, all closed: a schedule
    assert early[551] == frozenset() and later[551] == frozenset({6})
    assert later[530] == frozenset() or 6 not in R.closed_weekdays([530], A)[530]  # opens on some Sundays


@needs_data
def test_branch_meta_at_an_origin_holds_no_later_closure():
    meta = R.branch_meta({}, [28, 925], A)
    for m in meta.values():
        assert all(c.day <= A for c in m.closures)


@needs_data
def test_open_zero_days_are_kept_apart_from_missing():
    z = R.open_zero_days([28], A)
    lines = R.contract_tables([28], A)["sales-lines"]
    zero_lines = lines[pd.Series(lines["net_amount"], dtype=float) == 0]
    assert len(z) == 3 and set(zero_lines["business_date"]) == {d.strftime("%Y-%m-%d") for d in z["Date"]}


@needs_data
def test_the_mock_serves_only_rows_up_to_the_origin(mock_http, monkeypatch):
    from clients.dotnet_client import DotNetClient
    from data.snapshot import build_snapshot

    monkeypatch.setenv(R.AS_OF_ENV, "2015-06-19")
    monkeypatch.setenv(R.SAMPLE_ENV, "28,41,262")
    snap = build_snapshot(
        DotNetClient("http://mock", "rossmann-token", page_size=20000, http=mock_http, tenant_id=R.TENANT_ID)
    )
    assert snap.quality.passed and snap.window[1] == A
    assert str(snap.capabilities.sources[0].data_until) == "2015-06-19"


# ---------------------------------------------------------------- scoring
def test_metrics_by_hand():
    d = pd.DataFrame(
        {
            "forecast": [110.0, 90.0, 50.0],
            "actual": [100.0, 100.0, 0.0],
            "scale": [10.0, 20.0, 5.0],
            "actual_class": ["scored", "scored", "open_zero"],
        }
    )
    m = E.metrics(d)
    assert m["n"] == 2 and m["wape"] == pytest.approx(10.0) and m["bias"] == pytest.approx(0.0)
    assert m["mase"] == pytest.approx((10 / 10 + 10 / 20) / 2)
    assert np.isnan(E.metrics(d.iloc[2:])["wape"])


@needs_data
def test_actual_classes():
    rows = pd.DataFrame(
        {
            "store": [28, 28, 41, 551, 551],
            "date": [date(2014, 8, 1), date(2013, 1, 17), date(2014, 9, 1), date(2015, 7, 26), date(2015, 8, 1)],
            "forecast": 1.0,
        }
    )
    zero_day = R.open_zero_days([28])["Date"].iloc[0].date()
    rows.loc[1, "date"] = zero_day
    got = E.attach_actuals(rows, "2015-07-31")["actual_class"].tolist()
    assert got == ["scored", "open_zero", "missing", "closed", "after_end"]


# ---------------------------------------------------------------- one run and the freeze
@needs_data
def test_one_store_at_a_pre_test_origin_matches_the_engine(monkeypatch):
    from engines.forecast.engine import ForecastEngine
    from engines.forecast.models import SEASONAL_NAIVE, WEEKDAY_MEAN_4W

    monkeypatch.setattr(ForecastEngine, "evaluated_models", (SEASONAL_NAIVE, WEEKDAY_MEAN_4W))
    monkeypatch.setenv(R.AS_OF_ENV, "")
    monkeypatch.setenv(R.SAMPLE_ENV, "")
    E._snapshot.cache_clear()
    out = E.evaluate_one("2015-05-29", 574, (574, 28))  # raises if the replica differs from the engine
    rows = pd.DataFrame(out["rows"])
    served = rows[rows["model"] == "engine_served"]
    assert len(served) == 14 and (served["date"] > date(2015, 5, 29)).all()
    assert set(rows["model"]) >= {"seasonal_naive", "naive", "auto_ets", "theta", "engine_served"}
    b = out["branch"]
    assert b["best_baseline"] in {"seasonal_naive", "weekday_mean_4w"} and b["shared_selection_folds"] > 0
    E._snapshot.cache_clear()


@needs_data
def test_the_freeze_refuses_a_changed_engine(tmp_path, monkeypatch):
    from engines.forecast.engine import ForecastEngine

    monkeypatch.setattr(E, "CONFIG_PATH", tmp_path / "config.json")
    monkeypatch.setattr(E, "OUT", tmp_path / "out")
    E.freeze()
    with pytest.raises(SystemExit, match="already exists"):
        E.freeze()
    assert E.verify()["engine"]["version"] == ForecastEngine.version
    monkeypatch.setattr(ForecastEngine, "version", "9.9.9")
    with pytest.raises(SystemExit, match="changed"):
        E.verify()
    cfg = json.loads((tmp_path / "config.json").read_text())
    assert cfg["experiment"]["origins"][0] == "2015-06-19" and len(cfg["sample"]) == 15
