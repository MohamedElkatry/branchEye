"""Ramadan and Eid in the forecast, for any year (pre-launch 2, Part 2): the day flags of C-027 and moon-sighting
overrides from config. Hijri dates come from Umm al-Qura (hijridate) and announced overrides, never a fixed year."""

from __future__ import annotations

from datetime import date

import pandas as pd
import pytest

from data import calendar as cal
from engines.forecast import calendar_features as cf
from engines.forecast.closures import BranchMeta

HEADER = "event,hijri_year,month_start,announced_at,source\n"


def _shawwal_one(hijri_year: int) -> date:
    return cal.umm_al_qura_month_start(hijri_year, cal.SHAWWAL)


# ---------------------------------------------------------------- C-027: Eid and the last ten nights are flagged
@pytest.mark.parametrize("hijri_year", [1448, 1455, 1470])  # 2027, 2033 (Ramadan in January), 2048
def test_eid_and_the_last_ten_nights_are_flagged_in_any_year(hijri_year):
    eid = _shawwal_one(hijri_year)
    meta = BranchMeta(country="SA")
    flags = cf.day_flags(meta, pd.Timestamp(eid) - pd.Timedelta(days=12), pd.Timestamp(eid) + pd.Timedelta(days=9))
    day = lambda k: flags.get(eid + pd.Timedelta(days=k).to_pytimedelta(), ([], None))[0]  # noqa: E731
    assert day(-11) == ["ramadan"]  # Ramadan 19 or 20
    assert day(-2) == ["ramadan", "last_10_nights"]
    assert day(-1) == ["ramadan", "last_10_nights", "eid_al_fitr_eve"]  # the last night of Ramadan is Eid's eve
    assert day(0) == day(6) == ["eid_al_fitr"]  # Eid days 1 and 7
    assert day(7) == []  # day 8: back to normal
    assert {s for _, s in flags.values()} == {"expected"}  # Umm al-Qura, nothing announced for that year


def test_arafah_and_eid_al_adha_are_flagged():
    adha = cal.umm_al_qura_month_start(1449, cal.DHU_AL_HIJJAH) + pd.Timedelta(days=9).to_pytimedelta()
    flags = cf.day_flags(BranchMeta(country="AE"), pd.Timestamp(adha) - pd.Timedelta(days=1), pd.Timestamp(adha))
    assert flags[adha - pd.Timedelta(days=1).to_pytimedelta()][0] == ["eid_al_adha_eve"]
    assert flags[adha][0] == ["eid_al_adha"]


def test_no_flags_outside_hijri_countries_or_without_a_country():
    span = pd.Timestamp("2027-03-01"), pd.Timestamp("2027-03-20")
    assert cf.day_flags(BranchMeta(country="US"), *span) == {}
    assert cf.day_flags(BranchMeta(), *span) == {}


def test_an_announced_saudi_sighting_confirms_and_moves_the_days_for_saudi_branches_only(tmp_path, monkeypatch):
    """Expected vs confirmed: Umm al-Qura is expected; an announcement fixes the month start. The last ten nights and
    the Eid al-Fitr eve are confirmed only once 1 Shawwal is announced."""
    eid = _shawwal_one(1448)
    later = eid + pd.Timedelta(days=1).to_pytimedelta()  # crescent not sighted: Ramadan has 30 days
    path = tmp_path / "sa_overrides.csv"
    path.write_text(HEADER + f"shawwal,1448,{later},{eid}T19:30:00+03:00,test announcement\n")
    monkeypatch.setattr(cal, "OVERRIDES", path)
    span = pd.Timestamp(eid) - pd.Timedelta(days=3), pd.Timestamp(later) + pd.Timedelta(days=1)
    sa, eg = cf.day_flags(BranchMeta(country="SA"), *span), cf.day_flags(BranchMeta(country="EG"), *span)
    assert sa[eid] == (["ramadan", "last_10_nights", "eid_al_fitr_eve"], "confirmed")  # moved one day
    assert sa[later] == (["eid_al_fitr"], "confirmed")
    assert eg[eid] == (["eid_al_fitr"], "expected")  # Egypt keeps Umm al-Qura (F9)


