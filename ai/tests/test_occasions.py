"""Occasions (data/occasions.py): every span comes from the calendar tables, for any year; no date is in the code."""

from __future__ import annotations

from datetime import date, timedelta

import pandas as pd
import pytest

from data import occasions as occ


@pytest.mark.parametrize("year", [2027, 2029, 2033])
def test_the_spans_of_any_year_follow_the_hijri_calendar(year: int) -> None:
    frame = occ.occasion_frame(date(year, 1, 1), date(year, 12, 31), "SA", date(year - 1, 12, 1))
    found = {s.key: s for s in occ.spans(frame)}
    assert {"ramadan", "ramadan_last_10", "eid_fitr", "eid_adha", "arafah"} <= set(found)
    assert 19 <= found["ramadan"].days + found["ramadan_last_10"].days <= 31  # a lunar month, split in two
    assert found["ramadan_last_10"].start == found["ramadan"].end + timedelta(days=1)
    assert found["eid_fitr"].days == len(occ.EID_DAYS) and found["eid_adha"].days == len(occ.EID_DAYS)
    assert found["arafah"].end < found["eid_adha"].end
    assert not any(s.confirmed for k, s in found.items() if k in occ.HIJRI_OCCASIONS)  # a year ahead: the estimate


def test_confirmed_only_when_the_start_was_announced_by_as_of() -> None:
    start = next(s.start for s in occ.spans(occ.occasion_frame(date(2026, 1, 1), date(2026, 12, 31), "SA",
                                                                date(2025, 12, 1))) if s.key == "ramadan")  # fmt: skip

    def ramadan(as_of: date) -> occ.Span:
        frame = occ.occasion_frame(start, start + timedelta(days=5), "SA", as_of)
        return next(s for s in occ.spans(frame) if s.key == "ramadan")

    assert ramadan(start - timedelta(days=1)).confirmed and not ramadan(start - timedelta(days=10)).confirmed


def test_countries_and_filters() -> None:
    day = date(2027, 2, 10)
    us = occ.occasion_frame(day, day + timedelta(days=13), "US", day)  # no occasions, but the weekend flag stays
    assert not us[list(occ.OCCASIONS)].any().any() and us["weekend"].any() and occ.spans(us) == []
    none = occ.occasion_frame(day, day + timedelta(days=3), None, day)
    assert not none[list(occ.OCCASIONS)].any().any() and occ.spans(pd.DataFrame()) == []
    eg = occ.occasion_frame(date(2027, 1, 1), date(2027, 12, 31), "EG", day)  # Hijri fallback: never confirmed
    hijri_days = eg[list(occ.HIJRI_OCCASIONS)].any(axis=1)
    assert not eg.loc[hijri_days, "confirmed"].any() and not eg["founding_day"].any() and eg["ramadan"].any()
    sa = occ.occasion_frame(date(2027, 1, 1), date(2027, 12, 31), "SA", day, payday_day=27)
    assert sa["payday"].any() and not occ.occasion_frame(day, day + timedelta(days=40), "SA", day)["payday"].any()
    inside = occ.spans(sa, within=(date(2027, 2, 9), date(2027, 2, 12)))
    assert inside and all(s.start <= date(2027, 2, 12) and s.end >= date(2027, 2, 9) for s in inside)


def test_a_fixed_date_occasion_is_never_called_expected_for_a_moon_sighting() -> None:
    frame = occ.occasion_frame(date(2027, 1, 1), date(2027, 12, 31), "SA", date(2026, 12, 1))
    fixed = {s.key: s for s in occ.spans(frame)}
    assert fixed["national_day"].confirmed  # a fixed date: not moved by a sighting
    assert not fixed["ramadan"].confirmed
