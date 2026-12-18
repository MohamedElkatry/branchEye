"""F3 model selection, per branch and target. Deterministic; the final holdout never ranks a fitted candidate.

    1. eligible   kind baseline or candidate (experimental is never served; short history: baselines only),
                  no failed selection fold, scored on every shared selection fold
    2. score      MASE on the selection rows every eligible model has (same origins, same days)
    3. stable     at least as good as seasonal naive in >= MIN_WIN_SHARE of the shared selection folds
    4. choose     lowest shared-fold MASE among stable models (ties: model name), selection folds ONLY
    5. gate       the chosen model is served only if its holdout MASE is strictly below seasonal naive's on the
                  holdout rows both have. Else the simple baseline with the lowest MASE on the holdout rows the
                  baselines share faces the same gate (Mohamed, 17 Dec 2026; only baselines are ranked there).
                  Else seasonal naive, the reference, is served.
Fewer than MIN_SHARED_FOLDS shared selection folds: models that skipped some of seasonal naive's selection folds
(too little history there) are left out of the comparison if that restores enough shared folds; otherwise seasonal
naive, nothing is chosen.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping

import pandas as pd

from contracts.results import ForecastSelection, ForecastSelectionCandidate

RULE = "shared_fold_mase.v1"
REFERENCE = "seasonal_naive"
MIN_SHARED_FOLDS = 4
MIN_WIN_SHARE = 0.5

KEY = ["origin", "date"]


def _scaled(rows: pd.DataFrame) -> pd.Series:
    return rows["abs_error"] / rows["scale"]


def _shared(rows: pd.DataFrame, names: list[str]) -> pd.DataFrame:
    """Rows of `names` restricted to the (origin, day) pairs every one of them was scored on, with a scale."""
    rows = rows[rows["method"].isin(names) & rows["scale"].notna()]
    counts = rows.groupby(KEY)["method"].nunique()
    keys = counts[counts == len(names)].index
    return rows.set_index(KEY).loc[lambda r: r.index.isin(keys)].reset_index()


def _holdout_vs_reference(holdout: pd.DataFrame, name: str) -> tuple[float | None, float | None, int]:
    """(model MASE, reference MASE, folds) on the holdout rows the model and seasonal naive share."""
    both = _shared(holdout, sorted({name, REFERENCE}))
    if both.empty:
        return None, None, 0
    mase = _scaled(both).groupby(both["method"]).mean()
    return float(mase.get(name)), float(mase.get(REFERENCE)), int(both["origin"].nunique())


def _report(
    decision: str,
    chosen: str,
    served: str,
    reason: str,
    candidates: list[ForecastSelectionCandidate],
    shared_sel: int = 0,
    shared_hold: int = 0,
    chosen_h: float | None = None,
    ref_h: float | None = None,
) -> ForecastSelection:
    return ForecastSelection(
        rule=RULE,
        decision=decision,
        chosen=chosen,
        served=served,
        reference=REFERENCE,
        shared_selection_folds=shared_sel,
        shared_holdout_folds=shared_hold,
        chosen_holdout_mase=None if chosen_h is None else round(chosen_h, 3),
        reference_holdout_mase=None if ref_h is None else round(ref_h, 3),
        reason=reason,
        candidates=candidates,
    )


def not_backtested(reason: str) -> ForecastSelection:
    return _report("not_backtested", REFERENCE, REFERENCE, reason, [])


def select_model(errors: pd.DataFrame, kinds: Mapping[str, str], baselines_only: bool = False) -> ForecastSelection:
    """errors: run_backtest output (attrs["failed"] lists (model, split, origin) that could not forecast)."""
    if errors.empty or REFERENCE not in set(errors["method"]):
        return not_backtested("seasonal naive has no backtest")
    failed = Counter((name, split) for name, split, _ in errors.attrs.get("failed", []))
    selection = errors[errors["split"] == "selection"]
    holdout = errors[errors["split"] == "holdout"]
    report: dict[str, ForecastSelectionCandidate] = {}
    eligible = []
    for name in sorted(set(errors["method"])):
        kind = kinds.get(name)
        reason = (
            "experimental: scored for comparison, never served"
            if kind == "experimental"
            else "short history: baselines only"
            if baselines_only and kind != "baseline"
            else f"{failed[(name, 'selection')]} failed selection folds"
            if failed[(name, "selection")]
            else "no selection folds"
            if name not in set(selection["method"])
            else None
        )
        report[name] = ForecastSelectionCandidate(method=name, model_kind=kind, eligible=reason is None, reason=reason)
        if reason is None:
            eligible.append(name)
    if REFERENCE not in eligible:
        return not_backtested("seasonal naive could not be scored on the selection folds")

    shared = _shared(selection, eligible)
    folds = int(shared["origin"].nunique())
    if folds < MIN_SHARED_FOLDS:  # a model that skipped some of the reference's folds must not shrink the others'
        ref_origins = set(selection.loc[selection["method"] == REFERENCE, "origin"])
        full = [n for n in eligible if ref_origins <= set(selection.loc[selection["method"] == n, "origin"])]
        trial = _shared(selection, full)
        if len(full) < len(eligible) and trial["origin"].nunique() >= MIN_SHARED_FOLDS:
            for n in sorted(set(eligible) - set(full)):
                report[n] = report[n].model_copy(
                    update=dict(eligible=False, reason="skipped some selection folds (too little history there)")
                )
            eligible, shared, folds = full, trial, int(trial["origin"].nunique())
    candidates = lambda: [report[n] for n in sorted(report)]  # noqa: E731
    if folds < MIN_SHARED_FOLDS:
        return _report(
            "seasonal_naive",
            REFERENCE,
            REFERENCE,
            f"only {folds} shared selection folds; need {MIN_SHARED_FOLDS}",
            candidates(),
            folds,
        )

    scaled = shared.assign(q=_scaled(shared))
    mase = scaled.groupby("method")["q"].mean()
    per_fold = scaled.groupby(["method", "origin"])["q"].mean().unstack("origin")
    ref_fold = per_fold.loc[REFERENCE]
    stable = []
    for name in eligible:
        win = float((per_fold.loc[name] <= ref_fold).mean())
        is_stable = name == REFERENCE or win >= MIN_WIN_SHARE
        h, _, _ = _holdout_vs_reference(holdout, name)
        report[name] = report[name].model_copy(
            update=dict(
                selection_mase=round(float(mase[name]), 3),
                win_share=round(win, 3),
                stable=is_stable,
                reason=None if is_stable else f"beats seasonal naive in only {win:.0%} of the selection folds",
                holdout_mase=None if h is None else round(h, 3),
            )
        )
        if is_stable:
            stable.append(name)
    ranked = sorted(stable, key=lambda n: (float(mase[n]), n))  # selection folds only
    for i, name in enumerate(ranked, start=1):
        report[name] = report[name].model_copy(update=dict(rank=i))
    chosen = ranked[0]
    if chosen == REFERENCE:
        return _report(
            "seasonal_naive",
            chosen,
            REFERENCE,
            "seasonal naive is the best stable model on the selection folds",
            candidates(),
            folds,
        )

    def gate(name: str) -> tuple[bool, float | None, float | None, int]:
        if failed[(name, "holdout")]:
            return False, None, None, 0
        m, ref, n = _holdout_vs_reference(holdout, name)
        return (m is not None and ref is not None and m < ref), m, ref, n

    ok, m, ref, n = gate(chosen)
    if ok:
        return _report(
            "selected",
            chosen,
            chosen,
            f"{chosen} is the best stable model on the selection folds and beats seasonal naive on the holdout",
            candidates(),
            folds,
            n,
            m,
            ref,
        )
    # the fallback is the best STABLE baseline on the selection folds; the holdout only says pass or fail
    # (CLAUDE.md rule 7: ranking baselines on the holdout would tune on it; 0.7.8 code review)
    baseline = next((x for x in ranked if kinds.get(x) == "baseline"), None)
    if baseline is not None and baseline not in (chosen, REFERENCE):
        b_ok, bm, bref, bn = gate(baseline)
        if b_ok:
            return _report(
                "fallback_baseline",
                chosen,
                baseline,
                f"{chosen} did not beat seasonal naive on the holdout; {baseline}, the best stable baseline on the "
                "selection folds, did",
                candidates(),
                folds,
                bn,
                m,
                bref,
            )
    return _report(
        "seasonal_naive",
        chosen,
        REFERENCE,
        f"{chosen} did not beat seasonal naive on the holdout, and no other baseline did",
        candidates(),
        folds,
        n,
        m,
        ref,
    )
