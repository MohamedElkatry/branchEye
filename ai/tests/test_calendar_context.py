"""Task 16: the Calendar Context Service (data/calendar_context.py) and its assistant tool, against the contract
docs/contracts/CALENDAR_CONTEXT.md. Known Umm al-Qura dates come from the hijridate tables the repo already uses
(data/calendars/sa_month_starts.csv): Ramadan 1446 starts 1 Mar 2025, 1447 on 18 Feb 2026, 1448 on 8 Feb 2027, and
1 Shawwal 1448 is 9 Mar 2027. The repo's table holds the observed 1447 starts (Supreme Court via SPA, all equal to
Umm al-Qura); every other Saudi month is `expected` unless a test enters an announcement."""

from __future__ import annotations

import shutil
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

import pandas as pd
import pytest

from data import calendar as cal
from data import calendar_context as cc

RIYADH = ZoneInfo("Asia/Riyadh")
NOW = datetime(2027, 2, 1, 9, 0, tzinfo=timezone.utc)


def _branch(branch_id="JED-01", country="SA", tz="Asia/Riyadh", **kw) -> cc.BranchCalendarProfile:
    return cc.BranchCalendarProfile(
        tenant_id="t1",
        branch_id=branch_id,
        country=country,
        city=kw.pop("city", "Jeddah"),
        timezone=tz,
        business_day_cutoff=kw.pop("cutoff", time(4, 0)),
        **kw,
    )


def _events(ctx, kind):
    return [e for e in ctx["branches"][0]["events"] if e["type"] == kind]


def _day(ctx, d: date):
    return next(x for x in ctx["branches"][0]["days"] if x["date"] == d.isoformat())


# ---------------------------------------------------------------- Gregorian / Hijri mapping
@pytest.mark.parametrize(
    ("day", "hijri"),
    [
        (date(2025, 3, 1), (1446, 9, 1)),
        (date(2026, 2, 18), (1447, 9, 1)),
        (date(2027, 2, 7), (1448, 8, 30)),  # month boundary: the last day of Shaban
        (date(2027, 2, 8), (1448, 9, 1)),
        (date(2027, 3, 8), (1448, 9, 29)),
        (date(2027, 3, 9), (1448, 10, 1)),  # Eid al-Fitr
    ],
)
def test_hijri_dates_match_umm_al_qura_including_month_boundaries(day, hijri):
    ctx = cc.calendar_context([_branch()], day, day, NOW)
    h = _day(ctx, day)["hijri"]
    assert (h["year"], h["month"], h["day"]) == hijri
    observed_1447 = hijri[0] == 1447  # announced by the Supreme Court (sa_overrides.csv)
    assert h["authority"] == "umm_al_qura" and h["status"] == ("confirmed" if observed_1447 else "expected")
    assert h["month_ar"] == cc.MONTHS[hijri[1]][1]


@pytest.mark.parametrize(
    ("year", "ramadan", "eid"),
    [
        (2025, date(2025, 3, 1), date(2025, 3, 30)),
        (2026, date(2026, 2, 18), date(2026, 3, 20)),
        (2027, date(2027, 2, 8), date(2027, 3, 9)),
    ],
)
def test_ramadan_and_eid_records_for_2025_to_2027_are_expected_with_their_source(year, ramadan, eid):
    ctx = cc.calendar_context([_branch()], ramadan, eid, NOW)
    r, e = _events(ctx, "ramadan"), _events(ctx, "eid_al_fitr")
    assert {x["start_date"] for x in r} == {ramadan.isoformat()}  # expected and (once observed) confirmed: same day
    assert {x["end_date"] for x in r} == {date.fromordinal(eid.toordinal() - 1).isoformat()}  # ends the day before Eid
    assert {x["start_date"] for x in e} == {eid.isoformat()}
    expected = [x for x in r + e if x["status"] == "expected"]
    assert len(expected) == 2 and "Umm al-Qura" in expected[0]["source_ref"]  # the calculated records, always kept
    confirmed = [x for x in r + e if x["status"] == "confirmed"]
    if year == 2026:  # 1447 is observed: a confirmed record beside each expected one, with the SPA link
        assert len(confirmed) == 2 and all("spa.gov.sa" in x["source_ref"] for x in confirmed)
        assert all(x["superseded_by"] for x in expected)
    else:
        assert confirmed == []
    assert r[0]["calendar_version"] == ctx["calendar_version"] == cal.calendar_version()


