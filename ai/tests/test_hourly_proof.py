"""eval/hourly_proof.py on SYNTHETIC data: the mechanics (split, seasonal naive, slots), not accuracy."""

from __future__ import annotations

import pandas as pd

from eval import hourly_proof as proof


def test_split_matches_a_stable_profile_better_than_last_weeks_noise() -> None:
    days = pd.date_range("2024-01-01", "2024-03-31")
    rows = []
    for d in days:
        noise = 2.0 if d == pd.Timestamp("2024-03-25") else 1.0  # a strange Monday just before the origin
        rows += [("s", d, 9, 20.0 * noise), ("s", d, 12, 50.0), ("s", d, 18, 30.0)]
    hourly = pd.DataFrame(rows, columns=["branch_id", "date", "hour", "net_sales"])
    origin = pd.Timestamp("2024-03-28")
    daily = pd.DataFrame({"branch_id": "s", "origin": origin, "date": [pd.Timestamp("2024-04-01")], "point": [100.0]})
    hourly = pd.concat([hourly, pd.DataFrame([("s", pd.Timestamp("2024-04-01"), h, v)
                                              for h, v in ((9, 20.0), (12, 50.0), (18, 30.0))],
                                             columns=hourly.columns)])  # fmt: skip
    scored = proof.score(daily, hourly, pd.Timestamp("2024-12-31"))
    assert len(scored) == 3
    s = proof.summarize(scored).set_index("hour")
    assert s.loc[9, "ratio"] < 1  # last Monday's 9 o'clock spike misleads seasonal naive, not the 8-day share
