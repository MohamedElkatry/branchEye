"""The single final run on the approved holdout. Frozen procedure: docs/plans/NEW_HOLDOUT_PROPOSAL.md; guard and
files: eval/holdout.py. Written and committed before the files were opened.

    python -m eval.holdout_run          # refuses unless holdout_freeze.json names this engine's key, once

What it does, in order (protocol steps 1-8):
1. The guard checks the frozen key, that it has not run, and the published sha256 of every file.
2. Column names come from the CSV header line only; the date convention (day or month first) must put every date
   inside the documented period (January to September 2025) and only one convention may do so; amounts must parse.
   Any doubt stops the run before a metric exists (the files stay as they are, the slot is not used).
3. Daily net sales per outlet (calendar date of the timestamp), one tenant, country ID.
4. The stock benchmark harness (eval/forecast_benchmark.execute) at the engine's production defaults, weekly origins
   from 56 days of history to the last full 14-day window; Chronos-3's own forecasts are kept beside.
5. Metrics: relative MASE, WAPE micro and macro, bias, weekly WAPE, interval coverage (Phase 8 diagnostics), per
   segment (Ramadan 1446 1-29 Mar 2025, Eid al-Fitr 30 Mar-2 Apr, Eid al-Adha 6-8 Jun, by Umm al-Qura: estimates).
6. Results written once to the guard's results folder; nothing changes because of them.
"""

from __future__ import annotations

import csv
import json
from datetime import date
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from eval import holdout as ho

PERIOD = (date(2025, 1, 1), date(2025, 9, 30))  # documented by the dataset (Mendeley method note)
HISTORY_DAYS = 56
SEGMENTS = {
    "ramadan": (date(2025, 3, 1), date(2025, 3, 29)),
    "eid_al_fitr": (date(2025, 3, 30), date(2025, 4, 2)),
    "eid_al_adha": (date(2025, 6, 6), date(2025, 6, 8)),
}
NAME = "holdout"  # the harness's dataset name for this run (the folder name stays with the guard)


class FormatDoubt(ValueError):
    """The file does not match the documented format closely enough to load without looking at values."""


def map_columns(header: list[str]) -> dict[str, str | None]:
    """The timestamp, outlet, net-sales and receipt columns from the header names alone."""
    low = {h.strip().lower(): h for h in header}

    def pick(*keys: str, required: bool = True) -> str | None:
        for k in keys:
            exact = [orig for name, orig in low.items() if name == k]
            if len(exact) == 1:
                return exact[0]
            hits = [orig for name, orig in low.items() if k in name]
            if len(hits) == 1:
                return hits[0]
            if len(hits) > 1:
                raise FormatDoubt(f"several columns could be {k!r}: {hits}")
        if required:
            raise FormatDoubt(f"no column for {keys[0]!r} in {header}")
        return None

    return {
        "date": pick("date", "datetime", "time"),
        "outlet": pick("outlet", "store", "branch", required=False),
        "net": pick("net sales", "net_sales", "netsales", "net amount"),
        "receipt": pick("receipt", "transaction id", "order id", "bill", required=False),
    }


def parse_dates(values: pd.Series) -> pd.Series:
    """The one convention (ISO, day first, month first) under which every value is a date inside PERIOD."""
    lo, hi = pd.Timestamp(PERIOD[0]), pd.Timestamp(PERIOD[1]) + pd.Timedelta(days=1)

    def inside(parsed: pd.Series) -> bool:
        return bool(parsed.notna().all() and (parsed >= lo).all() and (parsed < hi).all())

    try:  # ISO 8601 (year first) is unambiguous by standard: when every value is ISO, it decides alone
        iso = pd.to_datetime(values, errors="coerce", format="ISO8601")
        if inside(iso):
            return iso
    except (ValueError, TypeError):
        pass
    fits: list[tuple[str, pd.Series]] = []
    for name, kw in (("day_first", {"dayfirst": True}), ("month_first", {})):
        try:
            parsed = pd.to_datetime(values, errors="coerce", **kw)
        except (ValueError, TypeError):
            continue
        if inside(parsed) and not any(parsed.equals(other) for _, other in fits):  # the same dates count once
            fits.append((name, parsed))
    if len(fits) != 1:
        names = [n for n, _ in fits]
        raise FormatDoubt(f"dates fit {names or 'no'} conventions inside {PERIOD}: cannot tell without looking")
    return fits[0][1]


PLAIN_NUMBER = r"-?\d+(?:\.\d+)?"


def parse_amounts(values: pd.Series) -> pd.Series:
    """Plain numbers only (an optional minus, digits, one decimal point); an accounting negative "(500)" is -500.
    Anything else (currency signs, thousands separators, decimal commas such as "Rp 1.500,00", empty or unreadable
    values) stops the run: guessing the convention could misread amounts, and a silent zero would understate sales
    (PR #2 review, 23 Dec 2026). The approved holdout's amounts were all plain numbers (checked on the saved file)."""
    if pd.api.types.is_numeric_dtype(values):
        out = values.astype(float)
        if out.isna().any():
            raise FormatDoubt(f"{int(out.isna().sum())} net sales are empty")
        return out
    text = values.astype(str).str.strip()
    negative = text.str.fullmatch(rf"\(\s*{PLAIN_NUMBER}\s*\)")
    text = text.str.replace(r"^\(\s*(.*?)\s*\)$", r"\1", regex=True)
    plain = text.str.fullmatch(PLAIN_NUMBER)
    if not plain.all():
        raise FormatDoubt(
            f"{int((~plain).sum())} net sales are not plain numbers (currency signs, thousands separators or decimal "
            "commas?): the format cannot be told without looking"
        )
    out = text.astype(float)
    return out.where(~negative, -out)


