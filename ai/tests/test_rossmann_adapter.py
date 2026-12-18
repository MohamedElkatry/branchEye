"""Rossmann adapter (validation Stage 1): Kaggle files -> BranchEye contracts, without changing the engine.

Every rule of mock_dotnet/rossmann.py is pinned here: one line per open day with sales, closures and missing
days never become 0, closures carry point-in-time declarations, the sample is deterministic and representative,
and the data reaches the engine's own data checks through the normal snapshot path.
The data is Kaggle competition data (not redistributable, git-ignored): without it these tests are skipped,
except the one checking that the mock refuses cleanly."""

from datetime import date, timedelta

import pandas as pd
import pytest

from clients.dotnet_client import DotNetClient
from data.snapshot import build_snapshot
from engines.base import RunContext
from engines.forecast.closures import branch_meta as engine_meta
from engines.forecast.data_checks import branch_frame, classify_days
from engines.forecast.engine import TARGET
from mock_dotnet import rossmann as R

needs_data = pytest.mark.skipif(not R.available(), reason="Rossmann files not in datasets/rossmann (Kaggle)")


@pytest.fixture(scope="module")
def raw():
    return R.load_raw()


@pytest.fixture(scope="module")
def stores(raw):
    return [int(s) for s in R.select_stores(raw).index]


@pytest.fixture(scope="module")
def snap(mock_http, stores):
    return build_snapshot(
        DotNetClient("http://mock", "rossmann-token", page_size=20000, http=mock_http, tenant_id=R.TENANT_ID)
    )


def test_mock_refuses_cleanly_without_the_files(mock_http, monkeypatch, tmp_path):
    monkeypatch.setenv("BE_ROSSMANN_DIR", str(tmp_path))
    r = mock_http.get("/ai/data/capabilities", headers={"Authorization": "Bearer rossmann-token"})
    assert r.status_code == 404 and "Rossmann files not found" in r.json()["detail"]


@needs_data
def test_every_source_field_is_accounted_for(raw):
    documented = [f for f, *_ in R.FIELD_MAP]
    actual = [
        f"{name}.{c}"
        for name, df in (("train", raw.train), ("store", raw.store), ("test", raw.test))
        for c in df.columns
    ]
    assert len(documented) == len(set(documented)) and set(documented) == set(actual)


@needs_data
def test_one_line_per_open_day_and_nothing_else(raw, stores):
    t = raw.train[raw.train["Store"].isin(stores)]
    lines = R.contract_tables(stores)["sales-lines"]
    opened = t[t["Open"] == 1]
    assert len(lines) == len(opened) and lines["line_id"].is_unique
    got = dict(zip(lines["line_id"], lines["net_amount"], strict=True))
    for _, r in opened.sample(200, random_state=0).iterrows():
        assert got[f"ros:{r.Store}:{r.Date:%Y-%m-%d}"] == float(r.Sales)
    zero = pd.Series(lines["net_amount"], dtype=float) == 0  # only the source's open-zero days
    assert zero.sum() == ((opened["Sales"] == 0).sum())
    not_sent = t[t["Open"] == 0]
    keys = set(lines["line_id"])
    assert not any(f"ros:{s}:{d:%Y-%m-%d}" in keys for s, d in zip(not_sent["Store"], not_sent["Date"], strict=True))


@needs_data
def test_closures_are_exactly_the_closed_days_known_on_their_own_day(raw, stores):
    t = raw.train[raw.train["Store"].isin(stores) & (raw.train["Open"] == 0)]
    cl = R.closures(stores)
    assert len(cl) == len(t) and set(cl["kind"]) <= {"weekly", "holiday", "unplanned"}
    assert cl["declared_on"].isna().all()  # past facts: never announced in advance from the data


@needs_data
def test_weekly_closed_days_are_the_fixed_schedule(stores):
    weekly = R.closed_weekdays(stores)
    assert weekly[551] == frozenset({6})  # a typical store: closed every Sunday
    assert weekly[530] == frozenset() and weekly[262] == frozenset()  # these open on Sundays


@needs_data
def test_branch_meta_adds_closures_known_only_when_declared(snap, stores):
    meta = R.branch_meta(engine_meta(snap), stores)
    m = meta["ros:28"]
    assert m.closed_weekdays == frozenset({6}) and m.data_until == date(2015, 7, 31)
    unplanned = R.closures([28])
    day = unplanned.loc[unplanned["kind"] == "unplanned", "date"].iloc[0]
    assert m.is_declared_closed(day, as_of=day) and not m.is_declared_closed(day, as_of=day - timedelta(days=1))
    assert not any(c.day.weekday() == 6 for c in m.closures if 6 in m.closed_weekdays)  # not repeated


@needs_data
def test_sample_is_deterministic_and_representative(raw):
    a, b = R.select_stores(raw), R.select_stores(raw)
    assert a.index.tolist() == b.index.tolist() and 10 <= len(a) <= 20
    assert set(a["StoreType"]) == {"a", "b", "c", "d"}
    assert (a["rows"] < 942).sum() == 2 and (a["sunday_open_days"] > 0).any() and (a["open_zero_sales"] > 0).any()


@needs_data
def test_snapshot_passes_the_quality_gate(snap, stores):
    assert snap.quality.passed and snap.tenant_id == R.TENANT_ID
    assert snap.window == (date(2013, 1, 1), date(2015, 7, 31))
    assert set(snap.tables["branches"]["branch_id"]) == {f"ros:{s}" for s in stores}
    assert snap.capabilities.data_origin == "demo"


@needs_data
def test_the_engine_data_checks_see_closures_only_with_the_adapter_meta(snap, stores):
    """Through the snapshot alone, a closed Sunday is "missing"; with the adapter's BranchMeta it is "closed".
    The 2014 gap stays "missing" either way (never a 0); an open day with 0 sales is its own class."""
    ctx = RunContext("r", snap, {})
    base = engine_meta(snap)
    meta = R.branch_meta(base, stores)
    sunday = pd.Timestamp("2015-07-26")
    for bid, gap_day in (("ros:41", pd.Timestamp("2014-09-01")), ("ros:551", None)):
        frame = branch_frame(ctx.marts.branch_daily, ctx.marts.sales, bid, TARGET, base[bid])
        plain = classify_days(frame, snap.window[1], base[bid])
        full = classify_days(frame, snap.window[1], meta[bid])
        assert plain[sunday] == "missing" and full[sunday] == "closed"
        if gap_day is not None:
            assert plain[gap_day] == full[gap_day] == "missing"
    frame = branch_frame(ctx.marts.branch_daily, ctx.marts.sales, "ros:28", TARGET, base["ros:28"])
    full = classify_days(frame, snap.window[1], meta["ros:28"])
    zero_days = R.load_raw().train.query("Store == 28 and Open == 1 and Sales == 0")["Date"]
    assert (full[zero_days] == "zero_net_activity").all()  # kept apart from missing days
