"""Sandwich Analytics Part II (Mendeley Data, DOI 10.17632/bfkvybtpj6.2, CC BY 4.0) into the canonical frames.

10 quick-service sandwich shops (US, pseudonymised locations), 2012-04-01 to 2013-03-24, one row per receipt.
Definitions, checked on the real files (docs/plans/FORECAST_COMPLETE.md, step 1):
    net_sales  Sub_Total - Discount_Amt, sales tax excluded (Total = Sub_Total + Tax - Discount_Amt on every row)
    orders     receipts with Return = 0. Return receipts carry negative amounts: in net_sales, not in orders
    hour       from Start_Time (business date = Date as recorded)
Money comes from Receipt.csv only: about a third of receipts have no item lines and item sums often differ from
Sub_Total (reported in the quality report). A day without receipts has no row: unknown, never 0.
"""

from __future__ import annotations

import os
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

from eval.benchmarks.common import (
    DAILY_COLUMNS,
    EXTERNAL,
    HOURLY_COLUMNS,
    Benchmark,
    Split,
    quality_report,
    validate_daily,
    with_aov,
)

NAME = "sandwich"
TENANT = "public-sandwich"
DEFAULT_DIR = EXTERNAL / "sandwich"
SPLIT = Split(dev_end=date(2012, 12, 31), test_start=date(2013, 1, 1), test_end=date(2013, 3, 24))
# US federal holidays, Apr 2012 - Mar 2013 (U.S. Office of Personnel Management, federal holidays list)
US_FEDERAL_HOLIDAYS = [
    date(2012, 5, 28),  # Memorial Day
    date(2012, 7, 4),  # Independence Day
    date(2012, 9, 3),  # Labor Day
    date(2012, 10, 8),  # Columbus Day
    date(2012, 11, 12),  # Veterans Day (observed)
    date(2012, 11, 22),  # Thanksgiving Day
    date(2012, 12, 25),  # Christmas Day
    date(2013, 1, 1),  # New Year's Day
    date(2013, 1, 21),  # Martin Luther King Jr. Day
    date(2013, 2, 18),  # Washington's Birthday
]


def data_dir() -> Path:
    return Path(os.getenv("BE_SANDWICH_DIR") or DEFAULT_DIR)


def available() -> bool:
    return all((data_dir() / f).exists() for f in ("Receipt.csv", "Item_on_receipt.csv"))


def _totals(r: pd.DataFrame, keys: list[str]) -> pd.DataFrame:
    """Net sales and orders per `keys`. A group with any receipt of unknown money has unknown net sales, never a
    partial or zero sum."""
    g = r.groupby(keys)
    out = g.agg(net_sales=("net", "sum"), orders=("order", "sum")).reset_index()
    out.loc[g["net"].apply(lambda s: s.isna().any()).to_numpy(), "net_sales"] = np.nan
    return out


def weather(directory: Path | None = None) -> dict[str, pd.DataFrame]:
    """Daily weather per store (engines/forecast/weather.py) from hourly_weather.csv (NOAA hourly readings, in the
    same CC BY 4.0 dataset) at the station SA1_AppWichStoreAttributes.csv names for the store."""
    from engines.forecast.weather import daily_from_hourly

    d = Path(directory or data_dir())
    w = pd.read_csv(d / "hourly_weather.csv", encoding="utf-8-sig")
    w = w.assign(date=pd.to_datetime(w["Date"], format="%m/%d/%y"), hour=w["Hour"], temp=w["Air_Temp"])
    w = w.assign(precip=w["Precip_1hr"])
    stores = pd.read_csv(d / "SA1_AppWichStoreAttributes.csv", encoding="utf-8-sig")
    by_station = {s: daily_from_hourly(g) for s, g in w.groupby("Weather_Station")}
    pairs = zip(stores["Store_Num"], stores["Store_Weather_Station"], strict=True)
    return {f"sandwich-{n}": by_station[s] for n, s in pairs}


def load(directory: Path | None = None) -> Benchmark:
    d = Path(directory or data_dir())
    r = pd.read_csv(d / "Receipt.csv", encoding="utf-8-sig", dtype={"Receipt_ID": str})
    items = pd.read_csv(d / "Item_on_receipt.csv", encoding="utf-8-sig", usecols=["Receipt_ID"], dtype=str)
    r = r.assign(
        branch_id="sandwich-" + r["Store_Num"].astype(str),
        date=pd.to_datetime(r["Date"], format="%m/%d/%y"),
        hour=pd.to_datetime(r["Start_Time"], format="%H:%M").dt.hour,
        net=r["Sub_Total"].astype(float) - r["Discount_Amt"].astype(float),  # NaN if either is blank: unknown
        order=(r["Return"] == 0).astype(int),
    )
    key = ["branch_id", "date"]
    daily = _totals(r, key)
    daily = with_aov(daily.assign(tenant=TENANT, orders=daily["orders"].astype(float)))
    daily = validate_daily(daily[DAILY_COLUMNS])
    hourly = _totals(r, [*key, "hour"]).assign(tenant=TENANT)[HOURLY_COLUMNS]
    with_items = r["Receipt_ID"].isin(set(items["Receipt_ID"]))
    quality = {
        "receipts": int(len(r)),
        "returns": int((r["Return"] == 1).sum()),
        "receipts_missing_money": int(r["net"].isna().sum()),
        "duplicate_receipt_ids": int(r["Receipt_ID"].duplicated().sum()),
        "receipts_without_items": int((~with_items).sum()),
        "receipts_before_6am": int((r["hour"] < 6).sum()),
        "branches": quality_report(daily, "net_sales"),
    }
    return Benchmark(
        name=NAME,
        daily=daily,
        hourly=hourly,
        holidays=US_FEDERAL_HOLIDAYS,
        split=SPLIT,
        quality=quality,
        target_note="net sales excluding sales tax, USD",
    )