def load(folder: Path) -> Any:
    """The harness Benchmark for the holdout (daily net sales per outlet)."""
    from eval.benchmarks import common

    path = folder / "Transactions.csv"
    with open(path, newline="", encoding="utf-8-sig") as f:
        header = next(csv.reader(f))  # names only, before any value
    cols = map_columns(header)
    t = pd.read_csv(path, usecols=[c for c in cols.values() if c], encoding="utf-8-sig", dtype=str)
    day = parse_dates(t[cols["date"]]).dt.normalize()
    net = parse_amounts(t[cols["net"]])
    outlet = t[cols["outlet"]].astype(str) if cols["outlet"] else pd.Series("outlet-1", index=t.index)
    receipt = t[cols["receipt"]] if cols["receipt"] else pd.Series(range(len(t)), index=t.index)
    frame = pd.DataFrame({"branch_id": "id-" + outlet, "date": day, "net": net, "receipt": receipt})
    daily = frame.groupby(["branch_id", "date"], as_index=False).agg(net_sales=("net", "sum"),
                                                                     orders=("receipt", "nunique"))  # fmt: skip
    daily = common.validate_daily(common.with_aov(daily.assign(tenant=NAME, orders=daily["orders"].astype(float)))
                                  [common.DAILY_COLUMNS])  # fmt: skip
    first, last = daily["date"].min().date(), daily["date"].max().date()
    split = common.Split(dev_end=first, test_start=first + pd.Timedelta(days=HISTORY_DAYS).to_pytimedelta(),
                         test_end=last)  # fmt: skip
    quality = {"columns": cols, "rows": int(len(t)), "branches": common.quality_report(daily, "net_sales")}
    return common.Benchmark(name=NAME, daily=daily, hourly=None, holidays=[], split=split, quality=quality,
                            target_note="net sales, IDR (Gross Sales equals Net Sales in this dataset)")  # fmt: skip


def segment(day: pd.Timestamp) -> str:
    for name, (a, b) in SEGMENTS.items():
        if a <= day.date() <= b:
            return name
    return "normal"


def metrics(rows: pd.DataFrame, col: str) -> dict[str, float | int | None]:
    s = rows[rows["actual"].notna() & (rows["scale"] > 0) & rows["seasonal_naive"].notna()]
    if s.empty:
        return {"rows": 0}
    den = ((s["seasonal_naive"] - s["actual"]).abs() / s["scale"]).mean()
    week = s.assign(week=pd.to_datetime(s["date"]).dt.to_period("W-SUN"))
    g = week.groupby(["branch_id", "origin", "week"]).agg(n=("actual", "count"), f=(col, "sum"), a=("actual", "sum"))
    full = g[g["n"] == 7]
    per_store = [float((x[col] - x["actual"]).abs().sum() / x["actual"].abs().sum() * 100)
                 for _, x in s.groupby("branch_id") if x["actual"].abs().sum()]  # fmt: skip
    return {
        "rows": int(len(s)),
        "rel_mase": round(float(((s[col] - s["actual"]).abs() / s["scale"]).mean() / den), 4) if den else None,
        "wape_micro": round(float((s[col] - s["actual"]).abs().sum() / s["actual"].abs().sum() * 100), 2),
        "wape_macro": round(float(np.mean(per_store)), 2) if per_store else None,
        "bias_pct": round(float((s[col] - s["actual"]).sum() / s["actual"].abs().sum() * 100), 2),
        "weekly_wape": round(float((full["f"] - full["a"]).abs().sum() / full["a"].abs().sum() * 100), 2)
        if len(full) else None,
    }  # fmt: skip


def final_run(processes: int = 8) -> Path:
    from engines.forecast import interval_diagnostics as idg
    from eval import forecast_benchmark as fb

    key = fb.engine_key()
    folder = ho.open_holdout(final=True, key=key)  # refuses unless frozen, unrun and verified
    bench = load(folder)
    fb.benchmark = lambda _name: bench  # type: ignore[assignment]
    fb.COUNTRY[NAME] = "ID"
    captured: dict = {}
    real_fit = fb.fit_foundation

    def capture(frames: dict, metas: dict, origins: list) -> dict:
        fits = real_fit(frames, metas, origins)
        captured.update(fits)
        return fits

    fb.fit_foundation = capture
    stores = sorted(bench.daily["branch_id"].unique())
    rows, branches = fb.execute(NAME, "test", "net_sales", stores, processes)
    c3 = {(o, b): p for (o, m), fit in captured.items() if m == "chronos3" for b, p in fit.items()}
    rows["chronos3"] = [
        float(np.clip(c3[(o, b)][h - 1], 0, None)) if (o, b) in c3 else np.nan
        for o, b, h in zip(pd.to_datetime(rows["origin"]), rows["branch_id"], rows["horizon"], strict=True)
    ]
    rows["segment"] = pd.to_datetime(rows["date"]).map(segment)
    report: dict[str, Any] = {"engine_key": key, "dataset": ho.freeze()["dataset"], "stores": stores,
                              "origins": int(rows["origin"].nunique()), "all": {}, "segments": {}}  # fmt: skip
    for col in ("point", "seasonal_naive", "chronos3"):
        report["all"][col] = metrics(rows, col)
        report["segments"][col] = {seg: metrics(g, col) for seg, g in rows.groupby("segment")}
    report["intervals"] = idg.explain(idg.diagnose(rows))
    out = ho.results_folder(key)
    fb.write_results(out, rows, branches, bench.quality, report)
    (out / "report.json").write_text(json.dumps(report, indent=2, default=str))
    print(json.dumps(report, indent=2, default=str))
    return out


if __name__ == "__main__":
    final_run()
