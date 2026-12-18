"""Shared setup for the engine notebooks: the same data path as production (mock .NET -> snapshot -> marts).

Every notebook writes its findings to one Signal Store in notebooks/outputs/, so later notebooks
(insights, recommendations, the assistant) read them exactly as the production connecting layer would.
"""
from __future__ import annotations

import sys
import warnings
from pathlib import Path

warnings.filterwarnings("ignore", message=".*httpx.*starlette.*")   # harmless TestClient deprecation

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from clients.dotnet_client import DotNetClient  # noqa: E402
from connect.signal_store import SignalStore  # noqa: E402
from data.marts import Marts  # noqa: E402
from data.snapshot import Snapshot, build_snapshot  # noqa: E402
from mock_dotnet.main import app as mock_app  # noqa: E402

OUT = ROOT / "notebooks" / "outputs"
OUT.mkdir(exist_ok=True)
BRANCH_NAMES = {"3": "Astoria", "5": "Lower Manhattan", "8": "Hell's Kitchen"}

pd.set_option("display.width", 160, "display.max_columns", 30)
plt.rcParams.update({"figure.figsize": (11, 4), "axes.grid": True, "grid.alpha": 0.3,
                     "axes.spines.top": False, "axes.spines.right": False})


def load() -> tuple[Snapshot, Marts]:
    """Pull every dataset from the mock .NET backend, run the quality gate, build the marts."""
    client = DotNetClient("http://mock", "dev-service-token", page_size=20000, http=TestClient(mock_app))
    snap = build_snapshot(client)
    assert snap.quality.passed, snap.quality.errors
    return snap, Marts(snap)


def store(snap: Snapshot) -> SignalStore:
    """The shared Signal Store every engine notebook writes to."""
    return SignalStore(OUT / "signals.db", tenant_id=snap.tenant_id)
