"""pytest plugin: report skips by reason, and with BE_STRICT_SKIPS=1 fail on any skip not in ALLOWED_SKIP_REASONS.

Loaded by tests/conftest.py. CI sets BE_STRICT_SKIPS=1. See tests/test_skip_guard.py for why.
"""

from __future__ import annotations

import os
from collections import Counter

import pytest

# Skips that are expected wherever the git-ignored files are absent (CI, a clean checkout).
# Each entry is a prefix of the skip reason. Add one only with a reason in the PR description.
ALLOWED_SKIP_REASONS: tuple[str, ...] = (
    "Rossmann files not in datasets/rossmann (Kaggle)",  # Kaggle licence: never committed
    "saved Stage 2 results not found",  # notebooks/outputs is git-ignored (baseline N-04)
    "external benchmark data not present (data/external)",  # public benchmarks: git-ignored downloads
    "coffee_chain demo dataset not in datasets/coffee_chain",  # public repo holds no data (README Datasets)
)


def _reason(report: pytest.TestReport | pytest.CollectReport) -> str:
    longrepr = report.longrepr
    text = str(longrepr[2]) if isinstance(longrepr, tuple) and len(longrepr) == 3 else str(longrepr)
    return text.removeprefix("Skipped: ").strip()


class SkipGuard:
    """One per pytest session (state lives here, not in the module, so nested pytester runs stay separate)."""

    def __init__(self, strict: bool) -> None:
        self.strict = strict
        self.reasons: Counter[str] = Counter()

    def unexpected(self) -> dict[str, int]:
        return {r: n for r, n in self.reasons.items() if not r.startswith(ALLOWED_SKIP_REASONS)}

    def pytest_runtest_logreport(self, report: pytest.TestReport) -> None:
        if report.skipped and not hasattr(report, "wasxfail"):
            self.reasons[_reason(report)] += 1

    def pytest_collectreport(self, report: pytest.CollectReport) -> None:
        # A module-level pytest.importorskip(...) skips the whole module during collection, not in a test.
        if report.skipped:
            self.reasons[_reason(report)] += 1

    def pytest_terminal_summary(self, terminalreporter: pytest.TerminalReporter) -> None:
        if not self.reasons:
            return
        terminalreporter.section("skips by reason")
        for reason, n in sorted(self.reasons.items(), key=lambda kv: (-kv[1], kv[0])):
            terminalreporter.write_line(f"{n:4d}  {reason}")
        if self.strict:
            for reason, n in self.unexpected().items():
                terminalreporter.write_line(f"unexpected skip ({n}): {reason}", red=True)

    def pytest_sessionfinish(self, session: pytest.Session) -> None:
        if self.strict and self.unexpected() and session.exitstatus == pytest.ExitCode.OK:
            session.exitstatus = pytest.ExitCode.TESTS_FAILED


def pytest_configure(config: pytest.Config) -> None:
    config.pluginmanager.register(SkipGuard(os.getenv("BE_STRICT_SKIPS", "").strip() == "1"), "be-skip-guard")
