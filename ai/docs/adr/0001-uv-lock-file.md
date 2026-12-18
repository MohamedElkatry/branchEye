# ADR-0001: Lock dependencies with uv (`ai/uv.lock`)

Date: 16 Dec 2026 · Status: accepted (Mohamed, Phase 0 decision D2)

## Context
There was no lock file, so every install resolved whatever PyPI served that day (audit F-21). The Docker image installed only the core dependencies and couldn't forecast (F-01). CI installed a different set again (F-02). Local, CI and the image need one identical set of packages, on macOS arm64 (development), linux/arm64 and linux/amd64 (CI, servers), for Python 3.11 and 3.12.

## Options
1. **uv** with a universal `uv.lock`: one file for every platform and Python version; `uv sync --locked` refuses to install if the lock and `pyproject.toml` disagree. Already used on the developer's Mac.
2. **pip-tools** with hashed `requirements*.txt`: standard pip, but one file per extra combination and per platform, or careful markers.

## Decision
uv 0.13.9 (pinned the same in Docker and CI). `uv.lock` is committed and covers every extra. Ruff is pinned exactly (`ruff==0.17.7`) so formatting matches everywhere.

## Consequences
- Installs: `uv sync --locked --extra dev --extra ml` (CI and local), `uv sync --locked --no-dev --extra ml` (image). `--locked` turns any drift into a build failure instead of a silent re-resolve. (Corrected 16 Dec 2026: the first version said `--frozen`, which installs from the lock **without** checking it against `pyproject.toml`; the Phase 0 code review caught it and a scratch test confirmed it: with a dependency added only to `pyproject.toml`, `--frozen` exits 0 and `--locked` exits 1.)
- Changing a dependency means editing `pyproject.toml` and running `uv lock` in the same PR; CI fails otherwise.
- Contributors need uv installed (`pip install uv` works anywhere).