# ---------------------------------------------------------------- weekends and jurisdictions
def test_weekend_rules_are_effective_dated_per_country_and_unverified_emirates_stay_unknown():
    def weekend(country, d, jurisdiction=None):
        b = _branch(country=country, tz="Asia/Dubai" if country == "AE" else "Asia/Riyadh", jurisdiction=jurisdiction)
        return _day(cc.calendar_context([b], d, d, NOW), d)["is_weekend"]

    assert weekend("SA", date(2013, 6, 27)) is True and weekend("SA", date(2013, 7, 4)) is False  # Thursdays
    assert weekend("SA", date(2013, 7, 6)) is True  # Saturday after the change of 29 Jun 2013
    assert weekend("AE", date(2021, 12, 31)) is True and weekend("AE", date(2022, 1, 7)) is False  # Fridays
    assert weekend("AE", date(2022, 1, 9)) is True  # Sunday
    assert weekend("AE", date(2022, 1, 9), "AE-SH") is None  # Sharjah: not verified, never guessed
    b = _branch(country="AE", tz="Asia/Dubai", jurisdiction="AE-SH")
    assert (
        "weekend:AE-SH" in cc.calendar_context([b], NOW.date(), NOW.date(), NOW)["branches"][0]["coverage"]["missing"]
    )


# ---------------------------------------------------------------- time zones, DST and the business-day cutoff
def test_local_time_and_business_date_follow_the_branch_zone_and_cutoff():
    at = datetime(2027, 2, 1, 22, 30, tzinfo=timezone.utc)  # 01:30 in Riyadh, 02:30 in Dubai, the next calendar day
    ctx = cc.calendar_context([_branch()], date(2027, 2, 1), date(2027, 2, 2), at)
    b = ctx["branches"][0]
    assert b["local_now"].startswith("2027-02-02T01:30") and b["business_date_now"] == "2027-02-01"
    no_cutoff = cc.calendar_context([_branch(cutoff=None)], date(2027, 2, 1), date(2027, 2, 2), at)["branches"][0]
    assert no_cutoff["business_date_now"] == "2027-02-02" and "business_day_cutoff" in no_cutoff["coverage"]["missing"]
    cairo = _branch(country="EG", tz="Africa/Cairo", city="Cairo")
    summer = cc.calendar_context(
        [cairo], date(2026, 7, 1), date(2026, 7, 1), datetime(2026, 7, 1, 12, tzinfo=timezone.utc)
    )
    winter = cc.calendar_context(
        [cairo], date(2026, 1, 15), date(2026, 1, 15), datetime(2026, 1, 15, 12, tzinfo=timezone.utc)
    )
    assert summer["branches"][0]["local_now"].endswith("+03:00") and winter["branches"][0]["local_now"].endswith(
        "+02:00"
    )
    no_zone = cc.calendar_context([_branch(tz=None)], date(2027, 2, 1), date(2027, 2, 1), at)["branches"][0]
    assert no_zone["local_now"] is None and no_zone["business_date_now"] is None
    assert "timezone" in no_zone["coverage"]["missing"] and no_zone["coverage"]["status"] == "partial"


# ---------------------------------------------------------------- point in time: expected vs confirmed
@pytest.fixture
def announced(monkeypatch, tmp_path):
    """A Saudi announcement (test data): Ramadan 1448 starts on 9 Feb, announced 7 Feb 2027 at 20:00 Riyadh time."""
    tables = tmp_path / "calendars"
    shutil.copytree(cal.TABLES, tables)
    with open(tables / "sa_overrides.csv", "a") as f:
        f.write("ramadan,1448,2027-02-09,2027-02-07T20:00:00+03:00,test announcement\n")
    monkeypatch.setattr(cal, "TABLES", tables)
    monkeypatch.setattr(cal, "OVERRIDES", tables / "sa_overrides.csv")
    return datetime(2027, 2, 7, 20, 0, tzinfo=RIYADH)


