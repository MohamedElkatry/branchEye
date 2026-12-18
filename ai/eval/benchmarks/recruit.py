"""Recruit Restaurant Visitor Forecasting (Kaggle competition) into the canonical daily frame.

INTERNAL EVALUATION ONLY: never ship a model trained on it, never show its numbers to a client (Mohamed, 16 Dec
2026). 829 Japanese restaurants (AirREGI), daily visitors 2016-01-01 to 2017-04-22.
    orders     = visitors. The data has customer counts, not orders, and no money: net_sales and aov are NaN
    holidays   = date_info.csv rows with holiday_flg = 1. Weekend days are flagged only when they are real holidays
                 (9 of 148, e.g. National Foundation Day 2017-02-11, Showa Day 2017-04-29), so all flags count
A closed or unrecorded day has no row: unknown, never 0. Rows with 0 visitors are kept and reported.
"""

from __future__ import annotations

import os
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

from eval.benchmarks.common import EXTERNAL, Benchmark, Split, quality_report, validate_daily

NAME = "recruit"
TENANT = "public-recruit"
DEFAULT_DIR = EXTERNAL / "recruit"
SPLIT = Split(dev_end=date(2016, 12, 31), test_start=date(2017, 1, 1), test_end=date(2017, 4, 22))


def data_dir() -> Path:
    return Path(os.getenv("BE_RECRUIT_DIR") or DEFAULT_DIR)


def available() -> bool:
    return (data_dir() / "air_visit_data.csv").exists()


def load(directory: Path | None = None) -> Benchmark:
    d = Path(directory or data_dir())
    v = pd.read_csv(d / "air_visit_data.csv")
    dup = int(v.duplicated(["air_store_id", "visit_date"]).sum())
    v = v.drop_duplicates(["air_store_id", "visit_date"], keep="last")
    daily = pd.DataFrame(
        {
            "tenant": TENANT,
            "branch_id": "recruit-" + v["air_store_id"].astype(str),
            "date": pd.to_datetime(v["visit_date"]),
            "net_sales": np.nan,
            "orders": v["visitors"].astype(float),
            "aov": np.nan,
        }
    ).sort_values(["branch_id", "date"], ignore_index=True)
    daily = validate_daily(daily)
    info = pd.read_csv(d / "date_info.csv")
    holidays = sorted(pd.to_datetime(info.loc[info["holiday_flg"] == 1, "calendar_date"]).dt.date)
    return Benchmark(
        name=NAME,
        daily=daily,
        hourly=None,
        holidays=holidays,
        split=SPLIT,
        quality={"duplicate_store_days": dup, "branches": quality_report(daily, "orders")},
        target_note="visitors, not orders",
    )
