"""Rossmann Stage 2 error analysis: why the engine lost to the baseline and why its intervals were rejected.

    python -m eval.rossmann_error_analysis collect   # fold-level backtest errors, DEVELOPMENT data only
    python -m eval.rossmann_error_analysis report    # writes eval/rossmann_stage2_error_analysis.md

Diagnosis only. The engine, its settings and the frozen Stage 2 files are not changed. Test-period results are read
from the saved Stage 2 run; anything that goes beyond describing them is computed on data up to 2015-06-19.
"""

from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor

import numpy as np
import pandas as pd

from eval import forecast_rossmann as E

DEV_END = E.EXPERIMENT["sample_as_of"]
FOLDS = E.OUT / "dev_folds.parquet"  # git-ignored, like the other row-level results
REPORT = E.ROOT / "eval" / "rossmann_stage2_error_analysis.md"
BASE = "weekday_mean_4w"  # the best eligible baseline in 84 of the 90 runs
BLOCK = 6  # folds per walk-forward block: the length of the Stage 2 test


def _collect_one(args: tuple[int, tuple[int, ...]]) -> pd.DataFrame:
    """Every servable model's errors at DEV_END: selection and holdout folds, plus the calibration folds."""
    import warnings

    warnings.filterwarnings("ignore")
    from datetime import date

    from engines.base import RunContext
    from engines.forecast.backtest import plan_origins, score_origins
    from engines.forecast.closures import branch_meta as engine_meta
    from engines.forecast.data_checks import branch_frame, check_branch, trained_cutoff
    from engines.forecast.engine import TARGET
    from engines.forecast.intervals import calibration_origins
    from engines.forecast.models import CANDIDATES
    from mock_dotnet import rossmann as R

    store, stores = args
    snap = E._snapshot(DEV_END, stores)
    bid = R.branch_id(store)
    meta = R.branch_meta(engine_meta(snap), list(stores), date.fromisoformat(DEV_END))[bid]
    marts = RunContext(f"dev-{store}", snap, {}).marts
    frame = branch_frame(marts.branch_daily, marts.sales, bid, TARGET, meta)
    cutoff = trained_cutoff(check_branch(frame, snap.window[1], meta).day_class, snap.window[1])
    first = frame.index.min()
    plan = plan_origins(first, pd.Timestamp(cutoff))
    if plan is None:
        raise RuntimeError(f"store {store}: no backtest plan")
    models = [m for m in CANDIDATES.values() if m.kind != "experimental"]
    out = score_origins(
        frame,
        meta,
        models,
        (
            ("selection", plan.selection_origins),
            ("holdout", plan.holdout_origins),
            ("calibration", calibration_origins(plan, first)),
        ),
        plan.horizon,
    )
    if out["date"].max() > pd.Timestamp(DEV_END):
        raise AssertionError("a test-period day entered the development folds")
    return out.assign(store=store)


def collect() -> None:
    cfg = E.verify()
    stores = tuple(s["store"] for s in cfg["sample"])
    with ProcessPoolExecutor(max_workers=len(stores)) as pool:
        folds = pd.concat(pool.map(_collect_one, [(s, stores) for s in stores]), ignore_index=True)
    folds.attrs = {}
    folds.to_parquet(FOLDS)
    print(f"{len(folds)} fold rows, last day {folds['date'].max().date()}")


# ---------------------------------------------------------------- 1. the loss
def run_gaps(rows: pd.DataFrame, branches: pd.DataFrame) -> pd.DataFrame:
    """Per Stage 2 run: test MASE of the engine and of the best baseline, and the margins behind the choice."""
    scored = E.with_comparators(rows, branches).loc[lambda r: r["actual_class"] == "scored"]
    q = (scored["forecast"] - scored["actual"]).abs() / scored["scale"]
    live = q.groupby([scored["origin"], scored["store"], scored["model"]]).mean().unstack()
    out = []
    for r in branches.itertuples():
        c, test = {x["method"]: x for x in r.candidates}, live.loc[(r.origin, r.store)]
        chosen, base = c[r.chosen], c[r.best_baseline]
        out.append(
            {
                "origin": r.origin,
                "store": r.store,
                "served": r.served,
                "chosen": r.chosen,
                "decision": r.decision,
                "chosen_is_model": chosen["model_kind"] == "candidate",
                "gap": test["engine_served"] - test["best_baseline"],
                "backtest_margin": base["selection_mase"] - chosen["selection_mase"],
                "holdout_margin": base["holdout_mase"] - chosen["holdout_mase"],
                "test_margin": test[r.best_baseline] - test[r.chosen],
            }
        )
    return pd.DataFrame(out)


