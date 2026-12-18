"""Forecast plan step 3: the Saudi calendar (data/calendar.py). Deterministic code, point in time; the LLM never
works dates out. Hijri dates are Umm al-Qura (hijridate); moon-sighting changes come from the override file."""

from __future__ import annotations

from datetime import date

import pandas as pd
import pytest

from data import calendar as cal


def _day(df: pd.DataFrame, d: str) -> pd.Series:
    return df.loc[pd.Timestamp(d)]


def test_hijri_dates_and_ramadan_1448():
    df = cal.build_calendar(date(2027, 2, 1), date(2027, 3, 15), country="SA")
    first = _day(df, "2027-02-08")
    assert (first["hijri_year"], first["hijri_month"], first["hijri_day"]) == (1448, 9, 1)
    assert first["ramadan_day"] == 1 and not first["last_10_nights"]
    assert _day(df, "2027-02-28")["last_10_nights"]  # Ramadan 21
    assert pd.isna(_day(df, "2027-03-09")["ramadan_day"]) and _day(df, "2027-03-09")["eid_fitr_day"] == 1
    assert _day(df, "2027-03-08")["eid_fitr_day"] == 0  # the eve
    assert int(df["ramadan_day"].max()) == 29


def test_eid_al_adha_and_arafah_1447():
    df = cal.build_calendar(date(2026, 5, 20), date(2026, 6, 5), country="SA")
    assert _day(df, "2026-05-26")["arafah"]
    assert _day(df, "2026-05-27")["eid_adha_day"] == 1


def test_weekend_per_country_with_effective_dates():
    sa_old = cal.build_calendar(date(2013, 6, 20), date(2013, 6, 30), country="SA")
    assert _day(sa_old, "2013-06-20")["weekend"]  # a Thursday, before the 29 Jun 2013 change
    assert not _day(sa_old, "2013-06-30")["weekend"] and _day(sa_old, "2013-06-29")["weekend"]  # Sun / Sat
    sa = cal.build_calendar(date(2027, 1, 1), date(2027, 1, 7), country="SA")
    assert _day(sa, "2027-01-01")["weekend"] and _day(sa, "2027-01-02")["weekend"]  # Fri, Sat
    assert not _day(sa, "2027-01-03")["weekend"]  # Sun
    ae = cal.build_calendar(date(2027, 1, 1), date(2027, 1, 7), country="AE")
    assert not _day(ae, "2027-01-01")["weekend"] and _day(ae, "2027-01-03")["weekend"]  # Sat-Sun


def test_a_branch_without_a_country_has_no_weekend_flag():
    df = cal.build_calendar(date(2027, 1, 1), date(2027, 1, 7), country=None)
    assert df["weekend"].isna().all()  # unknown, never a default


def test_national_and_founding_day():
    df = cal.build_calendar(date(2027, 2, 20), date(2027, 9, 25), country="SA")
    assert _day(df, "2027-02-22")["founding_day"] and _day(df, "2027-09-23")["national_day"]
    assert not cal.build_calendar(date(2021, 2, 22), date(2021, 2, 22), country="SA")["founding_day"].any()  # from 2022


def test_payday_is_the_27th_moved_to_the_previous_workday():
    df = cal.build_calendar(date(2027, 2, 1), date(2027, 3, 31), country="SA")
    assert _day(df, "2027-02-25")["payday"]  # 27 Feb 2027 is a Saturday -> Thursday 25 Feb
    assert not _day(df, "2027-02-27")["payday"]
    assert _day(df, "2027-03-25")["payday"]  # 27 Mar 2027 is a Saturday -> Thursday 25 Mar
    custom = cal.build_calendar(date(2027, 4, 1), date(2027, 4, 30), country="SA", payday_day=1)
    assert _day(custom, "2027-04-01")["payday"]  # a tenant rule (D11)


def test_hajj_and_umrah_seasons_only_for_makkah_and_madinah():
    mk = cal.build_calendar(date(2027, 5, 7), date(2027, 5, 20), country="SA", city="Makkah")
    assert _day(mk, "2027-05-15")["hajj_season"]  # 9 Dhu al-Hijjah 1448
    ramadan = cal.build_calendar(date(2027, 2, 10), date(2027, 2, 10), country="SA", city="Madinah")
    assert ramadan["umrah_peak"].all()
    ry = cal.build_calendar(date(2027, 5, 15), date(2027, 5, 15), country="SA", city="Riyadh")
    assert not ry["hajj_season"].any() and not ry["umrah_peak"].any()