def test_the_forecast_points_carry_the_flags_and_the_numbers_do_not_move():
    from contracts.data import Branch, Capabilities, Product
    from contracts.results import ForecastResult
    from data.quality import QualityReport
    from data.snapshot import Snapshot
    from engines.base import RunContext
    from engines.forecast import parallel
    from engines.forecast.engine import ForecastEngine
    from eval.runtime_scale import sales_lines

    def run(country: str) -> ForecastResult:
        caps = Capabilities(tenant_id="t-eid", available=["sales"], data_origin="synthetic")
        products = pd.DataFrame([Product(product_id="p1", name="all", category="all", list_price=1.0).model_dump()])
        branches = pd.DataFrame([Branch(branch_id="br000", name="b", country=country).model_dump()])
        lines = sales_lines(1, 150, end="2027-02-28")  # the 14 forecast days hold the end of Ramadan 1448 and Eid
        tables = {"sales-lines": lines, "products": products, "branches": branches}
        eng = ForecastEngine()
        eng.use_pool = eng.use_foundation = False
        old, parallel.WORKERS = parallel.WORKERS, 1
        try:
            out = eng.run(RunContext(run_id="r", snapshot=Snapshot("s", caps, tables, QualityReport()), outputs={}))
        finally:
            parallel.WORKERS = old
        return ForecastResult.model_validate(out.result)

    sa, us = run("SA"), run("US")
    eid = _shawwal_one(1448)
    by_day = {p.date: p for p in sa.points}
    assert by_day[eid].calendar_events == ["eid_al_fitr"] and by_day[eid].calendar_status == "expected"
    assert "last_10_nights" in by_day[eid - pd.Timedelta(days=2).to_pytimedelta()].calendar_events
    assert all(p.calendar_events == [] and p.calendar_status is None for p in us.points)
    assert all((p.calendar_status is None) == (p.calendar_events == []) for p in sa.points)
    # flags only: with BE_FORECAST_CALENDAR off the per-branch numbers ignore the country's Hijri days
    assert [p.point for p in sa.points] == [p.point for p in us.points]


# ---------------------------------------------------------------- C-028: moon-sighting overrides from config
def _config(tmp_path, monkeypatch, *rows: str):
    path = tmp_path / "overrides.csv"
    path.write_text(HEADER + "".join(r + "\n" for r in rows))
    monkeypatch.setenv(cal.CONFIG_OVERRIDES_ENV, str(path))
    return path


def test_a_config_announcement_confirms_the_date_without_a_new_image(tmp_path, monkeypatch):
    eid = _shawwal_one(1452)
    later = eid + pd.Timedelta(days=1).to_pytimedelta()
    span = pd.Timestamp(eid) - pd.Timedelta(days=1), pd.Timestamp(later)
    before = cf.day_flags(BranchMeta(country="SA"), *span)
    version = cal.calendar_version()
    _config(tmp_path, monkeypatch, f"shawwal,1452,{later},{eid}T20:10:00+03:00,Supreme Court via SPA (test)")
    after = cf.day_flags(BranchMeta(country="SA"), *span)
    assert before[eid] == (["eid_al_fitr"], "expected")
    assert after[eid] == (["ramadan", "last_10_nights", "eid_al_fitr_eve"], "confirmed")
    assert after[later] == (["eid_al_fitr"], "confirmed")
    assert cf.day_flags(BranchMeta(country="EG"), *span)[eid] == (["eid_al_fitr"], "expected")  # Saudi only
    assert cal.calendar_version() != version  # forecasts say which calendar they used (C-020)


def test_a_config_announcement_counts_only_from_its_time(tmp_path, monkeypatch):
    """Leakage: a backtest origin before the announcement keeps Umm al-Qura."""
    eid = _shawwal_one(1452)
    later = eid + pd.Timedelta(days=1).to_pytimedelta()
    _config(tmp_path, monkeypatch, f"shawwal,1452,{later},{eid}T20:10:00+03:00,test")
    day_before = eid - pd.Timedelta(days=1).to_pytimedelta()
    assert (1452, cal.SHAWWAL) not in cf.saudi_overrides("SA", day_before)
    assert cf.saudi_overrides("SA", eid)[(1452, cal.SHAWWAL)] == later


