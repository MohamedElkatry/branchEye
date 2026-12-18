"""Shared pieces of the public forecast benchmarks (docs/plans/FORECAST_COMPLETE.md, step 1).

Every number these benchmarks produce is "public benchmark, not client accuracy". The data lives in
data/external/<dataset>/ (git-ignored; licences and checksums in data/external/SOURCES.md).

Canonical daily frame, one row per (tenant, branch_id, date) that HAS data. A day without data has no row: it is
unknown, never 0. Money that a source doesn't carry (e.g. Recruit) is NaN.
    tenant, branch_id, date, net_sales, orders, aov      (aov = net_sales / orders; NaN without orders)
Canonical hourly frame: tenant, branch_id, date, hour, net_sales, orders.
"""

from __future__ import annotations

import os
import random
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Literal

import numpy as np
import pandas as pd

from engines.forecast.backtest import HORIZON_DAYS, ORIGIN_STEP_DAYS, plan_origins  # the engine's own horizon, step

ROOT = Path(__file__).resolve().parents[2]
# BE_EXTERNAL_DIR lets a git worktree (step 12 before run) use the main checkout's data and results
EXTERNAL = Path(os.environ["BE_EXTERNAL_DIR"]) if os.getenv("BE_EXTERNAL_DIR") else ROOT / "data" / "external"
Part = Literal["dev", "test"]
LABEL = "public benchmark, not client accuracy"
SKIP_REASON = "external benchmark data not present (data/external)"

DAILY_COLUMNS = ["tenant", "branch_id", "date", "net_sales", "orders", "aov"]
HOURLY_COLUMNS = ["tenant", "branch_id", "date", "hour", "net_sales", "orders"]


def _min_history_days() -> int:
    """Days of history from which the engine can backtest (one selection and one holdout fold), read from
    engines/forecast/backtest.plan_origins itself so the two can never drift apart."""
    first = pd.Timestamp("2000-01-01")
    for n in range(1, 3651):
        if plan_origins(first, first + pd.Timedelta(days=n - 1)) is not None:
            return n
    raise RuntimeError("plan_origins never returns a plan within 10 years of history")


MIN_HISTORY_DAYS = _min_history_days()


class BenchmarkDataError(ValueError):
    """A loader produced a frame that breaks the canonical schema."""


@dataclass(frozen=True)
class Split:
    """Fixed before any result exists (rule 7). Development forecasts end by dev_end; the test window
    runs once per frozen engine key (before, after), at step 12."""

    dev_end: date
    test_start: date
    test_end: date


@dataclass
class Benchmark:
    name: str
    daily: pd.DataFrame
    hourly: pd.DataFrame | None
    holidays: list[date]
    split: Split
    quality: dict[str, Any]
    target_note: str = ""  # e.g. "visitors, not orders"


def with_aov(daily: pd.DataFrame) -> pd.DataFrame:
    orders = daily["orders"].astype(float)
    aov = daily["net_sales"].astype(float) / orders.where(orders > 0)
    return daily.assign(aov=aov)


def validate_daily(daily: pd.DataFrame) -> pd.DataFrame:
    missing = [c for c in DAILY_COLUMNS if c not in daily.columns]
    if missing:
        raise BenchmarkDataError(f"missing columns {missing}")
    if daily.duplicated(["tenant", "branch_id", "date"]).any():
        raise BenchmarkDataError("duplicate (tenant, branch_id, date) rows")
    if not pd.api.types.is_datetime64_any_dtype(daily["date"]):
        raise BenchmarkDataError("date must be a datetime column")
    if (daily["orders"].dropna() < 0).any():
        raise BenchmarkDataError("negative orders")
    expected, aov = with_aov(daily)["aov"], daily["aov"]
    known = expected.notna()
    if (known != aov.notna()).any() or not np.allclose(expected[known], aov[known], rtol=1e-9, atol=1e-9):
        raise BenchmarkDataError("aov must equal net_sales / orders (NaN without orders)")
    return daily


def quality_report(daily: pd.DataFrame, value: str) -> dict[str, dict[str, Any]]:
    """Per branch: data window, days with data, missing days inside the window, zero and negative days."""
    out: dict[str, dict[str, Any]] = {}
    for bid, g in daily.groupby("branch_id"):
        first, last = g["date"].min(), g["date"].max()
        span = (last - first).days + 1
        v = g[value]
        out[str(bid)] = {
            "first": first.date().isoformat(),
            "last": last.date().isoformat(),
            "days_with_data": int(len(g)),
            "missing_days": int(span - len(g)),
            "zero_days": int((v == 0).sum()),
            "negative_days": int((v < 0).sum()),
        }
    return out


def origins(first: date, split: Split, part: Part, step: int = ORIGIN_STEP_DAYS) -> list[date]:
    """Weekly forecast origins (the last known day) on ONE grid shared by every store, so stores are compared on the
    same dates. dev: the grid counts back from the last origin whose 14-day window ends by dev_end, down to the first
    origin with enough history for the engine to backtest. test: windows inside test_start .. test_end."""
    earliest = first + timedelta(days=MIN_HISTORY_DAYS - 1)
    if part == "dev":
        grid, o = [], split.dev_end - timedelta(days=HORIZON_DAYS)
        while o >= earliest:
            grid.append(o)
            o -= timedelta(days=step)
        return sorted(grid)
    grid, o = [], split.test_start - timedelta(days=1)
    while o <= split.test_end - timedelta(days=HORIZON_DAYS):
        grid.append(o)
        o += timedelta(days=step)
    return [o for o in grid if o >= earliest]


def sample_pair(stores: list[str], n: int, seed: int) -> tuple[list[str], list[str]]:
    """Two disjoint samples of n stores (development, test), reproducible from the seed."""
    pool = sorted(stores)
    random.Random(seed).shuffle(pool)
    if len(pool) < 2 * n:
        raise BenchmarkDataError(f"need {2 * n} stores for two samples, have {len(pool)}")
    return sorted(pool[:n]), sorted(pool[n : 2 * n])


def holiday_weeks(holidays: list[date]) -> set[tuple[int, int]]:
    return {d.isocalendar()[:2] for d in holidays}


def segment(day: date, weeks: set[tuple[int, int]]) -> str:
    """normal or holiday_week (the ISO week holding a public holiday). Ramadan and Eid: none in these datasets."""
    return "holiday_week" if day.isocalendar()[:2] in weeks else "normal"
