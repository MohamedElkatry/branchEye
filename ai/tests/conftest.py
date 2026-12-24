import os
import shutil
import tempfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from clients.dotnet_client import DotNetClient
from data.snapshot import build_snapshot
from engines.forecast.engine import ForecastEngine
from mock_dotnet.csv_repo import DEFAULT_DIR as COFFEE_CHAIN_DIR
from mock_dotnet.main import app as mock_app

# The demo tenant's data (datasets/coffee_chain) is git-ignored: the repo is public and holds no data (README
# "Datasets"). When it is absent (a clean checkout, public CI), a test that fails only because it tried to read one of
# its files is reported as skipped with this reason. Where the data is present this hook changes nothing, and
# BE_STRICT_SKIPS=1 still fails any other skip (tests/skip_guard.py).
COFFEE_CHAIN_MISSING = "coffee_chain demo dataset not in datasets/coffee_chain (git-ignored; README Datasets)"


def pytest_configure(config: pytest.Config) -> None:
    """Without the demo files (public CI), the mock's demo tenant serves the in-repo SYNTHETIC stand-in instead
    (tests/synthetic_coffee_chain.py, written once per session to a temporary folder), so its end-to-end tests run.
    A test that reads the real files themselves (their reference metrics, row counts) still skips, below."""
    if (COFFEE_CHAIN_DIR / "02_sales_lines.csv").is_file() or os.environ.get("BE_MOCK_DATA_DIR"):
        return
    from tests.synthetic_coffee_chain import write

    folder = Path(tempfile.mkdtemp(prefix="synthetic-coffee-chain-"))
    os.environ["BE_MOCK_DATA_DIR"] = str(write(folder))
    config.stash[_SYNTHETIC] = folder


def pytest_unconfigure(config: pytest.Config) -> None:
    if (folder := config.stash.get(_SYNTHETIC, None)) is not None:
        os.environ.pop("BE_MOCK_DATA_DIR", None)
        shutil.rmtree(folder, ignore_errors=True)


_SYNTHETIC = pytest.StashKey[Path]()


def _missing_coffee_chain(excinfo: pytest.ExceptionInfo[BaseException]) -> bool:
    exc: BaseException | None = excinfo.value
    while exc is not None:  # the read can be wrapped (fixture setup, HTTP mock): walk the cause chain
        if isinstance(exc, FileNotFoundError) and str(COFFEE_CHAIN_DIR) in str(exc.filename or ""):
            return True
        exc = exc.__cause__ or exc.__context__
    return False


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport(item: pytest.Item, call: pytest.CallInfo[None]):  # type: ignore[no-untyped-def]
    report = yield
    if (
        report.failed
        and call.excinfo is not None
        and not (COFFEE_CHAIN_DIR / "02_sales_lines.csv").is_file()
        and _missing_coffee_chain(call.excinfo)
    ):
        report.outcome = "skipped"
        report.longrepr = (str(item.path), item.location[1] or 0, f"Skipped: {COFFEE_CHAIN_MISSING}")
    return report


@pytest.fixture(scope="session")
def mock_http():
    return TestClient(mock_app)


@pytest.fixture(scope="session")
def client(mock_http):
    return DotNetClient("http://mock", "test-token", page_size=20000, http=mock_http)


@pytest.fixture(scope="session")
def snapshot(client):
    return build_snapshot(client)


pytest_plugins = ["tests.skip_guard"]


@pytest.fixture(scope="session", autouse=True)
def _no_pooled_model():
    """The engine tests pin the per-branch candidates they check; the pooled model (step 7, on by default), the
    foundation models and the bias correction (on by default since 0.14.0) are tested in their own files, and through
    the engine where a test turns them back on. Session scoped, so module-scoped engine outputs are built the same
    way."""
    from engines.forecast import bias

    from engines.forecast import parallel

    saved = ForecastEngine.use_pool, ForecastEngine.use_foundation, bias.ENABLED, parallel.WORKERS
    ForecastEngine.use_pool = ForecastEngine.use_foundation = False
    bias.ENABLED = False  # on by default since 0.14.0; test_forecast_bias.py turns it on where it checks it
    parallel.WORKERS = 1  # auto by default since 21 Dec 2026; test_forecast_parallel.py sets the worker count it checks
    yield
    ForecastEngine.use_pool, ForecastEngine.use_foundation, bias.ENABLED, parallel.WORKERS = saved