def test_an_origin_before_the_announcement_never_sees_the_confirmed_date(announced):
    """Point in time to the minute. 1 Ramadan announced: the days show it confirmed at once, but the Ramadan record
    stays expected until 1 Shawwal is announced too, since its end is still an estimate (code review, 23 Dec 2026)."""
    before = cc.calendar_context([_branch()], date(2027, 2, 6), date(2027, 2, 12), announced.replace(hour=18))
    assert [(e["start_date"], e["status"]) for e in _events(before, "ramadan")] == [("2027-02-08", "expected")]
    assert _day(before, date(2027, 2, 8))["hijri"]["day"] == 1
    after = cc.calendar_context([_branch()], date(2027, 2, 6), date(2027, 2, 12), announced.replace(hour=21))
    assert [(e["start_date"], e["status"], e["superseded_by"]) for e in _events(after, "ramadan")] == [
        ("2027-02-08", "expected", None)
    ]
    assert (
        _day(after, date(2027, 2, 9))["hijri"]["day"] == 1
        and _day(after, date(2027, 2, 9))["hijri"]["status"] == "confirmed"
    )
    with open(cal.OVERRIDES, "a") as f:  # 1 Shawwal 1448 announced on the evening of 29 Ramadan (test data)
        f.write("shawwal,1448,2027-03-10,2027-03-09T20:00:00+03:00,test announcement\n")
    later = cc.calendar_context([_branch()], date(2027, 2, 6), date(2027, 2, 12), datetime(2027, 3, 10, tzinfo=RIYADH))
    r = {e["status"]: e for e in _events(later, "ramadan")}
    assert r["expected"]["start_date"] == "2027-02-08"  # kept, never overwritten
    assert r["confirmed"]["start_date"] == "2027-02-09" and r["confirmed"]["end_date"] == "2027-03-09"
    assert r["confirmed"]["published_at"].startswith("2027-03-09T20:00")  # confirmed once its end was announced
    assert r["expected"]["superseded_by"] == r["confirmed"]["event_id"]


def test_an_expected_event_without_confirmation_is_normal_but_a_passed_one_is_flagged():
    early = cc.maintenance_warnings("SA", datetime(2027, 1, 1, tzinfo=timezone.utc))
    assert not any("1448" in w and "Ramadan" in w for w in early)  # ahead and expected: fine
    late = cc.maintenance_warnings("SA", datetime(2027, 4, 1, tzinfo=timezone.utc))
    assert any(w.startswith("SA Ramadan 1448: expected start 2027-02-08 has passed") for w in late)


def test_a_missing_expected_date_is_a_visible_warning_never_an_empty_calendar(monkeypatch):
    def broken(y, m):
        raise ValueError("outside the table")

    monkeypatch.setattr(cal, "umm_al_qura_month_start", broken)
    assert any("no expected date" in w for w in cc.maintenance_warnings("SA", NOW))


# ---------------------------------------------------------------- three flags, kept apart
def test_weekend_open_and_closed_are_independent_and_pos_data_never_closes_a_branch():
    friday = date(2027, 2, 5)  # a Saudi weekend day
    published = datetime(2027, 1, 1, tzinfo=timezone.utc)
    every_day = cc.OperatingSchedule("v1", date(2026, 1, 1), frozenset(range(7)), published)
    open_on_weekend = cc.calendar_context([_branch(schedules=(every_day,))], friday, friday, NOW)
    d = _day(open_on_weekend, friday)
    assert (d["is_weekend"], d["is_open"], d["is_closed"], d["schedule_status"]) == (True, True, False, "declared")
    unknown = _day(cc.calendar_context([_branch()], friday, friday, NOW), friday)
    assert (unknown["is_open"], unknown["is_closed"], unknown["schedule_status"]) == (None, None, "unknown")
    shut = cc.DeclaredClosure(date(2027, 2, 3), declared_on=datetime(2027, 1, 20, tzinfo=timezone.utc))
    closed = _day(
        cc.calendar_context([_branch(closures=(shut,))], date(2027, 2, 3), date(2027, 2, 3), NOW), date(2027, 2, 3)
    )
    assert (closed["is_closed"], closed["is_open"], closed["is_weekend"]) == (True, None, False)
    not_yet = cc.calendar_context(
        [_branch(closures=(shut,))], date(2027, 2, 3), date(2027, 2, 3), datetime(2027, 1, 10, tzinfo=timezone.utc)
    )
    assert _day(not_yet, date(2027, 2, 3))["is_closed"] is None  # declared later: not known at that moment