def fold_mase(folds: pd.DataFrame) -> pd.DataFrame:
    f = folds[folds["split"] != "calibration"]
    return (f["abs_error"] / f["scale"]).groupby([f["store"], f["origin"], f["method"]]).mean().unstack()


def paired_t(diff: pd.Series, lags: int = 4) -> tuple[float, float]:
    """Mean difference and its t value, with Newey-West errors because weekly 14-day folds overlap."""
    x = diff.dropna().to_numpy()
    z, n = x - x.mean(), len(x)
    var = (z @ z) / n + sum(2 * (1 - k / (lags + 1)) * (z[k:] @ z[:-k]) / n for k in range(1, lags + 1))
    return float(x.mean()), float(x.mean() / np.sqrt(var / n))


def walk_forward(per_fold: pd.DataFrame, first: int = 52) -> pd.DataFrame:
    """Development data: choose on all finished folds, then measure the gain over BASE on the next BLOCK folds."""
    out = []
    for store, g in per_fold.groupby(level="store"):
        g = g.droplevel("store").dropna()
        for i in range(first, len(g) - BLOCK + 1, BLOCK):
            past, future = g.iloc[: i - 2].mean(), g.iloc[i : i + BLOCK].mean()  # 14-day folds: last 2 unfinished
            best = past.idxmin()
            out.append(
                {"store": store, "chosen": best, "margin": past[BASE] - past[best], "gain": future[BASE] - future[best]}
            )
    return pd.DataFrame(out)


# ---------------------------------------------------------------- 2. promotions
def promo_bias(df: pd.DataFrame, model: str) -> pd.DataFrame:
    g = df.assign(err=df["forecast"] - df["actual"]).groupby([model, "Promo"])
    return (100 * g["err"].sum() / g["actual"].sum()).unstack()


def promo_share(d: pd.DataFrame) -> pd.DataFrame:
    """WAPE before and after removing each store's average promo / non-promo offset (in-sample, descriptive)."""
    g = d.groupby(["method", "store", "Promo"])
    fixed = d["forecast"] * g["actual"].transform("sum") / g["forecast"].transform("sum")
    z = (
        pd.DataFrame(
            {
                "method": d["method"],
                "wape": d["abs_error"],
                "wape_promo_offset_removed": (fixed - d["actual"]).abs(),
                "a": d["actual"],
            }
        )
        .groupby("method")
        .sum()
    )
    return 100 * z[["wape", "wape_promo_offset_removed"]].div(z["a"], axis=0)


