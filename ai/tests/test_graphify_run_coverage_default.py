"""Graphify PR #3: a RunCoverage built without a status never reads as complete."""

from contracts.results import RunCoverage


def test_run_coverage_without_a_status_is_not_complete() -> None:
    cov = RunCoverage(inputs_missing=[{"kind": "alerts", "reason": "not_run"}])
    assert cov.status == "partial"
