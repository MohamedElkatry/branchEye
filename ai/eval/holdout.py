"""The new final holdout (decision 3, approved by Mohamed on 22 Dec 2026): guard and frozen procedure.

Dataset: Mendeley Data kcgf45y24m version 2, "Anonymous Transactional Dataset" (CC BY 4.0): POS transactions of an
Indonesian food-and-beverage business with several outlets, January to September 2025. Protocol:
docs/plans/NEW_HOLDOUT_PROPOSAL.md. The files live in the git-ignored external folder (never committed).

Nothing may read the files except `open_holdout(final=True)`, and that refuses unless:
    - the freeze file (eval/benchmarks/holdout_freeze.json, committed) names the ONE engine key to evaluate;
    - that key has not been run on the holdout already (one run, ever);
    - every file matches the sha256 Mendeley publishes (recorded in the freeze file before the download).
Ordinary tests and CI never reach it: no other module names the folder (tests/test_holdout_guard.py checks the whole
code base), and the guard is never called by any test with real files.
"""

from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from eval.benchmarks import common

FREEZE = common.ROOT / "eval" / "benchmarks" / "holdout_freeze.json"


class HoldoutRefused(RuntimeError):
    """The holdout may not be opened now (the reason is the message)."""


def freeze() -> dict[str, Any]:
    return json.loads(FREEZE.read_text())


def folder(config: dict[str, Any] | None = None) -> Path:
    config = config or freeze()
    return common.EXTERNAL / str(config["folder"])


def results_folder(key: str, config: dict[str, Any] | None = None) -> Path:
    config = config or freeze()
    return common.EXTERNAL / "results" / f"{config['folder']}_holdout_{key}"


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def verify_download(config: dict[str, Any] | None = None) -> dict[str, str]:
    """Checksums only (no row is read): every file present and equal to the published sha256."""
    config = config or freeze()
    out = {}
    for name, expected in config["files"].items():
        path = folder(config) / name
        if not path.is_file():
            raise HoldoutRefused(f"{name} is not in {folder(config)}")
        got = sha256(path)
        if got != expected:
            raise HoldoutRefused(f"{name}: sha256 {got} differs from the published {expected}")
        out[name] = got
    return out


def open_holdout(final: bool, key: str, config: dict[str, Any] | None = None) -> Path:
    """The holdout folder, for the single frozen final run only (module doc)."""
    config = config or freeze()
    if not final:
        raise HoldoutRefused("the holdout opens only for the final run (final=True)")
    if not config.get("engine_key"):
        raise HoldoutRefused("no engine key is frozen in holdout_freeze.json yet")
    if key != config["engine_key"]:
        raise HoldoutRefused(f"engine key {key} is not the frozen {config['engine_key']}")
    done = results_folder(key, config)
    if done.exists() or done.with_name(done.name + ".partial").exists():
        raise HoldoutRefused(f"the holdout has already been run for {key} ({done.name}); it runs once")
    started = done.with_name(done.name + ".started")
    started.parent.mkdir(parents=True, exist_ok=True)
    try:  # created atomically BEFORE the slow verification: an overlapping second call is refused (PR #2 review)
        fd = os.open(started, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        raise HoldoutRefused(f"the holdout was already opened for {key} ({started.name}); it runs once, even if that "
                             "run failed") from None  # fmt: skip
    with os.fdopen(fd, "w") as f:
        f.write(datetime.now(timezone.utc).isoformat() + "\n")
    try:
        verify_download(config)
    except HoldoutRefused:
        started.unlink(missing_ok=True)  # wrong or missing files: no value was read, the single run stays unused
        raise
    return folder(config)
