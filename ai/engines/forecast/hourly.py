"""Step 9: hourly profile of the daily forecast (BE_FORECAST_HOURLY=1, off by default; CHANGELOG, engine 0.13.0).

    hourly point = daily point x the branch's share of that hour on comparable days

    shares    per hour: the sum of the hour's sales over the branch's last SHARE_DAYS comparable days up to the
              cutoff, divided by those days' total (a ratio of sums; days with a total <= 0 are left out). Comparable
              days: the same weekday; with fewer than MIN_SHARE_DAYS of them, every normal day (the coarser class)
    holidays  a public-holiday day uses its weekday's normal shares (the coarser class)
    Ramadan, Eid
              only from the branch's own Ramadan / Eid days (at least MIN_SHARE_DAYS); without them, no hourly
              split for that day, with the reason (D12: the iftar and suhoor peaks cannot be guessed)

Business-date hours past midnight stay on their business date (marts). Only days and hours with data count: an hour
without sales on a day that had sales is 0 for that hour (the day is known), a day without data is never used.

Not published: the contract has no hourly points yet (C-004, pending .NET). The engine keeps them in-process for
downstream engines (`EngineOutput.data["hourly"]`) and reports in a run warning what it could do.
"""

from __future__ import annotations

import os
from collections.abc import Mapping

import pandas as pd

SHARE_DAYS = 8
MIN_SHARE_DAYS = 4
OWN_HISTORY_ONLY = ("ramadan", "eid")  # calendar_features.segment values
SPLIT_COLUMNS = ["date", "hour", "point", "basis"]  # one branch (split)
COLUMNS = ["branch_id", *SPLIT_COLUMNS]  # every branch (the engine's data["hourly"])


def enabled(env: Mapping[str, str]) -> bool:
    return env.get("BE_FORECAST_HOURLY", "0") == "1"


# OFF by default (CHANGELOG, engine 0.13.0)
ENABLED = enabled(os.environ)


def config() -> dict[str, object] | bool:
    return {"SHARE_DAYS": SHARE_DAYS, "MIN_SHARE_DAYS": MIN_SHARE_DAYS} if ENABLED else False


def _shares(table: pd.DataFrame, days: pd.Index) -> pd.Series:
    """Hour -> share over the given days of `table` (index date, columns hour, sales; NaN hour = 0 on a known day)."""
    sub = table.loc[days].fillna(0.0)
    return sub.sum() / sub.to_numpy().sum()


def hour_table(hourly: pd.DataFrame, cutoff: pd.Timestamp) -> pd.DataFrame:
    """Hourly rows (date, hour, value) up to the cutoff -> date x hour table of days with a positive total."""
    h = hourly[pd.to_datetime(hourly["date"]) <= cutoff]
    t = h.pivot_table(index=pd.to_datetime(h["date"]), columns="hour", values="value", aggfunc="sum")
    return t[t.fillna(0.0).sum(axis=1) > 0]


def split(
    daily: pd.Series, hourly: pd.DataFrame, cutoff: pd.Timestamp, segments: pd.Series | None = None
) -> tuple[pd.DataFrame, list[str]]:
    """daily: date -> forecast point; hourly: the branch's history (date, hour, value); segments: date -> segment
    for the history and the forecast days (normal / holiday_week / ramadan / eid; None: all normal).
    Returns rows (date, hour, point, basis) and the reasons for days left without an hourly split."""
    cutoff = pd.Timestamp(cutoff)
    table = hour_table(hourly, cutoff)
    seg = segments if segments is not None else pd.Series(dtype=object)
    hist_seg = seg.reindex(table.index).fillna("normal")
    normal = table.index[hist_seg.isin(["normal", "holiday_week"]).to_numpy()]
    rows, reasons = [], []
    for day, point in daily.items():
        day = pd.Timestamp(day)
        s = seg.get(day, "normal")
        if s in OWN_HISTORY_ONLY:
            own = table.index[(hist_seg == s).to_numpy()][-SHARE_DAYS:]
            if len(own) < MIN_SHARE_DAYS:
                reasons.append(f"{day.date()}: no hourly split ({s}: only {len(own)} own {s} days, need "
                               f"{MIN_SHARE_DAYS})")  # fmt: skip
                continue
            shares, basis = _shares(table, own), s
        else:
            same = normal[normal.day_of_week == day.day_of_week][-SHARE_DAYS:]
            if len(same) >= MIN_SHARE_DAYS:
                shares, basis = _shares(table, same), "weekday"
            elif len(normal) >= MIN_SHARE_DAYS:
                shares, basis = _shares(table, normal[-SHARE_DAYS:]), "all_days"
            else:
                reasons.append(f"{day.date()}: no hourly split (only {len(normal)} days with hourly data)")
                continue
        rows += [(day, int(h), float(point) * float(v), basis) for h, v in shares.items()]
    return pd.DataFrame(rows, columns=SPLIT_COLUMNS), reasons