def test_schedule_versions_apply_from_publication_and_effective_date():
    v1 = cc.OperatingSchedule(
        "v1", date(2026, 1, 1), frozenset({0, 1, 2, 3, 4, 5}), datetime(2026, 1, 1, tzinfo=timezone.utc)
    )
    v2 = cc.OperatingSchedule("v2", date(2027, 3, 1), frozenset(range(7)), datetime(2027, 2, 15, tzinfo=timezone.utc))
    sunday_before, sunday_after = date(2027, 2, 28), date(2027, 3, 7)
    b = _branch(schedules=(v1, v2))
    early = cc.calendar_context([b], sunday_before, sunday_after, datetime(2027, 2, 10, tzinfo=timezone.utc))
    assert _day(early, sunday_after)["is_closed"] is True  # v2 not published yet: still closed on Sundays
    late = cc.calendar_context([b], sunday_before, sunday_after, datetime(2027, 2, 20, tzinfo=timezone.utc))
    assert _day(late, sunday_before)["is_closed"] is True and _day(late, sunday_after)["is_open"] is True


# ---------------------------------------------------------------- coverage, fallback, isolation, custom events
def test_coverage_says_what_is_missing_and_fallback_countries_are_never_confirmed():
    kw = cc.calendar_context(
        [_branch(country="KW", tz="Asia/Kuwait", city="Kuwait City")], date(2027, 2, 8), date(2027, 2, 8), NOW
    )
    b = kw["branches"][0]
    assert b["coverage"]["status"] == "partial" and "hijri_authority:KW" in b["coverage"]["missing"]
    assert (
        b["days"][0]["hijri"]["authority"] == "umm_al_qura_fallback" and b["days"][0]["hijri"]["status"] == "expected"
    )
    us = cc.calendar_context([_branch(country="US", tz="America/New_York")], date(2027, 2, 8), date(2027, 2, 8), NOW)
    assert us["branches"][0]["days"][0]["hijri"] is None and "events:US" in us["branches"][0]["coverage"]["missing"]
    none = cc.calendar_context([_branch(country=None)], date(2027, 2, 8), date(2027, 2, 8), NOW)["branches"][0]
    assert none["coverage"]["status"] == "none" and none["events"] == []  # visibly empty, never "nothing happens"
    sa = cc.calendar_context([_branch(schedules=())], date(2027, 2, 8), date(2027, 2, 8), NOW)["branches"][0]
    assert sa["coverage"]["status"] == "full" and "schedule" in sa["coverage"]["missing"]


def test_tenants_and_branches_stay_isolated():
    other = cc.BranchCalendarProfile(tenant_id="t2", branch_id="X", country="SA", timezone="Asia/Riyadh")
    with pytest.raises(ValueError, match="one tenant"):
        cc.calendar_context([_branch(), other], date(2027, 2, 1), date(2027, 2, 1), NOW)
    stranger = cc.CustomEvent("e1", 1, "t2", "local_festival", "x", date(2027, 2, 1), date(2027, 2, 1), NOW, NOW)
    with pytest.raises(ValueError, match="another tenant"):
        cc.calendar_context([_branch()], date(2027, 2, 1), date(2027, 2, 1), NOW, [stranger])