def test_unsourced_tables_stay_unknown():
    """School holidays and Riyadh Season need a cited source: until one is entered they are unknown, never False."""
    df = cal.build_calendar(date(2027, 1, 1), date(2027, 1, 7), country="SA", city="Riyadh")
    assert df["school_holiday"].isna().all() and df["riyadh_season"].isna().all()


def test_a_moon_sighting_override_is_point_in_time(tmp_path):
    f = tmp_path / "overrides.csv"
    f.write_text(
        "event,hijri_year,month_start,announced_at,source\nshawwal,1448,2027-03-10,2027-03-08,example announcement\n"
    )
    before = cal.build_calendar(date(2027, 3, 1), date(2027, 3, 12), country="SA", overrides=f, as_of=date(2027, 3, 7))
    after = cal.build_calendar(date(2027, 3, 1), date(2027, 3, 12), country="SA", overrides=f, as_of=date(2027, 3, 8))
    assert _day(before, "2027-03-09")["eid_fitr_day"] == 1 and _day(before, "2027-03-09")["status"] == "expected"
    assert _day(after, "2027-03-09")["ramadan_day"] == 30  # Ramadan completed 30 days
    assert _day(after, "2027-03-10")["eid_fitr_day"] == 1 and _day(after, "2027-03-10")["status"] == "confirmed"


def test_an_override_lists_the_dates_and_forecasts_to_rerun(tmp_path):
    f = tmp_path / "overrides.csv"
    f.write_text("event,hijri_year,month_start,announced_at,source\nshawwal,1448,2027-03-10,2027-03-08,x\n")
    old = cal.build_calendar(date(2027, 3, 1), date(2027, 3, 20), country="SA", overrides=f, as_of=date(2027, 3, 7))
    new = cal.build_calendar(date(2027, 3, 1), date(2027, 3, 20), country="SA", overrides=f, as_of=date(2027, 3, 8))
    changed = cal.changed_dates(old, new)
    assert date(2027, 3, 9) in changed and date(2027, 3, 1) not in changed
    horizons = {"b1": (date(2027, 3, 5), date(2027, 3, 18)), "b2": (date(2027, 3, 15), date(2027, 3, 28))}
    assert cal.forecasts_to_rerun(changed, horizons) == ["b1", "b2"]  # the Eid window (eve-3 .. +6) moved to the 16th
    assert cal.forecasts_to_rerun(changed, {"b3": (date(2027, 3, 18), date(2027, 3, 31))}) == []


def test_the_committed_month_starts_match_umm_al_qura():
    """The versioned table is what hijridate gives: a library change can't silently move Ramadan or Eid."""
    table = pd.read_csv(cal.MONTH_STARTS)
    for r in table.itertuples():
        assert cal.umm_al_qura_month_start(r.hijri_year, r.hijri_month) == date.fromisoformat(r.month_start)
    assert set(table["hijri_year"]) >= set(range(1444, 1450))


def test_riyadh_midnight_belongs_to_the_local_day():
    assert cal.local_date(pd.Timestamp("2027-02-07T21:30:00Z"), "Asia/Riyadh") == date(2027, 2, 8)  # 00:30 local


@pytest.mark.parametrize("country", ["SA", "AE", "EG"])
def test_known_countries_have_a_weekend(country):
    df = cal.build_calendar(date(2027, 1, 1), date(2027, 1, 14), country=country)
    assert df["weekend"].sum() == 4


def test_ramadan_1444_to_1449_start_and_length_match_the_table():
    """Ramadan starts on the table's 1 Ramadan and lasts until the table's 1 Shawwal (29 or 30 days)."""
    table = pd.read_csv(cal.MONTH_STARTS, parse_dates=["month_start"]).set_index(["hijri_year", "hijri_month"])
    for y in range(1444, 1450):
        first, shawwal = table.loc[(y, 9), "month_start"].date(), table.loc[(y, 10), "month_start"].date()
        df = cal.build_calendar(first, shawwal, country="SA")
        ramadan = df[df["hijri_month"] == cal.RAMADAN]
        assert ramadan.index[0].date() == first and int(ramadan["ramadan_day"].iloc[0]) == 1
        assert len(ramadan) == (shawwal - first).days in (29, 30)
        assert df.loc[pd.Timestamp(shawwal), "eid_fitr_day"] == 1