# ---------------------------------------------------------------- 3. intervals
def rolling_coverage(folds: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Development data: repeat the engine's coverage check at many past dates, skipping closed weekdays. `horizon`
    uses the engine's quantiles; `weekday` uses the same scores grouped by forecast week and weekday."""
    from engines.forecast.intervals import conformal_quantile, relative_scores

    checks, points = [], []
    for (store, method), g in folds[folds["method"].isin([BASE, "auto_arima"])].groupby(["store", "method"]):
        cal = relative_scores(g[g["split"] == "calibration"])
        test = relative_scores(g[g["split"] != "calibration"])
        origins = sorted(test["origin"].unique())
        for i in range(56, len(origins), 3):
            hold, past = test[test["origin"].isin(origins[i - 3 : i])], cal[cal["date"] <= origins[i - 3]]
            if past["origin"].nunique() < 40:
                continue
            hit = pd.DataFrame({"method": method, "weekday": hold["date"].dt.day_name()})
            for name, key in (
                ("horizon", lambda d: d["horizon"]),
                ("weekday_matched", lambda d: (d["horizon"] - 1) // 7 * 7 + d["date"].dt.dayofweek),
            ):
                q = past.groupby(key(past))["score"].apply(lambda s: conformal_quantile(s.tolist()))
                limit = key(hold).map(q).astype(float)
                hit[name] = (hold["score"] <= limit).astype(float).where(limit.notna())
            hit = hit.dropna()
            if len(hit) >= 20:
                points.append(hit)
                checks.append(
                    {
                        "store": store,
                        "method": method,
                        "horizon": hit["horizon"].mean(),
                        "weekday_matched": hit["weekday_matched"].mean(),
                    }
                )
    return pd.DataFrame(checks), pd.concat(points)


def build_report() -> str:
    from mock_dotnet import rossmann as R

    _, rows, branches = E.load_results()
    folds = pd.read_parquet(FOLDS)
    gaps = run_gaps(rows, branches)
    models = gaps[gaps["chosen_is_model"]]
    store_gap = gaps.groupby("store")["gap"].mean()
    rng = np.random.default_rng(0)
    ci = np.percentile([rng.choice(store_gap, len(store_gap)).mean() for _ in range(5000)], [2.5, 97.5])

    per_fold = fold_mase(folds)
    served = branches.groupby("store")["served"].agg(
        lambda s: ", ".join(f"{k}×{v}" for k, v in s.value_counts().items())
    )
    tie = pd.DataFrame(
        [
            {
                "store": s,
                "served_in_test": served[s],
                **dict(zip(("arima_minus_baseline", "t"), paired_t(g["auto_arima"] - g[BASE]), strict=True)),
            }
            for s, g in per_fold.groupby(level="store")
        ]
    )
    arima_stores = sorted(branches.loc[branches["served"] == "auto_arima", "store"].unique())
    plain = [s for s in arima_stores if s != 262]  # 262 opens on Sundays and did not lose
    past = (per_fold["auto_arima"] - per_fold[BASE]).unstack("store")[plain].mean(axis=1).rolling(BLOCK).mean().dropna()
    live = rows[(rows["actual_class"] == "scored") & rows["store"].isin(plain)].merge(
        branches[["origin", "store", "scale"]], on=["origin", "store"]
    )
    live = (
        ((live["forecast"] - live["actual"]).abs() / live["scale"])
        .groupby([live["origin"], live["store"], live["model"]])
        .mean()
        .unstack()
    )
    test_gap = float((live["auto_arima"] - live[BASE]).mean())
    wf = walk_forward(per_fold)
    wm = wf[wf["chosen"] != BASE]
    bins = wm.groupby(
        pd.cut(wm["margin"], [0, 0.02, 0.05, 1], labels=["up to 0.02", "0.02 to 0.05", "over 0.05"]), observed=True
    ).agg(
        cases=("gain", "size"),
        stores=("store", "nunique"),
        later_gain=("gain", "mean"),
        won=("gain", lambda x: (x > 0).mean()),
    )

    train = R.upto(R.load_raw().train, pd.Timestamp(DEV_END).date())
    train = train[train["Store"].isin(branches["store"].unique())]
    promo = train.pivot(index="Date", columns="Store", values="Promo")
    weekday = promo.index.dayofweek < 5
    same = {
        k: float(
            (promo[weekday] == promo.shift(k)[weekday])
            .where(promo.notna() & promo.shift(k).notna())
            .stack()
            .astype(float)
            .mean()
        )
        for k in (7, 14)
    }
    dev = folds[folds["split"] != "calibration"].merge(
        train.rename(columns={"Store": "store", "Date": "date"})[["store", "date", "Promo"]], on=["store", "date"]
    )
    dev = dev[dev["date"].dt.dayofweek < 5]
    share = promo_share(dev)
    test = rows[(rows["actual_class"] == "scored") & (pd.to_datetime(rows["date"]).dt.dayofweek < 5)]
    bias = promo_bias(test, "model").rename(columns={0.0: "no promo", 1.0: "promo"})

    weekly_closed = ~branches["store"].isin(
        [
            s
            for s, w in R.closed_weekdays(
                [int(x) for x in branches["store"].unique()], pd.Timestamp(DEV_END).date()
            ).items()
            if not w
        ]
    )
    why = (
        branches["intervals_reason"]
        .str.replace(r" for horizons.*| \d+% is", "", regex=True)
        .str.replace(" the accepted 70%-90%", " 70%-90%")
    )
    reasons = pd.crosstab(why, weekly_closed.map({True: "stores with a weekly closed day", False: "open 7 days"}))
    reasons.columns.name = None
    checks, points = rolling_coverage(folds)
    gate = checks.groupby("method")[["horizon", "weekday_matched"]].agg(
        ["mean", "std", lambda x: x.between(0.7, 0.9).mean()]
    )
    gate.columns = [f"{a} {b}".replace("<lambda_0>", "accepted") for a, b in gate.columns]
    by_day = (
        points.groupby("weekday")[["horizon", "weekday_matched"]]
        .mean()
        .reindex(["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"])
    )
    small = models[models["backtest_margin"] <= 0.02]

    return "\n".join(
        [
            "# Rossmann Stage 2: error analysis\n",
            "Diagnosis only: no engine change and no new accuracy claim. Generated by "
            "`python -m eval.rossmann_error_analysis`. Test results come from the saved Stage 2 run; every other "
            f"number uses development data up to {DEV_END}. **DEMO DATA — NOT PRODUCTION VALIDATED.**\n",
            "## 1. Why the engine loses to the simple baseline\n",
            f"The engine is {gaps['gap'].mean():.3f} MASE worse per run (95% interval {ci[0]:.3f} to {ci[1]:.3f} when "
            "whole stores are resampled; it does not cover other periods). By served model:\n",
            E.md(gaps.groupby("served")["gap"].agg(runs="size", total_gap="sum", mean_gap="mean")),
            f"**It leaves the baseline for near-ties.** A statistical model was chosen in {len(models)} runs. Its "
            "median "
            f"backtest advantage was {models['backtest_margin'].median():.3f} MASE, and {len(small)} of those runs had "
            "0.02 or less. The rule takes the lowest score, however small the lead. Over the development folds, "
            "auto_arima and the baseline are hard to tell apart in most stores (|t| below 2):\n",
            E.md(tie),
            f"**Small leads do not last.** Choosing on past folds and scoring the next {BLOCK}, on development data:\n",
            E.md(bins),
            "The leads over 0.05 all come from store(s) "
            f"{sorted(wm.loc[wm['margin'] > 0.05, 'store'].unique().tolist())}, "
            "so this shows a direction, not a threshold to adopt.\n",
            "**The holdout gate cannot catch it.** It only asks for a win over seasonal naive, on 3 folds. Those "
            "folds "
            f"favoured the baseline in {int((models['holdout_margin'] < 0).sum())} of {len(models)} runs, but their "
            f"margin did not predict the test either (correlation "
            f"{models['holdout_margin'].corr(models['test_margin']):.2f}). A stricter gate on the same 3 folds would "
            "not be a reliable fix.\n",
            f"**Not explained:** the size of the loss. In the {len(plain)} Sunday-closed stores that were served "
            f"auto_arima, it was {test_gap:.3f} worse than {BASE} over the test. Among {len(past)} development windows "
            f"of {BLOCK} folds, {(past >= test_gap).mean():.1%} were that bad. Near-ties explain why the choice was "
            "unreliable, not why this period was so unfavourable.\n",
            "## 2. Promotions: a large error source, but not why the engine lost\n",
            f"On weekdays the promo state matches 7 days earlier {same[7]:.0%} of the time, and 14 days earlier "
            f"{same[14]:.0%}. So last week is usually the wrong guide, and the week before usually the right one. "
            "Test bias (%) on weekdays, for every model:\n",
            E.md(bias, "{:.1f}"),
            "Removing each store's average promo offset shows how much of the development error it carries:\n",
            E.md(share, "{:.1f}"),
            "All models share this error, so it does not separate the engine from the baseline.\n",
            "## 3. Why intervals fail\n",
            "**a. A weekly closed day blocks them completely.** Calibration origins all fall on one weekday, so a "
            "weekly "
            "closed day always lands on the same two horizons. Those get no scores, and one missing horizon rejects "
            "all 14, although the closed days need no interval.\n",
            E.md(reasons),
            "**b. Horizons are matched to the wrong weekday.** Calibration origins sit 3 days before selection "
            "origins: "
            "Tuesdays here, while forecasts start on Fridays. Horizon 3 is calibrated on Fridays and applied to "
            "Mondays. Development coverage (target 0.80), with the engine's quantiles and with the same scores grouped "
            "by weekday:\n",
            E.md(by_day),
            "The Wednesday and Sunday rows come only from the 3 stores that open 7 days: elsewhere Sundays are "
            "closed, and "
            "Wednesdays are the two horizons without a quantile (see a).\n",
            "**c. The coverage check is too noisy.** It uses 3 overlapping folds in 28 days. Repeated over past dates "
            "(a and, in the second set, b corrected), coverage swings widely and about half the checks fail, even "
            "where average coverage is close to 80%:\n",
            E.md(gate),
            f"({len(checks)} checks; they overlap in time, so they are not independent.)\n",
        ]
    )


def report() -> None:
    REPORT.write_text(build_report())
    print(f"report written to {REPORT.relative_to(E.ROOT)}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=["collect", "report"])
    {"collect": collect, "report": report}[ap.parse_args().command]()
