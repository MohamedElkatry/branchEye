"""Step 8 proof: how good is the cold start for a branch that opened k days ago? Development windows only.

    python -m eval.cold_start_proof --dataset sandwich
    python -m eval.cold_start_proof --dataset recruit

At every development origin of the public benchmark, each store in turn is treated as if it had opened K days
before the origin (only its last K days are kept); the other stores keep their history up to the origin. Three
forecasts of its next 14 days are scored where an actual exists:

    cold_start      engines/forecast/cold_start.py: own level x the median weekday profile of the other stores
    weekday_mean    the mean of each weekday over the K days (the plan's "simple alternative"; NaN for a weekday
                    without data, so that day is not scored for any of the three)
    seasonal_naive  the last value of the same weekday

The ratio is the cold start's absolute error over the weekday mean's on the same days (below 1 = better), with a
95% bootstrap over stores. Results (rows with actuals) go to data/external/results (git-ignored).
Every number: public benchmark, not client accuracy. The test windows are never read here.
"""

from __future__ import annotations

import argparse
import json
import warnings
from datetime import UTC, datetime

import numpy as np
import pandas as pd

from eval import forecast_benchmark as fb
from eval.benchmarks import common
from eval.benchmarks.common import LABEL

KS = (7, 14, 28, 42)


def store_shapes(series: dict[str, pd.Series], origin: pd.Timestamp) -> dict[str, np.ndarray]:
    from engines.forecast.cold_start import _shape

    out = {}
    for s, y in series.items():
        shape = _shape(y, origin)
        if shape is not None:
            out[s] = shape
    return out


def score_origin(series: dict[str, pd.Series], origin: pd.Timestamp, ks: tuple[int, ...] = KS) -> pd.DataFrame:
    """Rows (store, origin, k, date, actual, cold_start, weekday_mean, seasonal_naive) at one origin."""
    from engines.forecast.baselines import InsufficientHistory
    from engines.forecast.cold_start import HORIZON, _median, forecast

    shapes = store_shapes(series, origin)
    rows = []
    days = pd.date_range(origin + pd.Timedelta(days=1), periods=HORIZON)
    for s, y in series.items():
        actual = y.reindex(days)
        if actual.isna().all():
            continue
        others = [v for k, v in shapes.items() if k != s]
        if not others:
            continue
        shape = _median(others)  # the engine's own profile rule (NaN-aware median, mean 1)
        if shape is None:
            continue
        closed = [d for d in range(7) if np.isnan(shape[d])]  # weekdays no other store trades
        for k in ks:
            cut = y[(y.index <= origin) & (y.index > origin - pd.Timedelta(days=k))].dropna()
            if cut.empty:
                continue
            try:
                cold = forecast(cut, shape, origin, HORIZON, closed=closed)["point"].to_numpy()
            except InsufficientHistory:
                continue
            by_wd = cut.groupby(cut.index.day_of_week).mean()
            wmean = by_wd.reindex(days.day_of_week).to_numpy()
            last = cut.groupby(cut.index.day_of_week).last().reindex(days.day_of_week).to_numpy()
            for d, a, c, w, n in zip(days, actual.to_numpy(), cold, wmean, last, strict=True):
                if np.isfinite(a) and np.isfinite(w) and np.isfinite(n):
                    rows.append((s, origin, k, d, a, c, w, n))
    cols = ["store", "origin", "k", "date", "actual", "cold_start", "weekday_mean", "seasonal_naive"]
    return pd.DataFrame(rows, columns=cols)


def summarize(rows: pd.DataFrame, seed: int = fb.SAMPLE_SEED, n_boot: int = fb.BOOTSTRAP) -> pd.DataFrame:
    out = []
    for k, g in rows.groupby("k"):
        err = {m: (g[m] - g["actual"]).abs() for m in ("cold_start", "weekday_mean", "seasonal_naive")}
        total = g["actual"].abs().sum()
        per = pd.DataFrame({m: e.groupby(g["store"]).sum() for m, e in err.items()})
        rng = np.random.default_rng(seed)
        picks = rng.integers(0, len(per), size=(n_boot, len(per)))
        c, w = per["cold_start"].to_numpy(), per["weekday_mean"].to_numpy()
        boot = c[picks].sum(1) / w[picks].sum(1)
        lo, hi = np.percentile(boot, [2.5, 97.5])
        out.append(
            {
                "k_days": int(k),
                "rows": len(g),
                "stores": g["store"].nunique(),
                "wape_cold_start": float(err["cold_start"].sum() / total * 100),
                "wape_weekday_mean": float(err["weekday_mean"].sum() / total * 100),
                "wape_seasonal_naive": float(err["seasonal_naive"].sum() / total * 100),
                "ratio_vs_weekday_mean": float(err["cold_start"].sum() / err["weekday_mean"].sum()),
                "ratio_low": float(lo),
                "ratio_high": float(hi),
                "ratio_vs_seasonal_naive": float(err["cold_start"].sum() / err["seasonal_naive"].sum()),
                "bias_cold_start_pct": float((g["cold_start"] - g["actual"]).sum() / total * 100),
            }
        )
    return pd.DataFrame(out)


def run(name: str) -> pd.DataFrame:
    b = fb.benchmark(name)
    stores = fb.stores_for(name, "dev")
    full = fb.store_series(b, fb.PRIMARY_TARGET[name])
    series = {s: full[s][full[s].index <= pd.Timestamp(b.split.dev_end)].dropna() for s in stores}  # dev only
    first = min(v.index.min() for v in series.values()).date()
    origins = [pd.Timestamp(o) for o in common.origins(first, b.split, "dev")]
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        rows = pd.concat([score_origin(series, o) for o in origins], ignore_index=True)
    if rows["date"].max() > pd.Timestamp(b.split.dev_end):
        raise AssertionError("a scored day lies past the development window")
    summary = summarize(rows)
    out = fb.RESULTS / f"cold_start_{name}_dev_{fb.engine_key()}"
    out.mkdir(parents=True, exist_ok=True)
    rows.to_parquet(out / "rows.parquet")
    meta = {"dataset": name, "stores": len(stores), "origins": len(origins), "label": LABEL}
    meta["created"] = datetime.now(UTC).isoformat(timespec="seconds")
    (out / "summary.json").write_text(json.dumps({**meta, "rows": summary.to_dict("records")}, indent=1))
    return summary


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--dataset", choices=sorted(fb.LOADERS), required=True)
    args = p.parse_args()
    print(fb.render_table(run(args.dataset)))


if __name__ == "__main__":
    main()