def test_hijri_gregorian_known_dates():
    """Umm al-Qura dates published by the Saudi government."""
    for g, h in [
        (date(2024, 7, 7), (1446, 1, 1)),
        (date(2023, 6, 28), (1444, 12, 10)),
        (date(2025, 3, 30), (1446, 10, 1)),
    ]:
        row = cal.build_calendar(g, g, country="SA").iloc[0]
        assert (row["hijri_year"], row["hijri_month"], row["hijri_day"]) == h


def test_eid_window_runs_from_three_days_before_to_six_days_after_eid_day_1():
    df = cal.build_calendar(date(2027, 2, 25), date(2027, 3, 25), country="SA")
    window = df["eid_fitr_day"].dropna()
    assert window.index[0] == pd.Timestamp("2027-03-06") and window.iloc[0] == -2  # 3 days before 9 Mar
    assert window.index[-1] == pd.Timestamp("2027-03-15") and window.iloc[-1] == 7  # 6 days after
    assert len(window) == 10


def test_payday_moved_into_the_previous_month_is_flagged_there():
    df = cal.build_calendar(date(2026, 12, 28), date(2027, 1, 5), country="SA", payday_day=1)
    assert _day(df, "2026-12-31")["payday"]  # 1 Jan 2027 is a Friday -> Thursday 31 Dec
    assert not _day(df, "2027-01-01")["payday"]


def test_payday_without_a_country_is_not_moved():
    df = cal.build_calendar(date(2027, 2, 20), date(2027, 2, 28), country=None)
    assert _day(df, "2027-02-27")["payday"] and df["payday"].sum() == 1


def test_a_dhu_al_hijjah_override_confirms_only_that_month(tmp_path):
    f = tmp_path / "overrides.csv"
    f.write_text("event,hijri_year,month_start,announced_at,source\ndhu_al_hijjah,1448,2027-05-08,2027-05-06,x\n")
    df = cal.build_calendar(date(2027, 5, 1), date(2027, 5, 25), country="SA", overrides=f, as_of=date(2027, 5, 6))
    assert _day(df, "2027-05-05")["status"] == "expected"  # Dhu al-Qadah, not in an Eid window
    assert _day(df, "2027-05-16")["arafah"] and _day(df, "2027-05-17")["eid_adha_day"] == 1
    assert _day(df, "2027-05-17")["status"] == "confirmed"


def test_an_override_with_an_unknown_event_is_rejected(tmp_path):
    f = tmp_path / "overrides.csv"
    f.write_text("event,hijri_year,month_start,announced_at,source\nmuharram,1448,2027-06-06,2027-06-05,x\n")
    with pytest.raises(ValueError, match="muharram"):
        cal.build_calendar(date(2027, 6, 1), date(2027, 6, 10), country="SA", overrides=f)


def test_regional_school_holidays_are_refused_until_supported(tmp_path, monkeypatch):
    f = tmp_path / "school.csv"
    f.write_text("start,end,region,academic_year,source\n2027-01-10,2027-01-20,Riyadh,1448,MoE\n")
    monkeypatch.setattr(cal, "SCHOOL_HOLIDAYS", f)
    with pytest.raises(ValueError, match="region"):
        cal.build_calendar(date(2027, 1, 1), date(2027, 1, 31), country="SA")
    f.write_text("start,end,region,academic_year,source\n2027-01-10,2027-01-20,,1448,MoE\n")
    df = cal.build_calendar(date(2027, 1, 1), date(2027, 1, 31), country="SA")
    assert _day(df, "2027-01-15")["school_holiday"] and not _day(df, "2027-01-05")["school_holiday"]


def test_weekend_flags_for_many_dates_and_countries():
    dates = pd.Series(pd.to_datetime(["2027-01-01", "2027-01-03", "2027-01-01"]))
    flags = cal.weekend_flags(dates, pd.Series(["SA", "AE", None]))
    assert flags.iloc[0] and flags.iloc[1] and pd.isna(flags.iloc[2])