def test_the_latest_announcement_of_a_month_wins_across_the_bundled_table_and_config(tmp_path, monkeypatch):
    eid = _shawwal_one(1452)
    plus1, plus2 = (eid + pd.Timedelta(days=k).to_pytimedelta() for k in (1, 2))
    bundled = tmp_path / "sa_overrides.csv"
    bundled.write_text(HEADER + f"shawwal,1452,{plus2},{eid}T20:00:00+03:00,first report\n")
    monkeypatch.setattr(cal, "OVERRIDES", bundled)
    _config(tmp_path, monkeypatch, f"shawwal,1452,{plus1},{eid}T21:00:00+03:00,correction")  # an hour later
    assert cal.announced_overrides(cal.OVERRIDES, None) == {(1452, cal.SHAWWAL): plus1}
    assert cf.saudi_overrides("SA", None) == {(1452, cal.SHAWWAL): plus1}


@pytest.mark.parametrize(
    "row, reason",
    [
        ("eid,1452,2030-02-04,2030-02-03T20:00:00+03:00,x", "unknown event"),
        ("shawwal,1453,{start},{start}T20:00:00+03:00,x", "days from Umm al-Qura"),  # wrong year
        ("shawwal,1452,{start},2029-12-01T20:00:00+03:00,x", "not within 3 days"),
        ("shawwal,1452,{start},{start}T20:00:00+03:00,", "source is empty"),
        ("shawwal,1452,04/02/2030,{start}T20:00:00+03:00,x", "Invalid isoformat"),
    ],
)
def test_an_invalid_config_row_is_refused_never_used(tmp_path, monkeypatch, row, reason):
    start = _shawwal_one(1452)
    path = _config(tmp_path, monkeypatch, row.format(start=start))
    assert cal.main(["check", str(path)]) == 1
    with pytest.raises(ValueError, match=reason):
        cf.saudi_overrides("SA", None)


def test_a_time_without_offset_is_riyadh_time_and_valid(tmp_path, monkeypatch):
    start = _shawwal_one(1452)
    path = _config(tmp_path, monkeypatch, f"shawwal,1452,{start},{start}T20:00:00,x")
    assert cal.main(["check", str(path)]) == 0
    assert cf.saudi_overrides("SA", None)[(1452, cal.SHAWWAL)] == start


def test_the_container_is_unhealthy_with_a_missing_or_invalid_overrides_file(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    import app.main as service

    from app.settings import DEV_INTERNAL_KEY, Settings, get_settings

    KEY = {"X-Internal-Key": DEV_INTERNAL_KEY}  # noqa: N806
    # pinned settings: a local .env with its own key must not change what this test sees (P2-7 review)
    pinned = Settings(environment="dev", internal_api_key=DEV_INTERNAL_KEY, cache_dir=str(tmp_path))
    monkeypatch.setitem(service.app.dependency_overrides, get_settings, lambda: pinned)  # undone after the test
    monkeypatch.setattr(service, "import_errors", lambda engines: {})
    client = TestClient(service.app)
    assert client.get("/internal/health").status_code == 200
    monkeypatch.setenv(cal.CONFIG_OVERRIDES_ENV, str(tmp_path / "absent.csv"))
    r = client.get(
        "/internal/health", headers=KEY
    )  # P2-7 (30 Dec 2026): details need the key; this case was written before, without one
    assert r.status_code == 503 and "no such file" in r.json()["errors"]["calendar_overrides"]
    _config(tmp_path, monkeypatch, "eid,1452,2030-02-04,2030-02-03T20:00:00+03:00,x")
    r = client.get(
        "/internal/health", headers=KEY
    )  # P2-7 (30 Dec 2026): details need the key; this case was written before, without one
    assert r.status_code == 503 and "unknown event" in r.json()["errors"]["calendar_overrides"]


def test_the_bundled_table_is_valid():
    assert cal.main(["check", str(cal.OVERRIDES)]) == 0
