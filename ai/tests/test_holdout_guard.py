"""The new final holdout's guard (eval/holdout.py): it opens once, for the frozen engine key, with verified files,
and nothing else in the code base names its folder. No real holdout file is read here (tmp files only)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from eval import holdout as ho
from eval.benchmarks import common


def _config(tmp_path: Path, key: str | None = "0.15.0-aaaa-bbbb") -> dict:
    data = tmp_path / "hold"
    data.mkdir(exist_ok=True)
    (data / "a.csv").write_text("x\n1\n")
    return {"folder": "hold", "files": {"a.csv": ho.sha256(data / "a.csv")}, "engine_key": key}


def test_the_committed_freeze_names_the_approved_dataset():
    config = ho.freeze()
    assert (
        config["folder"] == "indonesia_fnb" and "kcgf45y24m" in config["dataset"] and "CC BY 4.0" in config["licence"]
    )
    assert set(config["files"]) == {"Transactions.csv", "Products.csv"} and config["runs_allowed"] == 1


def test_it_refuses_without_final_without_a_key_or_with_another_key(tmp_path, monkeypatch):
    monkeypatch.setattr(common, "EXTERNAL", tmp_path)
    with pytest.raises(ho.HoldoutRefused, match="final run"):
        ho.open_holdout(False, "0.15.0-aaaa-bbbb", _config(tmp_path))
    with pytest.raises(ho.HoldoutRefused, match="no engine key"):
        ho.open_holdout(True, "0.15.0-aaaa-bbbb", _config(tmp_path, key=None))
    with pytest.raises(ho.HoldoutRefused, match="not the frozen"):
        ho.open_holdout(True, "0.15.0-cccc-dddd", _config(tmp_path))
    assert ho.open_holdout(True, "0.15.0-aaaa-bbbb", _config(tmp_path)) == tmp_path / "hold"


def test_it_runs_once_and_only_on_the_published_files(tmp_path, monkeypatch):
    monkeypatch.setattr(common, "EXTERNAL", tmp_path)
    config = _config(tmp_path)
    ho.results_folder("0.15.0-aaaa-bbbb", config).mkdir(parents=True)
    with pytest.raises(ho.HoldoutRefused, match="runs once"):
        ho.open_holdout(True, "0.15.0-aaaa-bbbb", config)
    (tmp_path / "hold" / "a.csv").write_text("changed\n")  # a file that is not the published one
    with pytest.raises(ho.HoldoutRefused, match="differs from the published"):
        ho.verify_download(config)


def test_no_other_code_names_the_holdout_folder():
    """Ordinary tests, CI, notebooks and benchmark scripts cannot read the holdout: only the guard knows where it is."""
    root = common.ROOT
    allowed = {root / "eval" / "holdout.py", root / "tests" / "test_holdout_guard.py"}
    hits = [
        str(p.relative_to(root))
        for p in root.rglob("*.py")
        if ".venv" not in p.parts
        and p not in allowed
        and "indonesia_fnb" in p.read_text(encoding="utf-8", errors="ignore")
    ]
    assert hits == []
    key = json.loads(ho.FREEZE.read_text())["engine_key"]
    assert key is None or key.startswith("0.15.0-")  # set once, at the final gate (23 Dec 2026)
