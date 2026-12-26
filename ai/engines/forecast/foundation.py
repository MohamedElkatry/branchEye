"""Step 7b: zero-shot foundation models as candidates: Chronos-3 and TiRex-2 on CPU (FORECAST_COMPLETE.md step 7).

BE_FORECAST_FOUNDATION, ON by default since engine 0.14.0 (added off in 0.10.0; CHANGELOG). Needs the `foundation`
extra (chronos-forecasting, tirex-2, CPU torch) and the weights, both baked into the default image (Dockerfile,
INSTALL_FOUNDATION). Without the extra (CI) the engine warns and runs without these candidates.

    chronos3   amazon/chronos-3-small (156M, Apache 2.0), revision pinned in MODELS
    tirex2     NX-AI/TiRex-2-fevbench (Apache 2.0), revision pinned. NXAI's checkpoint with the fev-bench datasets left
               out of pretraining: the default TiRex-2 checkpoint was pretrained on LOTSA, which holds Recruit's
               restaurant data, so it would have seen the public benchmark. Chronos-3 is decontaminated against
               fev-bench by its authors (its TRAINING_DATA.md).

Zero-shot, univariate: per origin, every branch's usable values up to that origin (the last CONTEXT_DAYS days; a day
without a usable value is NaN, never 0 or filled: both models take missing values) go to the model in one batch;
the mean of its 9 quantiles 0.1..0.9 is the point by default since 0.14.0 (an approximation of the mean, which the
median under-forecasts on right-skewed sales), or the median with BE_FORECAST_FOUNDATION_POINT=median
(baselines.finish: finite, >= 0, declared closures 0). The models' own quantiles are not used: published intervals
stay conformal (intervals.py). No calendar covariates and no text steering (Chronos-3's text steering calls a hosted
LLM: never used). Weights are downloaded once to the Hugging Face cache outside the repo (or baked into the image);
nothing is committed.

Each is one more candidate per branch, through the same backtest and holdout gate (rule 7). The forecasts at an
origin are cached and shared by every branch, as for the pooled model (pooled.py); `until` guards the origin.
"""

from __future__ import annotations

import os
from collections.abc import Callable, Mapping
from typing import Any

import numpy as np
import pandas as pd

from contracts import failures
from engines.forecast.baselines import InsufficientHistory, ModelError, finish
from engines.forecast.closures import BranchMeta
from engines.forecast.data_checks import MIN_DAYS_FOR_MODELS
from engines.forecast.pooled import usable_at

HORIZON = 14
CONTEXT_DAYS = 512
TORCH_THREADS = 8
MODELS: dict[str, dict[str, str]] = {
    "chronos3": {"repo": "amazon/chronos-3-small", "revision": "807c03969daac1d7048aa2af2b7dadcee11d4747"},
    "tirex2": {"repo": "NX-AI/TiRex-2-fevbench", "revision": "acd6153b8ee2179f38cfd3cc4fd64a3c045a424f"},
}
QUANTILES = (0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9)  # what TiRex-2 returns; Chronos-3 is asked for the same
POINTS = ("median", "mean")

Predictor = Callable[[list[np.ndarray], int], list[np.ndarray]]  # contexts -> one point path per context


def enabled(env: Mapping[str, str]) -> bool:
    return env.get("BE_FORECAST_FOUNDATION", "1") == "1"


def point_method(env: Mapping[str, str]) -> str:
    value = env.get("BE_FORECAST_FOUNDATION_POINT", "mean")
    if value not in POINTS:
        raise ValueError(f"BE_FORECAST_FOUNDATION_POINT must be one of {POINTS}, not {value!r}")
    return value


def cross_learning_from(env: Mapping[str, str]) -> bool:
    value = env.get("BE_FORECAST_FOUNDATION_CROSS_LEARNING", "1")
    if value not in ("0", "1"):
        raise ValueError(f"BE_FORECAST_FOUNDATION_CROSS_LEARNING must be 0 or 1, not {value!r}")
    return value == "1"


def point_from_quantiles(q: np.ndarray, method: str) -> np.ndarray:
    """One path from the quantiles (QUANTILES x horizon): the 0.5 quantile, or the mean of all of them."""
    q = np.asarray(q, dtype=float)
    return q[QUANTILES.index(0.5)] if method == "median" else q.mean(axis=0)