def test_custom_events_are_point_in_time_and_cancellations_stay_visible():
    created = datetime(2027, 1, 10, tzinfo=timezone.utc)
    v1 = cc.CustomEvent(
        "fest", 1, "t1", "local_festival", "Jeddah festival", date(2027, 2, 20), date(2027, 2, 22), created, created
    )
    v2 = cc.CustomEvent(
        "fest",
        2,
        "t1",
        "local_festival",
        "Jeddah festival",
        date(2027, 2, 20),
        date(2027, 2, 22),
        created,
        datetime(2027, 1, 25, tzinfo=timezone.utc),
        status="cancelled",
    )
    window = (date(2027, 2, 15), date(2027, 2, 28))
    assert (
        _events(
            cc.calendar_context([_branch()], *window, datetime(2027, 1, 5, tzinfo=timezone.utc), [v1, v2]),
            "local_festival",
        )
        == []
    )
    mid = _events(
        cc.calendar_context([_branch()], *window, datetime(2027, 1, 20, tzinfo=timezone.utc), [v1, v2]),
        "local_festival",
    )
    assert [(e["status"], e["event_id"]) for e in mid] == [("planned", "custom-fest-v1")]
    late = _events(cc.calendar_context([_branch()], *window, NOW, [v1, v2]), "local_festival")
    assert [(e["status"], e["event_id"]) for e in late] == [("cancelled", "custom-fest-v2")]


# ---------------------------------------------------------------- the tool is the service, nothing added
def test_the_tool_returns_the_service_output_unchanged():
    branches = [_branch("JED-01"), _branch("RUH-02", city="Riyadh")]
    args = {"start_date": "2027-02-08", "end_date": "2027-02-14"}
    assert cc.run_tool(args, allowed=branches, now=NOW) == cc.calendar_context(
        branches, date(2027, 2, 8), date(2027, 2, 14), NOW
    )
    one = cc.run_tool({**args, "branch_ids": ["RUH-02"], "include_days": False}, allowed=branches, now=NOW)
    full = cc.calendar_context([branches[1]], date(2027, 2, 8), date(2027, 2, 14), NOW)
    full["branches"][0].pop("days")
    assert one == full
    assert (
        cc.run_tool({**args, "branch_ids": ["OTHER"]}, allowed=branches, now=NOW)["error"]["code"] == "unknown_branch"
    )
    assert (
        cc.run_tool({"start_date": "2027-02-08", "end_date": "2027-06-01"}, allowed=branches, now=NOW)["error"]["code"]
        == "invalid_range"
    )
    assert cc.run_tool({**args, "tenant_id": "t2"}, allowed=branches, now=NOW)["error"]["code"] == "invalid_arguments"
    assert set(cc.TOOL_SCHEMA["input_schema"]["properties"]) == {"branch_ids", "start_date", "end_date", "include_days"}


def test_saudi_days_match_the_existing_calendar_layer(announced):
    """Parity with data/calendar.build_calendar (M3 insights and forecast features use it) over three full years,
    2025-2027, including a month moved by an announcement (the `announced` fixture: Ramadan 1448 from 9 Feb 2027): the
    same Hijri dates, statuses and weekends, so consumers can rely on the service without a change."""
    as_of = datetime(2027, 12, 31, tzinfo=timezone.utc)  # after the announcement
    known = {k: a.month_start for k, a in cc.known_overrides(as_of).items()}
    assert (1448, 9) in known
    start, end = date(2025, 1, 1), date(2027, 12, 31)
    frame = cal.build_calendar(start, end, "SA", "Jeddah", overrides=None, announced=known)
    days = []
    d = start
    while d <= end:
        chunk_end = min(end, d + timedelta(days=cc.MAX_RANGE_DAYS))
        days += cc.calendar_context([_branch()], d, chunk_end, as_of)["branches"][0]["days"]
        d = chunk_end + timedelta(days=1)
    assert len(days) == len(frame) == 1095
    for x in days:
        row = frame.loc[x["date"]]
        assert (x["hijri"]["year"], x["hijri"]["month"], x["hijri"]["day"]) == (
            row["hijri_year"],
            row["hijri_month"],
            row["hijri_day"],
        )
        assert x["hijri"]["status"] == row["status"] and x["is_weekend"] == bool(row["weekend"])
    assert next(x for x in days if x["date"] == "2027-02-09")["hijri"]["day"] == 1  # the announced start


