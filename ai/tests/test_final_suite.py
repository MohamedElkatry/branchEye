"""eval/final_suite.py on SYNTHETIC result rows: the level/grain sums and the leakage rules, not accuracy."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from eval import final_suite as fs


def _rows() -> pd.DataFrame:
    rows = []
    for b, scale in (("s1", 1.0), ("s2", 2.0)):
        for h in range(1, 15):
            d = pd.Timestamp("2013-01-06") + pd.Timedelta(days=h)
            rows.append((b, pd.Timestamp("2013-01-06"), d, h, 110.0 * scale, 100.0 * scale, 90.0 * scale, 5.0))
    return pd.DataFrame(rows, columns=["branch_id", "origin", "date", "horizon", "point", "actual", "seasonal_naive",
                                       "scale"])  # fmt: skip


def test_chain_and_week_sums() -> None:
    rows = _rows()
    day = fs.level_grain(rows, "branch", "day")
    chain = fs.level_grain(rows, "chain", "day")
    week = fs.level_grain(rows, "branch", "week")
    assert day["n"] == 28 and chain["n"] == 14 and week["n"] == 4
    assert chain["wape"] == pytest.approx(10.0) and chain["bias_pct"] == pytest.approx(10.0)
    assert chain["ratio_vs_seasonal_naive"] == pytest.approx(1.0)  # +10% vs -10%


def test_point_difference_is_infinite_when_rows_do_not_match() -> None:
    a = _rows()
    assert fs.max_point_difference(a, a) == 0.0
    assert fs.max_point_difference(a, a.iloc[1:]) == np.inf


def test_leakage_rules() -> None:
    split = {"dev_end": "2012-12-31", "test_start": "2013-01-01"}
    ok = _rows()
    assert fs.leakage_rows(ok, split, "test") == []
    bad = ok.copy()
    bad.loc[0, "date"] = bad.loc[0, "origin"]
    bad.loc[1, "date"] = bad.loc[1, "origin"] + pd.Timedelta(days=20)
    problems = fs.leakage_rows(bad, split, "test")
    assert len(problems) == 2
    assert fs.leakage_rows(ok, split, "dev") == ["a development row after dev_end"]
