"""Step 8: cold start for a young branch (BE_FORECAST_COLD_START=1, off by default; CHANGELOG, engine 0.13.0).

A branch with fewer than MIN_DAYS_FOR_MODELS usable days (status short_history) is forecast today by the baselines
only, usually seasonal naive on a few weeks. With the switch on it can instead get

    profile   the median weekday shape (each normalised to mean 1) of the tenant's OTHER branches that have at
              least DONOR_MIN_DAYS usable days, over their last PROFILE_WEEKS weeks up to the cutoff
    level     the mean of the young branch's own usable days in its last LEVEL_DAYS days, each divided by the
              profile of its weekday (at least MIN_OWN_DAYS of them)
    forecast  level x profile of the forecast day's weekday; declared closures 0 (baselines.finish)

Rule 7 cannot be checked on the young branch itself (no holdout), so the method is checked on the tenant: the
`tenant_gate` replays it on up to GATE_DONORS other branches, cut to the young branch's length, at the last
GATE_ORIGINS weekly origins whose 14 days end by the cutoff, against seasonal naive on the same cut history. It is
served only where it beats seasonal naive there (absolute error summed over all scored days); otherwise the branch
keeps today's path, and the reason says why. Everything is point in time (only data up to each origin).

Status stays `short_history` and the model is `cold_start_profile` (no contract change); the reason names the
number of branches behind the profile. No intervals: too little history to calibrate them (the reason says so).
Branches with fewer than MIN_OBSERVED_DAYS (14) usable days stay excluded: serving them is a product decision.
Parameters fixed before the first run, not tuned.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING

import numpy as np
import pandas as pd

from contracts import failures
from engines.forecast.baselines import InsufficientHistory, ModelError, finish
from engines.forecast.closures import BranchMeta
from engines.forecast.data_checks import MIN_DAYS_FOR_MODELS

if TYPE_CHECKING:
    from engines.forecast.models import ForecastModel

NAME = "cold_start_profile"
PROFILE_WEEKS = 8
DONOR_MIN_DAYS = MIN_DAYS_FOR_MODELS
LEVEL_DAYS = 28
MIN_OWN_DAYS = 7
MIN_DONORS = 2
GATE_DONORS = 20
GATE_ORIGINS = 4
HORIZON = 14

__all__ = ["ColdStart", "NAME", "enabled", "forecast", "profile", "tenant_gate"]


def enabled(env: Mapping[str, str]) -> bool:
    return env.get("BE_FORECAST_COLD_START", "0") == "1"


# OFF by default (CHANGELOG, engine 0.13.0)
ENABLED = enabled(os.environ)


def config() -> dict[str, object] | bool:
    if not ENABLED:
        return False
    return {
        k: globals()[k]
        for k in ("PROFILE_WEEKS", "DONOR_MIN_DAYS", "LEVEL_DAYS", "MIN_OWN_DAYS", "MIN_DONORS", "GATE_DONORS",
                  "GATE_ORIGINS")
    }  # fmt: skip


def _normalise(means: np.ndarray) -> np.ndarray | None:
    """Mean 1 over the weekdays with a value; NaN stays NaN (a weekday without usable days, e.g. declared closed)."""
    if np.isnan(means).all() or np.nanmean(means) <= 0:
        return None
    return means / np.nanmean(means)


def _shape(y: pd.Series, cutoff: pd.Timestamp) -> np.ndarray | None:
    """One donor's weekday shape over its last PROFILE_WEEKS weeks (NaN on a weekday without usable days), or None
    with too little history."""
    known = y[(y.index <= cutoff)].dropna()
    if len(known) < DONOR_MIN_DAYS:
        return None
    recent = known[known.index > cutoff - pd.Timedelta(weeks=PROFILE_WEEKS)]
    return _normalise(recent.groupby(recent.index.day_of_week).mean().reindex(range(7)).to_numpy(dtype=float))


def _median(shapes: list[np.ndarray]) -> np.ndarray | None:
    stack = np.vstack(shapes)
    med = np.full(7, np.nan)
    has = ~np.isnan(stack).all(axis=0)
    med[has] = np.nanmedian(stack[:, has], axis=0)
    return _normalise(med)


def profile(donors: Mapping[str, pd.Series], cutoff: pd.Timestamp) -> tuple[np.ndarray, int] | None:
    """(median weekday shape, donors used) from the donors' usable values up to the cutoff; None without any. A
    weekday no donor has data for is NaN."""
    shapes = [s for s in (_shape(y, pd.Timestamp(cutoff)) for y in donors.values()) if s is not None]
    med = _median(shapes) if shapes else None
    return None if med is None else (med, len(shapes))


def forecast(
    usable: pd.Series, shape: np.ndarray, cutoff: pd.Timestamp, horizon: int, closed: list[int]
) -> pd.DataFrame:
    cutoff = pd.Timestamp(cutoff)
    own = usable[(usable.index <= cutoff) & (usable.index > cutoff - pd.Timedelta(days=LEVEL_DAYS))].dropna()
    weights = shape[own.index.day_of_week]
    ok = np.isfinite(weights) & (weights > 0)  # a weekday the profile has no (or zero) sales for says no level
    if ok.sum() < MIN_OWN_DAYS:
        raise InsufficientHistory(f"cold start needs {MIN_OWN_DAYS} usable days in the last {LEVEL_DAYS}")
    level = float((own.to_numpy()[ok] / weights[ok]).mean())
    days = pd.date_range(cutoff + pd.Timedelta(days=1), periods=horizon)
    pts = level * shape[days.day_of_week]
    unknown = sorted({int(d) for d, p in zip(days.day_of_week, pts, strict=True) if not np.isfinite(p)} - set(closed))
    if unknown:
        raise InsufficientHistory(f"cold start: no weekday profile for weekday(s) {unknown} (0 = Monday)")
    return finish(np.nan_to_num(pts), cutoff, horizon, closed)  # NaN only on declared closed weekdays: 0


@dataclass(frozen=True)
class Gate:
    passed: bool
    ratio: float | None  # cold start absolute error / seasonal naive's, on the same days
    donors: int
    days: int

    def describe(self) -> str:
        if self.ratio is None:
            return f"cold start not checked: needs {MIN_DONORS} other branches with {DONOR_MIN_DAYS} usable days"
        verdict = "beats" if self.passed else "does not beat"
        return (
            f"cold start {verdict} seasonal naive on {self.donors} other branches cut to the same length "
            f"(error ratio {self.ratio:.3f} over {self.days} days)"
        )


def tenant_gate(donors: Mapping[str, pd.Series], cutoff: pd.Timestamp, history_days: int) -> Gate:
    """Replay cold start on other branches cut to `history_days` days before past origins (see the module doc)."""
    from engines.forecast.models import SEASONAL_NAIVE

    cutoff = pd.Timestamp(cutoff)
    eligible = sorted(b for b, y in donors.items() if len(y[y.index <= cutoff].dropna()) >= DONOR_MIN_DAYS)
    if len(eligible) < MIN_DONORS:
        return Gate(False, None, len(eligible), 0)
    err_cold = err_sn = 0.0
    days = 0
    for j in range(GATE_ORIGINS):
        origin = cutoff - pd.Timedelta(days=HORIZON + 7 * j)
        shapes = {b: _shape(donors[b], origin) for b in eligible}
        for b in eligible[:GATE_DONORS]:
            others = [s for k, s in shapes.items() if k != b and s is not None]
            y = donors[b]
            cut = y[(y.index <= origin) & (y.index > origin - pd.Timedelta(days=history_days))].dropna()
            actual = y[(y.index > origin) & (y.index <= origin + pd.Timedelta(days=HORIZON))].dropna()
            if not others or actual.empty:
                continue
            med = _median(others)
            if med is None:
                continue
            closed = [d for d in range(7) if np.isnan(med[d])]  # weekdays no donor trades: replayed as closed
            try:
                cold = forecast(cut, med, origin, HORIZON, closed=closed)["point"]
                sn = SEASONAL_NAIVE.forecast(cut, closed, origin, HORIZON)["point"]
            except ModelError:  # InsufficientHistory included: this donor-origin is skipped
                continue
            err_cold += float((cold.reindex(actual.index) - actual).abs().sum())
            err_sn += float((sn.reindex(actual.index) - actual).abs().sum())
            days += len(actual)
    if days == 0 or err_sn <= 0:
        return Gate(False, None, len(eligible), 0)
    ratio = err_cold / err_sn
    return Gate(ratio < 1.0, ratio, min(len(eligible), GATE_DONORS), days)


def model(points: pd.DataFrame) -> ForecastModel:
    """The served cold-start forecast as a ForecastModel (its points, already computed)."""
    from engines.forecast.models import ForecastModel

    return ForecastModel(NAME, lambda *_a, **_k: points, "candidate", MIN_OWN_DAYS)


class ColdStart:
    """The tenant's branches (canonical frames and metadata), for the engine: `for_branch` gives a young branch's
    cold-start forecast and the reason, or None and the reason it was not used."""

    def __init__(self, frames: Mapping[str, pd.DataFrame], metas: Mapping[str, BranchMeta]) -> None:
        self.frames, self.metas = dict(frames), dict(metas)
        self._usable: dict[tuple[str, pd.Timestamp], pd.Series] = {}  # every young branch shares the donors

    def _donor(self, branch_id: str, cutoff: pd.Timestamp) -> pd.Series:
        from engines.forecast.pooled import usable_at

        key = (branch_id, cutoff)
        if key not in self._usable:
            self._usable[key] = usable_at(self.frames[branch_id], self.metas.get(branch_id, BranchMeta()), cutoff)
        return self._usable[key]

    def for_branch(
        self, branch_id: str, usable: pd.Series, cutoff: pd.Timestamp, closed: list[int], horizon: int
    ) -> tuple[pd.DataFrame | None, str]:
        cutoff = pd.Timestamp(cutoff)
        donors = {b: self._donor(b, cutoff) for b in self.frames if b != branch_id}
        own = usable[usable.index <= cutoff]
        span = (cutoff - own.index.min()).days + 1 if len(own) else 0  # the calendar span the gate replays
        gate = tenant_gate(donors, cutoff, history_days=span)
        if not gate.passed:
            return None, gate.describe()
        prof = profile(donors, cutoff)
        if prof is None:  # pragma: no cover - the gate already needed donors with a shape
            return None, "cold start: no other branch has a weekday profile"
        shape, n = prof
        try:
            out = forecast(usable, shape, cutoff, horizon, closed)
        except ModelError as exc:  # InsufficientHistory included
            return None, f"cold start: {failures.describe('MODEL_FIT_FAILED', exc, f'branch_id={branch_id}')}"
        return out, (
            f"cold start: own level x the weekday profile of {n} other branches; not checked on this branch's own "
            f"holdout (too little history): {gate.describe()}"
        )
