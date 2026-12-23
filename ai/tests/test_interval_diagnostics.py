"""Phase 8: interval diagnostics (engines/forecast/interval_diagnostics.py). SYNTHETIC rows with known properties: each
verdict, the row statuses, the groups, the cluster bootstrap. The interval algorithm itself is not touched."""

from __future__ import annotations

from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest

from engines.forecast import interval_diagnostics as idg


def _rows(
    branches: int = 12, origins: int = 10, actual_factor=None, half_width: float = 0.128, seed: int = 1
) -> pd.DataFrame:
    """Weekly origins, 14-day horizons. actual = point * (1 + e), e ~ N(0, 0.1): a +/-12.8% interval covers 80%."""
    rng = np.random.default_rng(seed)
    out = []
    for b in range(branches):
        level = 1000.0 * (1 + b)
        for o in range(origins):
            origin = date(2026, 1, 4) + timedelta(weeks=o)
            for h in range(1, 15):
                point = level
                e = rng.normal(0, 0.1)
                actual = point * (actual_factor if actual_factor is not None else 1.0) * (1 + e)
                out.append(dict(branch_id=f"b{b:02d}", origin=origin, date=origin + timedelta(days=h), horizon=h,
                                point=point, lower=point * (1 - half_width), upper=point * (1 + half_width),
                                actual=actual))  # fmt: skip
    return pd.DataFrame(out)


def test_well_calibrated_intervals_are_called_calibrated_and_the_interval_holds_the_level():
    t = idg.diagnose(_rows())
    a = t["all"].iloc[0]
    assert a["verdict"] == "calibrated" and abs(a["coverage"] - 0.8) < 0.03
    assert a["coverage_ci_low"] <= 0.8 <= a["coverage_ci_high"]
    assert a["branches"] == 12 and a["origins"] == 10 and a["rows_scored"] == 12 * 10 * 14
    assert abs(a["above_upper"] - a["below_lower"]) < 0.03  # symmetric misses


@pytest.mark.parametrize(
    ("factor", "half_width", "expected"),
    [(1.3, 0.128, "under_forecast"), (0.7, 0.128, "over_forecast"), (1.0, 0.03, "too_narrow"), (1.0, 0.6, "too_wide")],
)
def test_each_failure_mode_gets_its_verdict(factor, half_width, expected):
    a = idg.diagnose(_rows(actual_factor=factor, half_width=half_width))["all"].iloc[0]
    assert a["verdict"] == expected


def test_rows_without_actual_interval_or_trading_are_counted_apart_never_in_coverage():
    r = _rows(branches=2, origins=3)
    r.loc[0:4, "actual"] = np.nan  # not known yet / missing / partial
    r.loc[5:9, ["lower", "upper"]] = np.nan  # the branch published no interval
    r["day_status"] = "expected_open"
    r.loc[10:11, ["point", "lower", "upper"]] = 0.0
    r.loc[10:11, "day_status"] = "declared_closed"  # a closure comes from the declared status, never from a 0 alone
    a = idg.diagnose(r)["all"].iloc[0]
    assert (a["rows_no_actual"], a["rows_no_interval"], a["rows_closed"]) == (5, 5, 2)
    assert a["rows_scored"] == len(r) - 12


def test_groups_cover_horizon_weekday_branch_period_and_optional_columns():
    r = _rows(branches=3, origins=4).assign(segment="normal")
    r.loc[r["horizon"] > 7, "segment"] = "ramadan"
    t = idg.diagnose(r)
    assert set(t) == {"all", "horizon", "weekday", "branch_id", "segment", "period"}  # no cohort column: left out
    assert len(t["horizon"]) == 14 and set(t["segment"]["group"]) == {"normal", "ramadan"}
    assert t["horizon"]["rows_scored"].sum() == t["all"].iloc[0]["rows_scored"]


def test_the_bootstrap_resamples_branches_or_origin_blocks_and_is_deterministic():
    many = idg.prepare(_rows(branches=12))
    few = idg.prepare(_rows(branches=3))
    assert idg._cluster_key(many[many["status"] == "scored"]).nunique() == 12  # whole branches
    assert idg._cluster_key(few[few["status"] == "scored"]).nunique() == 3 * 6  # 77 target days: 6 blocks of 14
    s = many[many["status"] == "scored"]
    assert idg.coverage_interval(s) == idg.coverage_interval(s)  # fixed seed
    one = s[s["branch_id"] == "b00"]
    assert idg.coverage_interval(one[one["block"] == 0]) is None  # one cluster: no interval claimed


def test_live_accuracy_rows_can_be_diagnosed_directly():
    r = _rows(branches=2, origins=3).rename(columns={"origin": "training_cutoff"})
    t = idg.diagnose(r)
    assert t["all"].iloc[0]["rows_scored"] == len(r)
    lines = idg.explain(t)
    assert lines[0].startswith("overall: ") and "against 0.8" in lines[0]
