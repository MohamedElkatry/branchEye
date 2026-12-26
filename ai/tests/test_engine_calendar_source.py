"""P1-11 (C-063): one calendar function for the engines: no two screens disagree on the day of Eid."""

from __future__ import annotations

import inspect
from datetime import date

import pandas as pd
import pytest

from data import calendar as cal
from data import occasions as occ
from engines.anomaly import engine as anomaly


def test_calendar_for_applies_the_saudi_overrides_to_saudi_arabia_only() -> None:
    a, b = date(2024, 3, 1), date(2024, 4, 30)
    sa = occ.calendar_for(a, b, "SA", date(2024, 4, 30))
    pd.testing.assert_frame_equal(sa, cal.build_calendar(a, b, "SA", as_of=date(2024, 4, 30), overrides=cal.OVERRIDES))
    ae = occ.calendar_for(a, b, "AE", date(2024, 4, 30))
    pd.testing.assert_frame_equal(ae, cal.build_calendar(a, b, "AE", as_of=date(2024, 4, 30), overrides=None))


@pytest.mark.parametrize("country", ["SA", "AE", "EG", None])
def test_anomaly_and_occasions_agree_on_ramadan_and_eid(country, monkeypatch) -> None:
    """Both read calendar_for: change what it returns and both follow; today they list the same Ramadan days."""
    a, b = date(2024, 2, 15), date(2024, 5, 1)
    seen: list[str | None] = []
    real = occ.calendar_for

    def spy(*args, **kw):
        seen.append(args[2])
        return real(*args, **kw)

    monkeypatch.setattr(anomaly, "calendar_for", spy)
    monkeypatch.setattr(occ, "calendar_for", spy)
    _, ramadan = anomaly.calendar_info(a, b, country, b)
    frame = occ.occasion_frame(a, b, country, b)
    if country in anomaly.HIJRI:
        assert country in seen  # anomaly went through the one function
        days = {d for d in frame.index[(frame["ramadan"] | frame["ramadan_last_10"]).to_numpy()]}
        assert ramadan == days and ramadan  # the same days of Ramadan on both screens
    else:
        assert ramadan == set()
    assert seen.count(country) >= (2 if country in anomaly.HIJRI else 1)  # occasions went through it too


def test_no_engine_builds_a_calendar_by_itself_except_the_forecast_package() -> None:
    import pkgutil

    import engines

    for m in pkgutil.walk_packages(engines.__path__, "engines."):
        if m.name.startswith("engines.forecast."):
            continue  # forecast-owned: it needs its own horizon features (handoff in the audit)
        if m.ispkg:
            continue
        mod = __import__(m.name, fromlist=["x"])
        assert "build_calendar(" not in inspect.getsource(mod), f"{m.name} builds its own calendar"
