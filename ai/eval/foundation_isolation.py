"""Task 2b: does a branch's foundation-model forecast depend on the other branches in its batch?

    python -m eval.foundation_isolation            # needs the foundation extra and the pinned weights (offline is fine)

The invariant (pre-launch hardening, Task 2b): a branch's forecast depends only on its own history, the frozen model
and configuration, and shared information that is DECLARED; never on batch composition, branch order, padding or
scheduling. This check feeds the engine's own predictors (foundation.LOADERS, so the pinned revisions and the point
method) SYNTHETIC series (seeded; mixed history lengths 80..512 days, about 2% missing days as NaN, as the engine
passes them), and reports the largest relative difference of one branch's 14-day point path between:

    repeat          the same call twice
    alone/batch     the branch alone vs in a batch of 8 (other lengths: padding)
    permuted        the same batch in reverse order
    added/removed   5 unrelated branches added, 3 removed

Chronos-3 is run with cross_learning on (the engine's default: the batch's series attend to each other) and off.
Evidence category: SYNTHETIC_TEST_ONLY (mechanics of the model call, not accuracy). Not run in CI (no weights there).
"""

from __future__ import annotations

import argparse
from collections.abc import Callable

import numpy as np

from engines.forecast import foundation

SEED = 7
WEEKLY = np.array([0.9, 0.95, 1.0, 1.05, 1.2, 1.35, 1.1])
TOLERANCE = 1e-5  # relative: float32 inference noise from batched kernels is about 1e-7


def series(rng: np.random.Generator, n: int, level: float) -> np.ndarray:
    t = np.arange(n)
    y = level * WEEKLY[t % 7] * rng.lognormal(0, 0.12, n)
    y[rng.random(n) < 0.02] = np.nan
    return y.astype(np.float32)


def rel(a: np.ndarray, b: np.ndarray) -> float:
    return float(np.max(np.abs(a - b) / np.maximum(np.abs(a), 1e-9)))


def compare(predict: Callable[[list[np.ndarray]], list[np.ndarray]], x: np.ndarray, others: list[np.ndarray]) -> dict:
    alone = predict([x])[0]
    batch = predict([x, *others[:7]])[0]
    return {
        "repeat": rel(alone, predict([x])[0]),
        "alone/batch": rel(alone, batch),
        "permuted": rel(batch, predict([*others[:7][::-1], x])[-1]),
        "added": rel(batch, predict([x, *others])[0]),
        "removed": rel(batch, predict([x, *others[:3]])[0]),
    }


def chronos3(cross_learning: bool) -> Callable[[list[np.ndarray]], list[np.ndarray]]:
    import torch
    from chronos import Chronos3Pipeline

    torch.set_num_threads(foundation.TORCH_THREADS)
    spec = foundation.MODELS["chronos3"]
    pipe = Chronos3Pipeline.from_pretrained(spec["repo"], revision=spec["revision"], device_map="cpu")

    def predict(contexts: list[np.ndarray]) -> list[np.ndarray]:
        q, _ = pipe.predict_quantiles(
            contexts, prediction_length=foundation.HORIZON, quantile_levels=list(foundation.QUANTILES),
            cross_learning=cross_learning,
        )  # fmt: skip
        paths = [np.asarray(v, dtype=float).reshape(-1, foundation.HORIZON, len(foundation.QUANTILES))[0] for v in q]
        return [foundation.point_from_quantiles(p.T, foundation.POINT) for p in paths]

    return predict


def main() -> None:
    argparse.ArgumentParser(description=__doc__.splitlines()[0]).parse_args()
    rng = np.random.default_rng(SEED)
    x = series(rng, 300, 5000.0)
    others = [series(rng, int(rng.integers(80, 512)), float(rng.uniform(1000, 30000))) for _ in range(12)]
    runs: dict[str, Callable[[list[np.ndarray]], list[np.ndarray]]] = {
        "chronos3 cross_learning=on (engine default)": chronos3(True),
        "chronos3 cross_learning=off": chronos3(False),
    }
    tirex = foundation.LOADERS["tirex2"]()
    runs["tirex2"] = lambda contexts: tirex(contexts, foundation.HORIZON)
    print(f"largest relative difference of one branch's {foundation.HORIZON}-day path (tolerance {TOLERANCE:g})")
    for name, predict in runs.items():
        out = compare(predict, x, others)
        verdict = "ISOLATED" if max(out.values()) <= TOLERANCE else "DEPENDS ON THE BATCH"
        print(f"  {name:44s} " + "  ".join(f"{k} {v:.1e}" for k, v in out.items()) + f"  -> {verdict}")


if __name__ == "__main__":
    main()
