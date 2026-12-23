"""Predictor factories for the shadow engine's tests, loaded inside its spawned process by "module:function"."""

from __future__ import annotations

import time

import numpy as np

QUANTILES = 9


def _paths(contexts: list[np.ndarray], horizon: int) -> list[tuple[np.ndarray, np.ndarray]]:
    out = []
    for c in contexts:
        level = float(np.nanmean(c))
        q = np.tile(np.linspace(0.8, 1.2, QUANTILES) * level, (horizon, 1))  # horizon x Q
        out.append((np.full(horizon, level), q))
    return out


def constant():
    return _paths


def sleepy():
    def predict(contexts, horizon):
        time.sleep(60)
        return _paths(contexts, horizon)

    return predict


def slow_batches():
    def predict(contexts, horizon):
        time.sleep(1.5)
        return _paths(contexts, horizon)

    return predict


def broken():
    raise RuntimeError("weights missing")
