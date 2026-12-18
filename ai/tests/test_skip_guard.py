"""The skip guard: in CI a test may skip only for a known reason (the Kaggle files or saved results aren't there).

Why: on 16 Dec 2026 the suite went from 361 passed / 2 skipped to 346 passed / 20 skipped with no code change,
only because the git-ignored Rossmann files weren't visible. Nothing failed. With BE_STRICT_SKIPS=1 (set in CI),
any skip for another reason fails the run, so a broken import or a lost fixture can't hide behind a skip.
"""

import pytest

pytest_plugins = ["pytester"]

ALLOWED = 'pytest.mark.skipif(True, reason="Rossmann files not in datasets/rossmann (Kaggle)")'
UNKNOWN = 'pytest.mark.skipif(True, reason="statsmodels not installed")'


def _suite(pytester: pytest.Pytester, marker: str) -> None:
    pytester.makepyfile(
        f"""
        import pytest

        def test_runs():
            assert True

        @{marker}
        def test_skipped():
            assert True
        """
    )


def test_strict_mode_fails_on_an_unknown_skip_reason(pytester, monkeypatch):
    monkeypatch.setenv("BE_STRICT_SKIPS", "1")
    _suite(pytester, UNKNOWN)
    result = pytester.runpytest("-p", "tests.skip_guard")
    assert result.ret != 0
    result.stdout.fnmatch_lines(["*unexpected skip*statsmodels not installed*"])


def test_strict_mode_allows_the_known_data_skips(pytester, monkeypatch):
    monkeypatch.setenv("BE_STRICT_SKIPS", "1")
    _suite(pytester, ALLOWED)
    result = pytester.runpytest("-p", "tests.skip_guard")
    assert result.ret == 0
    result.assert_outcomes(passed=1, skipped=1)
    result.stdout.fnmatch_lines(["*skips by reason*", "*1  Rossmann files not in datasets/rossmann*"])


def test_strict_mode_fails_on_pytest_skip_inside_a_test(pytester, monkeypatch):
    monkeypatch.setenv("BE_STRICT_SKIPS", "1")
    pytester.makepyfile(
        """
        import pytest

        def test_imports():
            pytest.importorskip("a_package_that_does_not_exist_xyz")
        """
    )
    result = pytester.runpytest("-p", "tests.skip_guard")
    assert result.ret != 0
    result.stdout.fnmatch_lines(["*unexpected skip*a_package_that_does_not_exist_xyz*"])


def test_without_strict_mode_skips_are_only_reported(pytester, monkeypatch):
    monkeypatch.delenv("BE_STRICT_SKIPS", raising=False)
    _suite(pytester, UNKNOWN)
    result = pytester.runpytest("-p", "tests.skip_guard")
    assert result.ret == 0
    result.stdout.fnmatch_lines(["*skips by reason*", "*1  statsmodels not installed*"])


def test_strict_mode_fails_on_a_module_skipped_at_collection(pytester, monkeypatch):
    """`pytest.importorskip` at module level skips during collection, not in a test (code review, Phase 0)."""
    monkeypatch.setenv("BE_STRICT_SKIPS", "1")
    pytester.makepyfile(
        """
        import pytest

        statsmodels = pytest.importorskip("a_package_that_does_not_exist_xyz")

        def test_never_runs():
            assert True
        """
    )
    result = pytester.runpytest("-p", "tests.skip_guard")
    assert result.ret != 0
    result.stdout.fnmatch_lines(["*unexpected skip*a_package_that_does_not_exist_xyz*"])