# ON by default since engine 0.14.0, with the mean point (Mohamed, 19 Dec 2026, after accuracy round 1: better on
# both dev benchmarks with BE_FORECAST_BIAS; CHANGELOG). BE_FORECAST_FOUNDATION=0 and
# BE_FORECAST_FOUNDATION_POINT=median restore 0.13.0.
ENABLED = enabled(os.environ)
POINT = point_method(os.environ)
# Task 2b, batch isolation (eval/foundation_isolation.py, synthetic series): with cross_learning ON (the library's
# default and what 0.14.0 ran) Chronos-3's series in one batch attend to each other, so a branch's forecast moved by
# up to 1.1% when other branches of the SAME tenant were added or removed (order: 1e-7; repeat: exact). OFF it is
# isolated (1e-7). Stated here, and in the config hash, instead of left to the library default; ON until Mohamed decides
# (docs/plans/PRE_LAUNCH_HARDENING.md). With it ON the batch is the tenant's branches eligible at that origin, in
# chunks of CHRONOS_BATCH_SIZE in branch id order: above that many branches the chunk a branch falls in matters too.
CROSS_LEARNING = cross_learning_from(os.environ)
CHRONOS_BATCH_SIZE = 128  # the library default in chronos-forecasting 3.0.0, pinned so an upgrade cannot change it


def config() -> dict[str, object] | bool:
    if not ENABLED:
        return False
    return {
        "MODELS": MODELS, "CONTEXT_DAYS": CONTEXT_DAYS, "point": POINT, "covariates": None,
        "cross_learning": CROSS_LEARNING, "chronos_batch_size": CHRONOS_BATCH_SIZE,
    }  # fmt: skip


def _chronos3() -> Predictor:
    import torch
    from chronos import Chronos3Pipeline

    torch.set_num_threads(TORCH_THREADS)
    spec = MODELS["chronos3"]
    pipe = Chronos3Pipeline.from_pretrained(spec["repo"], revision=spec["revision"], device_map="cpu")

    def predict(contexts: list[np.ndarray], horizon: int) -> list[np.ndarray]:
        q, _ = pipe.predict_quantiles(
            contexts,
            prediction_length=horizon,
            quantile_levels=list(QUANTILES),
            cross_learning=CROSS_LEARNING,
            batch_size=CHRONOS_BATCH_SIZE,
        )
        paths = [np.asarray(x, dtype=float).reshape(-1, horizon, len(QUANTILES))[0] for x in q]  # horizon x Q
        return [point_from_quantiles(p.T, POINT) for p in paths]

    return predict


def _tirex2() -> Predictor:
    import torch
    from tirex2 import TimeseriesType, load_model

    torch.set_num_threads(TORCH_THREADS)
    spec = MODELS["tirex2"]
    model = load_model(spec["repo"], device="cpu", hf_kwargs={"revision": spec["revision"]})

    def predict(contexts: list[np.ndarray], horizon: int) -> list[np.ndarray]:
        ts = [
            TimeseriesType(target=torch.tensor(c, dtype=torch.float32).unsqueeze(0), past_covariates=None,
                           future_covariates=None)
            for c in contexts
        ]  # fmt: skip
        out = model.forecast(ts, horizon, output_type="numpy")
        return [point_from_quantiles(np.asarray(o, dtype=float)[0], POINT) for o in out]  # Q x horizon

    return predict


LOADERS: dict[str, Callable[[], Predictor]] = {"chronos3": _chronos3, "tirex2": _tirex2}


def unavailable_reason() -> str | None:
    """Why the foundation models cannot be used here, or None when they can. Not installed (the extra is optional) and
    installed but broken (F3: torch can fail with OSError, RuntimeError... while loading its native libraries) are
    both a reason: the candidates are then left out with a warning, never a failed forecast."""
    try:
        import chronos  # noqa: F401
        import tirex2  # noqa: F401
        import torch  # noqa: F401
    except ImportError:
        return "the foundation extra is not installed"
    except Exception as exc:  # noqa: BLE001 (a broken install: reported in the run's warnings, never hidden)
        text = failures.describe("FOUNDATION_FAILED", exc)
        return f"the foundation extra is installed but cannot be imported ({text})"
    return None


def available() -> bool:
    return unavailable_reason() is None


