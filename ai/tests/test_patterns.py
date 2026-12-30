"""Patterns (C-067). SYNTHETIC data (multi-POS mock): the mechanics, checked against a manual pivot."""

from __future__ import annotations

import pandas as pd
import pytest

from contracts.planned_results import PatternsResult
from engines.base import RunContext
from engines.patterns import engine as pe
from tests import test_alerts as t


@pytest.fixture(scope="module")
def snap():
    return t._snap(None, days=120)


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setenv("BE_PATTERNS", "1")


def _run(snap):
    ctx = RunContext(run_id="r", snapshot=snap, outputs={})
    return ctx, pe.PatternsEngine().run(ctx)


def test_off_by_default(snap, monkeypatch) -> None:
    monkeypatch.delenv("BE_PATTERNS", raising=False)
    _, out = _run(snap)
    assert out.status == "skipped" and "off" in out.warnings[0] and out.result is None


def test_weekday_index_day_parts_and_products_match_a_manual_pivot(snap, on) -> None:
    ctx, out = _run(snap)
    res = PatternsResult.model_validate(out.result)
    assert [s.scope for s in res.scopes] == ["branch"] * 3 + ["network"]
    s = next(x for x in res.scopes if x.branch_id == "fdx:RUH-01")
    d = ctx.marts.branch_daily
    d = d[(d["branch_id"].astype(str) == "fdx:RUH-01") & d["is_final"].astype(bool) & ~d["is_missing_day"].astype(bool)]
    d = d[d["business_date"].between(pd.Timestamp(s.period.start), pd.Timestamp(s.period.end))]
    assert s.status == "available" and s.trading_days == len(d) == pe.WINDOW_DAYS
    pivot = d.groupby(d["business_date"].dt.day_of_week)["net_sales"].mean()
    for w in s.weekdays:
        assert w.net_sales_per_day == pytest.approx(pivot[w.dow], abs=0.01)
        assert w.index_pct == pytest.approx(pivot[w.dow] / d["net_sales"].mean() * 100, abs=0.1)
    assert s.strongest_dow == int(pivot.idxmax()) and s.weakest_dow == int(pivot.idxmin())
    assert sum(p.share_pct for p in s.day_parts) == pytest.approx(100, abs=0.5)
    line = ctx.marts.sales
    line = line[
        (line["branch_id"].astype(str) == "fdx:RUH-01")
        & line["business_date"].between(pd.Timestamp(s.period.start), pd.Timestamp(s.period.end))
    ]
    best = line.groupby("product_id")["net_amount"].sum().sort_values(ascending=False).head(3)
    assert [p.key for p in s.top_products] == [str(k) for k in best.index]
    assert s.top_products_share_pct == pytest.approx(best.sum() / line["net_amount"].sum() * 100, abs=0.1)


def test_a_short_history_says_not_enough_data(on) -> None:
    _, out = _run(t._snap(None, days=20))
    res = PatternsResult.model_validate(out.result)
    assert {s.status for s in res.scopes} == {"not_enough_data"}
    assert all(s.weekdays == [] and s.top_products_share_pct is None for s in res.scopes)  # nothing invented


def test_the_day_parts_cover_every_hour() -> None:
    assert {pe.day_part(h) for h in range(24)} == set(pe.DAY_PARTS)


def _frame(start: str, end: str, boost) -> pd.DataFrame:
    days = pd.date_range(start, end)
    return pd.DataFrame({"branch_id": "B", "business_date": days,
                         "net_sales": [100.0 * boost(d) for d in days]})  # fmt: skip


def test_ramadan_is_read_from_the_calendar_for_any_year() -> None:
    """A past Ramadan (here 2023, then 2025: the calendar tables, not a date in the code) sold 50% above normal."""
    from engines.forecast.calendar_features import day_flags
    from engines.forecast.closures import BranchMeta

    for year in (2023, 2025):
        meta = BranchMeta(country="SA")
        flags = day_flags(meta, pd.Timestamp(f"{year}-01-01"), pd.Timestamp(f"{year}-06-30"))
        ramadan = {d for d, (ev, _s) in flags.items() if "ramadan" in ev}
        assert 28 <= len(ramadan) <= 31
        frame = _frame(f"{year}-01-01", f"{year}-06-30", lambda d, r=ramadan: 1.5 if d.date() in r else 1.0)
        got = {o.occasion: o for o in pe.PatternsEngine._occasions(["B"], frame, {"B": "SA"})}
        assert got["ramadan"].vs_normal_pct == pytest.approx(50.0, abs=0.5) and got["ramadan"].days == len(ramadan)


def test_no_country_or_no_past_occasion_gives_no_occasion_reading() -> None:
    frame = _frame("2023-01-01", "2023-02-28", lambda d: 1.0)  # no Ramadan inside: nothing is guessed
    assert pe.PatternsEngine._occasions(["B"], frame, {"B": "SA"}) == []
    assert pe.PatternsEngine._occasions(["B"], frame, {"B": None}) == []


def test_no_calendar_date_is_written_in_the_engine() -> None:
    import re
    from pathlib import Path

    src = Path(pe.__file__).read_text(encoding="utf-8")
    assert not re.search(r"20[2-3]\d-\d\d-\d\d|date\(20[2-3]\d", src)
