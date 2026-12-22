"""Regression tests for the independent review of fix/pre-launch-hardening (22 Dec 2026). Each reproduces a reviewer's
scenario that failed before the fix. SYNTHETIC data. (Findings 1 and 3, two sales sources, are pinned in
tests/test_forecast_day_states.py.)"""

from __future__ import annotations

from datetime import date, datetime, time, timezone
from zoneinfo import ZoneInfo

import pandas as pd
import pytest

from engines.forecast import promotions as pr
from engines.forecast import schedules as sc

pytest.importorskip("statsmodels")
MODELS = ("naive", "seasonal_naive", "weekday_mean_4w")


def _run(snap):
    from engines.base import RunContext
    from engines.forecast.engine import ForecastEngine
    from engines.forecast.models import CANDIDATES

    engine = ForecastEngine()
    engine.evaluated_models = tuple(CANDIDATES[n] for n in MODELS)
    return engine.run(RunContext(run_id="r", snapshot=snap, outputs={}))


def _with_future_line(data_until: date | None):
    """3 synthetic branches; one line dated 30 days after the last real day (a wrong device clock)."""
    from contracts.data import Capabilities, DataSource
    from data.snapshot import Snapshot
    from eval.runtime_scale import synthetic_snapshot

    snap = synthetic_snapshot(branches=3, days=120)
    lines = snap.tables["sales-lines"]
    bad = lines.iloc[[0]].assign(line_id="bogus", business_date=pd.Timestamp("2026-12-30"))
    sources = [DataSource(source_id="pos", branch_ids=["br000", "br001", "br002"], capabilities=["sales"],
                          data_until=data_until)]  # fmt: skip
    caps = Capabilities(tenant_id="t", available=["sales"], sources=sources, data_origin="synthetic")
    branches = pd.DataFrame([dict(branch_id=b, name=b, source_id="pos") for b in ("br000", "br001", "br002")])
    tables = {**snap.tables, "sales-lines": pd.concat([lines, bad], ignore_index=True), "branches": branches}
    return Snapshot("s", caps, tables, snap.quality)


@pytest.mark.parametrize("data_until", [None, date(2026, 11, 30)])
def test_one_future_dated_line_never_skips_the_other_branches(data_until):
    """Finding 2: the snapshot's last day became 30 Dec, so every branch was "30 days behind" and excluded."""
    out = _run(_with_future_line(data_until))
    served = [b for b in out.result["branches"] if b["status"] != "excluded"]
    assert len(served) == 3 and len(out.result["points"]) == 3 * 14
    if data_until is not None:  # confirmed: the stray day is partial, every branch starts from 30 Nov
        assert {b["training_cutoff"] for b in out.result["branches"]} == {"2026-11-30"}


def test_a_newer_schedule_version_supersedes_an_open_ended_older_one():
    """Finding 4: v1 closed on Sundays (open-ended), v2 ends it on 28 Feb, v3 opens every day from 1 Mar."""

    def week(v, eff, pub, closed, to=None):
        return [dict(branch_id="b1", schedule_version=v, effective_from=eff, effective_to=to, published_at=pub,
                     weekday=w, open=w not in closed) for w in range(7)]  # fmt: skip

    rows = pd.DataFrame(week("v1", "2026-01-01", "2025-12-20T10:00:00+03:00", (6,))
                        + week("v2", "2026-01-01", "2026-02-20T10:00:00+03:00", (6,), to="2026-02-28")
                        + week("v3", "2026-03-01", "2026-02-20T10:00:00+03:00", ()))  # fmt: skip
    out, warnings = sc.closures_from_tables(rows, None, until=date(2026, 3, 31))
    days = [c.day for c in out["b1"]]
    assert warnings == [] and max(days) == date(2026, 2, 22)  # no March Sunday stays closed
    assert len([d for d in days if d.month == 1]) == 4  # January Sundays still closed (v1, then v2)


def test_publication_times_become_business_dates_in_the_branch_zone():
    """Finding 5: 22:30 UTC on 1 Mar is 01:30 on 2 Mar in Riyadh: not known at the 1 Mar origin."""
    rows = pd.DataFrame([dict(branch_id="b1", closure_id="c1", version=1, date="2026-03-10", kind="closed",
                              declared_on="2026-03-01T22:30:00+00:00", status="active")])  # fmt: skip
    riyadh, _ = sc.closures_from_tables(None, rows, until=date(2026, 3, 31), zones={"b1": "Asia/Riyadh"})
    utc, _ = sc.closures_from_tables(None, rows, until=date(2026, 3, 31))
    assert riyadh["b1"][0].declared_on == date(2026, 3, 2) and utc["b1"][0].declared_on == date(2026, 3, 1)
    promo = pd.DataFrame([dict(promotion_id="p1", version=1, branch_ids=None, business_date_from="2026-12-02",
                               business_date_to="2026-12-03", status="planned",
                               published_at="2026-11-30T22:00:00+00:00")])  # fmt: skip  # 01:00 on 1 Dec in Riyadh
    parsed, _ = pr.parse(promo)
    end_of_day = datetime.combine(date(2026, 11, 30), time.max)
    riyadh_zone = ZoneInfo("Asia/Riyadh")
    window = (date(2026, 12, 2), date(2026, 12, 3))
    in_riyadh = pr.daily_inputs(parsed, "b1", *window, end_of_day.replace(tzinfo=riyadh_zone), zone=riyadh_zone)
    in_utc = pr.daily_inputs(
        parsed, "b1", date(2026, 12, 2), date(2026, 12, 3), end_of_day.replace(tzinfo=timezone.utc)
    )
    assert in_riyadh["promotion"].sum() == 0  # published after the Riyadh branch's 30 Nov ended
    assert in_utc["promotion"].sum() == 2


def test_the_hijri_policy_is_in_the_config_hash_with_the_calendar_switch_off(monkeypatch):
    """Finding 6: the pooled model uses the Hijri country list whatever BE_FORECAST_CALENDAR says."""
    from engines.forecast import calendar_features as cf
    from engines.forecast import versioning

    assert cf.CALENDAR is False
    before = versioning.config_hash()
    monkeypatch.setattr(cf, "HIJRI_COUNTRIES", cf.HIJRI_COUNTRIES - {"JO"})
    assert versioning.config_hash() != before
    assert versioning.config()["calendar_policy"]["announcements_for"] == ["SA"]
