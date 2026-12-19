"""Accuracy round 2 (D), analysis only: which day types carry the days the served forecast misses by 50% or more.

    python -m eval.big_misses --dataset sandwich|recruit --key <engine key>   (a finished dev run)

A scored row (dev window, actual > 0, seasonal naive known) is a big miss when |point - actual| / actual >= 0.5. Each
row gets every day type that applies (they overlap), from the dataset's own holiday list and its days with data:

    holiday            a holiday of the dataset's list
    day_before         the day before a holiday;  day_after   the day after one
    month_start        days 1-3 of a month;       month_end   the last 3 days of a month
    closure_nearby     the store has no data on a day within 3 days before or after (a closure or a gap)
    after_closure      the store had no data the day before
    normal             none of the above

Printed per type: share of rows, share of big misses, big-miss rate, the type's share of the big misses' absolute
error, and the rate relative to the overall rate (lift). Public benchmark, not client accuracy; prints to the
terminal only (store ids and numbers are never written to the repo).
"""

from __future__ import annotations

import argparse

import numpy as np
import pandas as pd

from eval import forecast_benchmark as fb

BIG = 0.5
NEAR_DAYS = 3
EDGE_DAYS = 3
TYPES = ("holiday", "day_before", "day_after", "month_start", "month_end", "closure_nearby", "after_closure")


def day_types(rows: pd.DataFrame, holidays: list, series: dict[str, pd.Series]) -> pd.DataFrame:
    hol = pd.DatetimeIndex(pd.to_datetime(list(holidays)))
    d = pd.to_datetime(rows["date"])
    out = pd.DataFrame(index=rows.index)
    out["holiday"] = d.isin(hol)
    out["day_before"] = (d + pd.Timedelta(days=1)).isin(hol)
    out["day_after"] = (d - pd.Timedelta(days=1)).isin(hol)
    out["month_start"] = d.dt.day <= EDGE_DAYS
    out["month_end"] = d.dt.day > d.dt.days_in_month - EDGE_DAYS
    near = np.zeros(len(rows), dtype=bool)
    after = np.zeros(len(rows), dtype=bool)
    for bid, idx in rows.groupby("branch_id").groups.items():
        have = set(series[str(bid)].index)
        dates = d.loc[idx]
        first, last = min(have), max(have)

        def gap(day: pd.Timestamp, first: pd.Timestamp = first, last: pd.Timestamp = last, have: set = have) -> bool:
            return first <= day <= last and day not in have

        pos = rows.index.get_indexer(idx)
        near[pos] = [any(gap(t + pd.Timedelta(days=k)) for k in range(-NEAR_DAYS, NEAR_DAYS + 1) if k) for t in dates]
        after[pos] = [gap(t - pd.Timedelta(days=1)) for t in dates]
    out["closure_nearby"], out["after_closure"] = near, after
    out["normal"] = ~out[list(TYPES)].any(axis=1)
    return out


def table(rows: pd.DataFrame, types: pd.DataFrame) -> pd.DataFrame:
    ape = (rows["point"] - rows["actual"]).abs() / rows["actual"]
    big = ape >= BIG
    err = (rows["point"] - rows["actual"]).abs()
    rate = float(big.mean())
    out = []
    for t in (*TYPES, "normal"):
        m = types[t]
        out.append(
            {
                "type": t,
                "rows_%": 100 * m.mean(),
                "big_misses_%": 100 * (m & big).sum() / big.sum(),
                "big_rate_%": 100 * big[m].mean() if m.any() else np.nan,
                "big_error_%": 100 * err[m & big].sum() / err[big].sum(),
                "lift": big[m].mean() / rate if m.any() and rate else np.nan,
            }
        )
    res = pd.DataFrame(out).set_index("type")
    res.loc["all"] = [100.0, 100.0, 100 * rate, 100.0, 1.0]
    return res


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--dataset", choices=sorted(fb.LOADERS), required=True)
    p.add_argument("--key", required=True)
    a = p.parse_args()
    target = fb.PRIMARY_TARGET[a.dataset]
    rows = pd.read_parquet(fb.result_dir(a.dataset, "dev", target, a.key) / "rows.parquet")
    rows = rows[rows["actual"].notna() & (rows["actual"] > 0) & rows["seasonal_naive"].notna()].reset_index(drop=True)
    b = fb.benchmark(a.dataset)
    types = day_types(rows, b.holidays, fb.store_series(b, target))
    print(f"{a.dataset} dev {a.key}: {len(rows)} scored rows (public benchmark, not client accuracy)")
    print(table(rows, types).round(2).to_string())


if __name__ == "__main__":
    main()
