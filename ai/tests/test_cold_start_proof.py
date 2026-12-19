"""eval/cold_start_proof.py on SYNTHETIC stores: the mechanics (cuts, scoring rows, the summary), not accuracy."""

from __future__ import annotations

import numpy as np
import pandas as pd

from eval import cold_start_proof as proof

WEEKLY = np.array([0.8, 0.9, 1.0, 1.0, 1.3, 1.5, 0.5])


def _stores(n: int = 4) -> dict[str, pd.Series]:
    days = pd.date_range("2023-01-01", "2023-12-31")
    rng = np.random.default_rng(0)
    return {f"s{i}": pd.Series((100 + 50 * i) * WEEKLY[days.day_of_week] * rng.normal(1, 0.1, len(days)), index=days)
            for i in range(n)}  # fmt: skip


def test_rows_cut_the_store_and_score_only_the_next_14_days() -> None:
    origin = pd.Timestamp("2023-09-30")
    rows = proof.score_origin(_stores(), origin, ks=(7, 28))
    assert set(rows["k"]) == {7, 28} and rows["store"].nunique() == 4
    assert rows["date"].min() == origin + pd.Timedelta(days=1)
    assert rows["date"].max() == origin + pd.Timedelta(days=14)


def test_a_shared_weekday_shape_beats_the_weekday_mean_of_one_noisy_week() -> None:
    rows = pd.concat([proof.score_origin(_stores(), pd.Timestamp(o), ks=(7,)) for o in ("2023-08-31", "2023-09-30")])
    s = proof.summarize(rows, n_boot=200)
    assert s.loc[0, "k_days"] == 7 and s.loc[0, "ratio_vs_weekday_mean"] < 1
    assert s.loc[0, "ratio_low"] <= s.loc[0, "ratio_vs_weekday_mean"] <= s.loc[0, "ratio_high"]
