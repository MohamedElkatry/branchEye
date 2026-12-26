"""Step 11: an explanation per forecast, from code only (BE_FORECAST_EXPLAIN=1, off by default; CHANGELOG 0.13.0).

Per served branch, built from what the engine computed (never from the LLM, which never retypes a number):

    model      the served model, the selection decision and its reason (selection.py)
    accuracy   accuracy to date: live (step 10, when it ran and scored this branch) or else the served model's
               backtest holdout, labelled with its source
    points     each forecast day: point and range (when intervals were accepted), and its calendar drivers: for
               each calendar event on that day (calendar_features.EVENT_COLUMNS), the effect it had on THIS branch
               in the past: the mean of actual / (the mean of the same weekday on the 4 weeks before, without
               events) - 1 over its past occurrences up to the cutoff, in %. No past occurrence: effect unknown
               (None), never 0. `applied` says whether the served model takes calendar inputs at all

Each item is an i18n key with params; TEXTS holds the ar / en templates and `render` fills them from the params.
Kept in-process (`EngineOutput.data["explanations"]`): the contract fields (C-007) are pending .NET.
"""

from __future__ import annotations

import os
from collections.abc import Mapping, Sequence
from typing import Any

import numpy as np
import pandas as pd

from contracts.results import ForecastBacktest
from engines.forecast import calendar_features as cf
from engines.forecast.closures import BranchMeta

BASELINE_WEEKS = 4
TEXTS: dict[str, dict[str, str]] = {
    "en": {
        "forecast.explanation.model": "Model {model} ({decision}): {reason}",
        "forecast.accuracy.live": "Accuracy so far on published forecasts: WAPE {wape}% over {n} days",
        "forecast.accuracy.backtest_holdout": "Backtest holdout accuracy (not live yet): WAPE {wape}%, MASE {mase}",
        "forecast.accuracy.none": "No accuracy measured yet",
        "forecast.driver.unknown_effect": "{event}: no past occurrence at this branch, effect unknown",
        **{
            f"forecast.driver.{c}": c.replace("_", " ").capitalize()
            + ": {effect_pct}% on past occurrences ({past_occurrences})"
            for c in cf.EVENT_COLUMNS
        },
    },
    "ar": {
        "forecast.explanation.model": "النموذج {model} ({decision}): {reason}",
        "forecast.accuracy.live": "الدقة حتى الآن على التوقعات المنشورة: WAPE {wape}% على {n} يومًا",
        "forecast.accuracy.backtest_holdout": "دقة الاختبار التاريخي (ليست دقة فعلية بعد): WAPE {wape}%، MASE {mase}",
        "forecast.accuracy.none": "لم تُقَس الدقة بعد",
        "forecast.driver.unknown_effect": "{event}: لا توجد مناسبة سابقة في هذا الفرع، الأثر غير معروف",
        **{
            f"forecast.driver.{c}": f"{c}: " + "{effect_pct}% في المناسبات السابقة ({past_occurrences})"
            for c in cf.EVENT_COLUMNS
        },
    },
}


def enabled(env: Mapping[str, str]) -> bool:
    return env.get("BE_FORECAST_EXPLAIN", "0") == "1"


# OFF by default (CHANGELOG, engine 0.13.0)
ENABLED = enabled(os.environ)


def config() -> dict[str, object] | bool:
    return {"BASELINE_WEEKS": BASELINE_WEEKS} if ENABLED else False


def applies_calendar(model: str) -> bool:
    """Whether the served model takes calendar inputs: only with BE_FORECAST_CALENDAR on, then the pooled models and
    the statistical ones that accept them; the baselines, foundation models and cold start never."""
    from engines.forecast import decompose, pooled
    from engines.forecast.models import CANDIDATES

    if not cf.CALENDAR:
        return False
    if model in (pooled.NAME, decompose.NAME):
        return True
    m = CANDIDATES.get(model)
    return bool(m is not None and m.uses_calendar)


def render(key: str, params: Mapping[str, Any], lang: str = "en") -> str:
    return TEXTS[lang][key].format(**params)


def _item(key: str, **params: Any) -> dict[str, Any]:
    return {"i18n_key": key, "params": params}


def driver(usable: pd.Series, meta: BranchMeta, event: str, cutoff: pd.Timestamp) -> dict[str, Any]:
    """The event's past effect on this branch (see the module doc), from its usable values up to the cutoff."""
    hist = usable[usable.index <= cutoff]
    cal = cf.features_for(meta, hist.index.min(), cutoff, as_of=cutoff.date()) if len(hist) else None
    ratios = []
    if cal is not None:
        any_event = cal[list(cf.EVENT_COLUMNS)].sum(axis=1) > 0
        for day in cal.index[cal[event].to_numpy() == 1]:
            if day not in hist.index:
                continue
            before = [day - pd.Timedelta(weeks=k) for k in range(1, BASELINE_WEEKS + 1)]
            base = [hist[d] for d in before if d in hist.index and not any_event.get(d, False)]
            if base and np.mean(base) > 0:
                ratios.append(hist[day] / np.mean(base) - 1)
    effect = round(float(np.mean(ratios)) * 100, 1) if ratios else None
    return _item(f"forecast.driver.{event}", event=event, effect_pct=effect, past_occurrences=len(ratios))


def accuracy_to_date(
    branch_id: str, model: str, backtests: Sequence[ForecastBacktest], live: pd.DataFrame | None
) -> dict[str, Any]:
    if live is not None and not live.empty:
        row = live[(live["branch_id"] == branch_id) & (live["horizon_bucket"] == "all") & (live["segment"] == "all")]
        if len(row):
            r = row.iloc[0]
            return _item("forecast.accuracy.live", source="live", wape=round(float(r["wape"]), 2), n=int(r["n"]))
    for b in backtests:
        if b.method == model and b.holdout_wape is not None:
            return _item("forecast.accuracy.backtest_holdout", source="backtest_holdout", wape=b.holdout_wape,
                         mase=b.holdout_mase)  # fmt: skip
    return _item("forecast.accuracy.none", source="none")


def explain_branch(
    branch: Any, points: Sequence[Any], usable: pd.Series, meta: BranchMeta, live: pd.DataFrame | None, applied: bool
) -> dict[str, Any]:
    """branch: a ForecastBranch; points: its ForecastPoints; usable: its usable values up to the cutoff."""
    cutoff = pd.Timestamp(branch.training_cutoff)
    sel = branch.selection
    days = [pd.Timestamp(p.date) for p in points]
    cal = cf.features_for(meta, cutoff, max(days), as_of=cutoff.date()) if days else None
    learned: dict[str, dict[str, Any]] = {}
    out_points = []
    for p, day in zip(points, days, strict=True):
        events = [c for c in cf.EVENT_COLUMNS if cal is not None and day in cal.index and cal.at[day, c] == 1]
        drivers = []
        for e in events:
            if e not in learned:
                learned[e] = driver(usable, meta, e, cutoff)
            d = learned[e]
            if d["params"]["effect_pct"] is None:
                d = _item("forecast.driver.unknown_effect", event=e, past_occurrences=0)
            drivers.append({**d, "applied": applied})
        out_points.append({"date": p.date, "point": p.point, "lower": p.lower, "upper": p.upper, "drivers": drivers})
    return {
        "branch_id": branch.branch_id,
        "model": _item(
            "forecast.explanation.model",
            model=branch.model,
            decision=sel.decision if sel else None,
            reason=sel.reason if sel else None,
        ),  # fmt: skip
        "accuracy": accuracy_to_date(branch.branch_id, branch.model or "", branch.backtests, live),
        "points": out_points,
    }