class FoundationForecasts:
    """One zero-shot model over the tenant's branches; forecasts cached per origin. `predictor` replaces the real
    model (tests); without it the model is loaded on first use."""

    def __init__(
        self,
        name: str,
        frames: Mapping[str, pd.DataFrame],
        metas: Mapping[str, BranchMeta],
        predictor: Predictor | None = None,
        horizon: int = HORIZON,
        load: bool = True,
        cache: dict[str, Predictor | str] | None = None,
    ) -> None:
        """load=False: never load the model; an origin not preloaded is a skip (counted in `misses`). For benchmark
        workers, where every origin is fitted first in one process. cache: shared by the run's targets, model name
        -> its loaded predictor, or the error it failed with (then it is not tried again)."""
        self.name, self.frames, self.metas, self.horizon = name, dict(frames), dict(metas), horizon
        self.cache = cache if cache is not None else {}
        known = self.cache.get(name)
        self._predictor = predictor if predictor is not None else known if callable(known) else None
        self.load, self.misses = load, 0
        self.missed: set[pd.Timestamp] = set()  # the origins skipped (load=False), for a parent to fit and redo
        # the first load or predict failure; the model is then never tried again
        self.error: str | None = known if isinstance(known, str) else None
        self._fits: dict[tuple[pd.Timestamp, str], dict[str, np.ndarray]] = {}

    def __getstate__(self) -> dict[str, object]:
        """A copy for a worker process (parallel.py): the fits and any recorded failure, never the loaded weights.
        The copy does not load a model: an origin it was not given is a skip, recorded in `missed`."""
        state = self.__dict__.copy()
        state.update(_predictor=None, cache={}, load=False, misses=0, missed=set())
        return state

    def _predict(self) -> Predictor:
        if self._predictor is None:
            try:
                self._predictor = LOADERS[self.name]()
            except Exception as exc:  # weights missing or corrupt, torch errors: the candidate fails, the run goes on
                raise self._fail(f"could not be loaded: {failures.describe('FOUNDATION_FAILED', exc)}") from exc
            self.cache[self.name] = self._predictor
        return self._predictor

    def _fail(self, why: str) -> ModelError:
        self.error = self.cache[self.name] = f"{self.name} {why}"
        return ModelError(self.error)

    def fitted(self) -> dict[tuple[pd.Timestamp, str], dict[str, np.ndarray]]:
        return self._fits

    def preload(self, fits: Mapping[tuple[pd.Timestamp, str], dict[str, np.ndarray]]) -> None:
        self._fits.update(fits)

    def context(self, branch_id: str, origin: pd.Timestamp) -> np.ndarray | None:
        """Usable values up to the origin on a daily grid from the first usable day (at most CONTEXT_DAYS), NaN where
        a day has no usable value; None below MIN_DAYS_FOR_MODELS usable days."""
        u = usable_at(self.frames[branch_id], self.metas.get(branch_id, BranchMeta()), origin)
        if len(u) < MIN_DAYS_FOR_MODELS:
            return None
        start = max(u.index.min(), origin - pd.Timedelta(days=CONTEXT_DAYS - 1))
        return u.reindex(pd.date_range(start, origin, freq="D")).to_numpy(dtype=np.float32)

    def fit_origin(self, origin: pd.Timestamp) -> None:
        if self.error is not None:
            raise ModelError(self.error)
        origin = pd.Timestamp(origin)
        if (origin, self.name) in self._fits:
            return
        ids, contexts = [], []
        for b in sorted(self.frames):
            c = self.context(b, origin)
            if c is not None:
                ids.append(b)
                contexts.append(c)
        paths = self._run(contexts) if contexts else []
        self._fits[(origin, self.name)] = {b: p for b, p in zip(ids, paths, strict=True) if np.isfinite(p).all()}

    def _run(self, contexts: list[np.ndarray]) -> list[np.ndarray]:
        predict = self._predict()
        try:
            return predict(contexts, self.horizon)
        except Exception as exc:  # a failing forecast call is a failed candidate, never a failed run
            raise self._fail(f"failed to forecast: {failures.describe('FOUNDATION_FAILED', exc)}") from exc

    def points(self, branch_id: str, origin: pd.Timestamp) -> np.ndarray:
        origin = pd.Timestamp(origin)
        if self.error is not None:
            raise ModelError(self.error)
        if (origin, self.name) not in self._fits:
            if not self.load:
                self.misses += 1
                self.missed.add(origin)
                raise InsufficientHistory(f"{self.name} not fitted at {origin.date()} (not preloaded)")
            self.fit_origin(origin)
        fit = self._fits[(origin, self.name)]
        if branch_id not in fit:
            raise InsufficientHistory(f"no {self.name} forecast for this branch at {origin.date()}")
        return fit[branch_id]

    def model_for(self, branch_id: str, until: pd.Timestamp | None = None) -> Any:
        from engines.forecast.models import ForecastModel

        meta = self.metas.get(branch_id, BranchMeta())

        def forecaster(_usable: pd.Series, closed: list[int], cutoff: pd.Timestamp, horizon: int) -> pd.DataFrame:
            if until is not None and pd.Timestamp(cutoff) > pd.Timestamp(until):
                raise AssertionError(f"{self.name} forecast asked at {cutoff} past the allowed origin {until}")
            if horizon > self.horizon:
                raise ModelError(f"horizon longer than {self.name}'s")
            pts = self.points(branch_id, cutoff)[:horizon]
            return finish(pts, pd.Timestamp(cutoff), horizon, sorted(set(closed) | set(meta.closed_weekdays)))

        return ForecastModel(self.name, forecaster, "candidate", MIN_DAYS_FOR_MODELS)