def test_an_announcement_without_offset_is_read_as_riyadh_time(monkeypatch, tmp_path):
    tables = tmp_path / "calendars"
    shutil.copytree(cal.TABLES, tables)
    with open(tables / "sa_overrides.csv", "a") as f:
        f.write("ramadan,1448,2027-02-09,2027-02-07T20:00:00,typed without offset\n")
    monkeypatch.setattr(cal, "OVERRIDES", tables / "sa_overrides.csv")
    (a,) = [x for x in cc.announcements() if x.hijri_year == 1448]
    assert a.announced_at == datetime(2027, 2, 7, 20, 0, tzinfo=RIYADH)
    assert (1448, 9) not in cc.known_overrides(datetime(2027, 2, 7, 16, 59, tzinfo=timezone.utc))  # 19:59 in Riyadh
    assert (1448, 9) in cc.known_overrides(datetime(2027, 2, 7, 17, 0, tzinfo=timezone.utc))


# ---------------------------------------------------------------- decision 2: forecast calendar inputs = the service
def _service_days(country: str, kind: str, start: date, end: date) -> set:
    profile = cc.BranchCalendarProfile(tenant_id="t", branch_id="b", country=country, timezone="Asia/Riyadh")
    days, d = set(), start
    while d <= end:
        chunk_end = min(end, d + timedelta(days=cc.MAX_RANGE_DAYS))
        for e in cc.calendar_context([profile], d, chunk_end, NOW)["branches"][0]["events"]:
            if e["type"] == kind and not e.get("superseded_by"):
                days |= {x.date() for x in pd.date_range(e["start_date"], e["end_date"])}
        d = chunk_end + timedelta(days=1)
    return {x for x in days if start <= x <= end}


@pytest.mark.parametrize("country", ["SA", "AE", "EG", "KW", "QA", "BH", "OM", "JO"])
def test_the_forecast_calendar_inputs_follow_the_service(country, monkeypatch):
    """Mohamed's decision of 22 Dec 2026: the forecast takes Ramadan and Eid from the Calendar Context Service. The
    last five countries had none before (review finding F8)."""
    from engines.forecast import calendar_features as cf
    from engines.forecast.closures import BranchMeta

    start, end = date(2025, 1, 1), date(2027, 12, 31)
    monkeypatch.setattr(cf, "CALENDAR", True)  # the inputs themselves (pre-launch 3, B: no force= bypass any more)
    f = cf.features_for(BranchMeta(country=country), pd.Timestamp(start), pd.Timestamp(end), as_of=None)
    ramadan = {d.date() for d in f.index[f["ramadan"] == 1]}
    assert ramadan == _service_days(country, "ramadan", start, end) and len(ramadan) > 80  # three Ramadans
    eid_first_days = {d.date() for d in f.index[(f["eid_1_3"] == 1) & (f["eid_1_3"].shift(1, fill_value=0) == 0)]}
    service_eids = _service_days(country, "eid_al_fitr", start, end) | _service_days(country, "eid_al_adha", start, end)
    assert eid_first_days == service_eids


def test_a_country_outside_the_policy_gets_no_hijri_inputs(monkeypatch):
    from engines.forecast import calendar_features as cf
    from engines.forecast.closures import BranchMeta

    monkeypatch.setattr(cf, "CALENDAR", True)  # the inputs themselves (pre-launch 3, B: no force= bypass any more)
    f = cf.features_for(BranchMeta(country="US"), pd.Timestamp("2027-02-01"), pd.Timestamp("2027-03-31"), None)
    assert f is not None and f["ramadan"].sum() == 0 and f["eid_1_3"].sum() == 0
    assert cf.HIJRI_COUNTRIES == frozenset(cc.OFFICIAL) | cc.FALLBACK
