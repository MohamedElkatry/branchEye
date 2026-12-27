"""The contract every engine follows.

An engine:
  - declares its name, version, hard dependencies (other engines) and the data capabilities it needs,
  - reads ONLY from the snapshot and from upstream engines' outputs (never calls another engine directly),
  - returns an EngineOutput: its data, the signals it emits, and the payload to publish to .NET.
The Orchestrator (connect/orchestrator.py) decides when it runs.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from functools import cached_property
from typing import TYPE_CHECKING, Any, Literal, Protocol

from contracts.signals import Signal

if TYPE_CHECKING:
    from connect.signal_store import SignalStore
    from data.marts import Marts
    from data.snapshot import Snapshot


class MissingDependencyError(RuntimeError):
    """A Python package an engine needs is not installed: a deployment error, never a data or model error.

    Deliberately NOT a ModelError: the forecast engine answers ModelError by serving seasonal naive, which would
    hide a broken image behind plausible numbers (audit F-01).
    """

    code = "DEPENDENCY_MISSING"  # what the run report says (contracts/failures.py); the message can hold a path

    def __init__(self, package: str, cause: BaseException | None = None):
        self.package = package
        if cause is None or isinstance(cause, ImportError):
            message = f"missing package '{package}': install the 'ml' extra (uv sync --extra ml)"
        else:  # installed, but a system library it links against is missing (e.g. libgomp.so.1 for lightgbm)
            message = f"package '{package}' is installed but cannot load: {type(cause).__name__}: {cause}"
        super().__init__(message)


@contextmanager
def requires_package(package: str) -> Iterator[None]:
    """Wrap an optional import: `with requires_package("statsmodels"): from statsmodels... import X`.

    Any exception counts, as in app/readiness.py: an OSError from a native library (missing libgomp.so.1) or a
    ValueError from a numpy ABI mismatch leaves the package just as unusable. Only imports go inside the block,
    so a model error can never be relabelled here.
    """
    try:
        yield
    except Exception as exc:
        raise MissingDependencyError(package, exc) from exc


class ResultsReader(Protocol):
    """Reads results published earlier for the run's tenant (clients.dotnet_client.DotNetClient)."""

    def published_results(self, kind: str, **filters: Any) -> list[dict[str, Any]]: ...


@dataclass
class EngineOutput:
    status: Literal["completed", "skipped", "failed"] = "completed"
    data: dict[str, Any] = field(default_factory=dict)  # in-process outputs for downstream engines
    signals: list[Signal] = field(default_factory=list)  # go to the Signal Store
    result: dict[str, Any] | None = None  # published to .NET /ai/results/{result_kind}
    warnings: list[str] = field(default_factory=list)
    # more results of the same run, each published to /ai/results/{kind} after `result`: the forecast's other
    # targets (C-002, kind "forecasts") and its live accuracy (C-005, kind "forecast-accuracy")
    extra_results: list[tuple[str, dict[str, Any]]] = field(default_factory=list)


@dataclass
class RunContext:
    run_id: str
    snapshot: Snapshot
    outputs: dict[str, EngineOutput]
    signal_store: SignalStore | None = None
    results_reader: ResultsReader | None = None  # earlier published results (the .NET client), or None
    unpublished: set[str] = field(default_factory=set)  # engines whose result .NET did not receive this run
    rejected: dict[str, str] = field(default_factory=dict)  # engine -> why its output was refused (C-055)

    @cached_property
    def marts(self) -> Marts:
        """Engine-ready tables (data/marts.py), built once per run and shared by every engine."""
        from data.marts import Marts

        return Marts(self.snapshot)

    def upstream(self, engine_name: str) -> EngineOutput | None:
        """A completed engine's output, or None. An output built from another snapshot or another data day than this
        run's is refused too (`rejected` says why): results of different snapshots or periods are never combined."""
        out = self.outputs.get(engine_name)
        if not out or out.status != "completed":
            return None
        why = self._foreign(out)
        if why is not None:
            self.rejected[engine_name] = why
            return None
        return out

    def _foreign(self, out: EngineOutput) -> str | None:
        run = out.result.get("run") if isinstance(out.result, dict) else None
        if not isinstance(run, dict):
            return None
        if run.get("input_snapshot_id") not in (None, self.snapshot.snapshot_id):
            return "other_snapshot"
        as_of = run.get("data_as_of")
        if as_of is not None and str(as_of) != str(self.snapshot.window[1]):
            return "other_period"
        return None


class Engine(ABC):
    name: str = "engine"
    version: str = "0.0.1"
    depends_on: tuple[str, ...] = ()  # must have completed, or this engine is skipped
    optional_deps: tuple[str, ...] = ()  # used when available, run order respects them
    requires: tuple[str, ...] = ()  # data capabilities, e.g. ("inventory",) or ("bom",)
    packages: tuple[str, ...] = ()  # Python packages (import names) it needs; checked by app/readiness.py
    result_kind: str | None = None  # .NET results endpoint, e.g. "metrics" -> /ai/results/metrics
    implemented: bool = True

    @abstractmethod
    def run(self, ctx: RunContext) -> EngineOutput: ...


class PlannedEngine(Engine):
    """Placeholder for an engine that is designed but not built yet. The orchestrator skips it cleanly."""

    implemented = False

    def run(self, ctx: RunContext) -> EngineOutput:
        return EngineOutput(status="skipped", warnings=[f"{self.name}: not implemented yet"])
