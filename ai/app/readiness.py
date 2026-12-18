"""Readiness: can every engine import the Python packages it needs? (audit F-01, baseline N-01)

An image without the ml extra used to report healthy and answer runs with 200 while the forecast failed.
Checking that a package is installed is not enough: lightgbm was installed in the slim image but could not load
its native library (libgomp.so.1 missing). So readiness really imports each package. Imports are cached by
Python, so only the first call is slow.
"""

from __future__ import annotations

from collections.abc import Iterable
from importlib import import_module

from engines.base import Engine

_import = import_module  # module-level so tests can simulate a broken package


def import_errors(engines: Iterable[Engine]) -> dict[str, dict[str, str]]:
    """{engine name: {package: "ErrorType: message"}} for packages that cannot be imported; {} when ready."""
    errors: dict[str, dict[str, str]] = {}
    for engine in engines:
        for package in engine.packages:
            try:
                _import(package)
            except Exception as exc:  # ImportError, OSError from a native library, anything else: not usable
                errors.setdefault(engine.name, {})[package] = f"{type(exc).__name__}: {exc}"[:300]
    return errors


def missing_packages(engines: Iterable[Engine]) -> dict[str, list[str]]:
    """{engine name: [packages that cannot be imported]}; {} when ready."""
    return {engine: sorted(packages) for engine, packages in import_errors(engines).items()}
