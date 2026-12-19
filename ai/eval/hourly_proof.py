"""Step 9 proof: the hourly split per hour slot against seasonal naive. Sandwich development windows only.

    python -m eval.hourly_proof --daily sandwich_dev_net_sales_<engine key>

The daily point comes from a saved development run of the benchmark (`--daily`, a folder under
data/external/results): the engine's published 14 days at each weekly origin. Each day is split by hour with
engines/forecast/hourly.py from the store's hourly sales up to the origin, and scored per hour slot where the day has
data, against seasonal naive per hour (the same hour on the last same weekday on or before the origin).

Every number: public benchmark, not client accuracy. Only Sandwich has sale times; the second benchmark has none.
"""

from __future__ import annotations

import argparse
import json
from datetime import UTC, datetime

import numpy as np
import pandas as pd

from eval import forecast_benchmark as fb
from eval.benchmarks.common import LABEL


def score(daily_rows: pd.DataFrame, hourly: pd.DataFrame, dev_end: pd.Timestamp) -> pd.DataFrame:
    """Rows (store, origin, date, hour, actual, split, seasonal_naive) for every scored day and hour."""
    from engines.forecast.hourly import split

    h = hourly.assign(date=pd.to_datetime(hourly["date"])).rename(columns={"net_sales": "value"})
    h = h[h["date"] <= dev_end]
    table = h.pivot_table(index=["branch_id", "date"], columns="hour", values="value", aggfunc="sum")
    out = []
    for (store, origin), g in daily_rows.groupby(["branch_id", "origin"]):
        hist = h[h["branch_id"] == store][["date", "hour", "value"]]
        daily = g.set_index("date")["point"]
        rows, _ = split(daily, hist, origin)
        if rows.empty:
            continue
        known = hist[hist["date"] <= origin]
        for day in daily.index:
            if (store, day) not in table.index or day > dev_end:
                continue
            actual = table.loc[(store, day)].fillna(0.0)  # a day with data: an hour without sales sold 0
            same = known[known["date"].dt.day_of_week == day.day_of_week]
            if same.empty:
                continue
            last = same[same["date"] == same["date"].max()].set_index("hour")["value"]
            pred = rows[rows["date"] == day].set_index("hour")["point"]
            for hour in actual.index:
                out.append((store, origin, day, int(hour), float(actual[hour]), float(pred.get(hour, 0.0)),
                            float(last.get(hour, 0.0))))  # fmt: skip
    cols = ["store", "origin", "date", "hour", "actual", "split", "seasonal_naive"]
    return pd.DataFrame(out, columns=cols)


def summarize(rows: pd.DataFrame) -> pd.DataFrame:
    def wape(g: pd.DataFrame, col: str) -> float:
        total = g["actual"].abs().sum()
        return float((g[col] - g["actual"]).abs().sum() / total * 100) if total else np.nan

    out = []
    for hour, g in rows.groupby("hour"):
        e, r = wape(g, "split"), wape(g, "seasonal_naive")
        out.append({"hour": int(hour), "rows": len(g), "share_of_sales_pct": float(g["actual"].sum()),
                    "wape_split": e, "wape_seasonal_naive": r, "ratio": e / r if r else np.nan})  # fmt: skip
    s = pd.DataFrame(out)
    s["share_of_sales_pct"] = s["share_of_sales_pct"] / s["share_of_sales_pct"].sum() * 100
    return s


def run(daily_dir: str) -> tuple[pd.DataFrame, dict]:
    b = fb.benchmark("sandwich")
    src = fb.RESULTS / daily_dir
    cfg = json.loads((src / "config.json").read_text())
    if cfg.get("part") != "dev" or cfg.get("dataset") != "sandwich":
        raise SystemExit("--daily must be a Sandwich development run")
    rows = pd.read_parquet(src / "rows.parquet")[["branch_id", "origin", "date", "point"]]
    scored = score(rows, b.hourly, pd.Timestamp(b.split.dev_end))
    summary = summarize(scored)
    trading = summary[summary["share_of_sales_pct"] >= 1.0]  # hours with at least 1% of sales
    overall = {
        "daily_from": cfg["engine_key"],
        "wape_split": float((scored["split"] - scored["actual"]).abs().sum() / scored["actual"].sum() * 100),
        "wape_seasonal_naive": float(
            (scored["seasonal_naive"] - scored["actual"]).abs().sum() / scored["actual"].sum() * 100
        ),
        "trading_slots": len(trading),
        "trading_slots_beating_seasonal_naive": int((trading["ratio"] < 1).sum()),
        "label": LABEL,
    }
    out = fb.RESULTS / f"hourly_sandwich_dev_{fb.engine_key()}"
    out.mkdir(parents=True, exist_ok=True)
    scored.to_parquet(out / "rows.parquet")
    overall["created"] = datetime.now(UTC).isoformat(timespec="seconds")
    (out / "summary.json").write_text(json.dumps({**overall, "slots": summary.to_dict("records")}, indent=1))
    return summary, overall


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--daily", required=True, help="a Sandwich dev result folder under data/external/results")
    summary, overall = run(p.parse_args().daily)
    print(fb.render_table(summary))
    print(json.dumps(overall, indent=1))


if __name__ == "__main__":
    main()
