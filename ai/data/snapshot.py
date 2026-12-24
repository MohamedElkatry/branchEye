"""Snapshots: a versioned, frozen copy of the data one engine run used.

Pull from .NET -> validate -> freeze with an id. Every result and signal stores `input_snapshot_id`,
so a number on a screen can always be traced to the exact data behind it.
The cache is disposable: it can always be rebuilt from .NET.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path

import pandas as pd

from clients.dotnet_client import DotNetClient
from contracts.data import Capabilities
from data.quality import SETTINGS, QualityReport, normalize_setting, run_quality

# Which capability a dataset needs. Datasets the client lacks are simply not pulled.
DATASET_CAPABILITY = {
    "branches": "sales",
    "products": "sales",
    "sales-lines": "sales",
    "orders": "orders",
    "expenses": "expenses",
    "labour-hours": "labour_hours",
    "items": "inventory",
    "suppliers": "suppliers",
    "item-prices": "suppliers",
    "purchases": "purchases",
    "stock-counts": "inventory",
    "waste": "waste",
    "bom": "bom",
    "erp-daily-sales": "erp_sales",  # C-049: fetched only when .NET declares it
    "alert-thresholds": "alert_thresholds",  # C-040: fetched only when .NET declares it
}

DATE_COLUMNS = {
    "sales-lines": ["business_date"],
    "orders": ["business_date"],
    "labour-hours": ["business_date"],
    "purchases": ["order_date", "delivery_date"],
    "stock-counts": ["count_date"],
    "waste": ["waste_date"],
    "item-prices": ["effective_from"],
    "erp-daily-sales": ["business_date"],
}


@dataclass
class Snapshot:
    snapshot_id: str
    capabilities: Capabilities
    tables: dict[str, pd.DataFrame]
    quality: QualityReport
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    @property
    def tenant_id(self) -> str:
        return self.capabilities.tenant_id

    @property
    def window(self) -> tuple[date, date]:
        """First and last business day of sales in this snapshot: the period an engine run is about."""
        d = pd.to_datetime(self.tables["sales-lines"]["business_date"])
        return d.min().date(), d.max().date()

    def has(self, capability: str) -> bool:
        return capability in self.capabilities.available

    def table(self, name: str) -> pd.DataFrame:
        if name not in self.tables:
            raise KeyError(f"snapshot has no '{name}' (capability missing?)")
        return self.tables[name]


class TenantMismatch(RuntimeError):
    """.NET returned data for a different tenant than the one this run is for. Nothing may run."""


def _fingerprint(tables: dict[str, pd.DataFrame], tenant_id: str = "") -> str:
    h = hashlib.sha256(tenant_id.encode())
    for name in sorted(tables):
        df = tables[name]
        h.update(name.encode())
        h.update(str(len(df)).encode())
        h.update(pd.util.hash_pandas_object(df.astype(str), index=False).sum().tobytes())
    return h.hexdigest()[:16]


def build_snapshot(
    client: DotNetClient, datasets: list[str] | None = None, expected_tenant: str | None = None
) -> Snapshot:
    caps = client.capabilities()
    expected_tenant = expected_tenant or client.tenant_id
    if expected_tenant and caps.tenant_id != expected_tenant:
        raise TenantMismatch(f"asked for tenant {expected_tenant!r} but .NET returned {caps.tenant_id!r}")
    wanted = datasets or list(DATASET_CAPABILITY)
    tables: dict[str, pd.DataFrame] = {}
    unread: list[str] = []
    for name in wanted:
        if DATASET_CAPABILITY[name] not in caps.available:
            continue
        try:
            df = client.fetch_df(name)
            tables[name] = normalize_setting(name, df) if name in SETTINGS else df
        except Exception as exc:
            if name not in SETTINGS:
                raise
            unread.append(f"{name}: not read ({type(exc).__name__}); defaults apply")  # a setting never stops a run
    quality = run_quality(tables, caps)
    quality.warnings += unread
    for name, cols in DATE_COLUMNS.items():
        if name in tables:
            for c in cols:
                # invalid dates become NaT: the quality gate has already reported them and blocks the engines
                tables[name][c] = pd.to_datetime(tables[name][c], errors="coerce", format="mixed")
    return Snapshot(
        snapshot_id=f"snap_{_fingerprint(tables, caps.tenant_id)}", capabilities=caps, tables=tables, quality=quality
    )


def save_snapshot(snap: Snapshot, cache_dir: str | Path, keep: int = 7) -> Path:
    """Write the snapshot as Parquet under <cache_dir>/tenants/<tenant>/snapshots/<snapshot_id>/ and keep only
    the newest `keep` snapshots of that tenant. Parquet keeps types, is compact and, unlike pickle, is safe to load.
    """
    import json
    import shutil

    from app.tenancy import tenant_dir

    root = tenant_dir(cache_dir, snap.tenant_id) / "snapshots"
    path = root / snap.snapshot_id
    path.mkdir(parents=True, exist_ok=True)
    for name, df in snap.tables.items():
        df.to_parquet(path / f"{name}.parquet", index=False)
    meta = {
        "snapshot_id": snap.snapshot_id,
        "created_at": snap.created_at.isoformat(),
        "capabilities": snap.capabilities.model_dump(mode="json"),
        "quality": {"errors": snap.quality.errors, "warnings": snap.quality.warnings, "checks": snap.quality.checks},
    }
    (path / "snapshot.json").write_text(json.dumps(meta, indent=1, default=str))
    old = sorted((d for d in root.iterdir() if d.is_dir() and d != path), key=lambda d: d.stat().st_mtime)
    for d in old[: max(0, len(old) - (keep - 1))]:
        shutil.rmtree(d, ignore_errors=True)
    return path


def load_snapshot(path: str | Path) -> Snapshot:
    import json

    path = Path(path)
    meta = json.loads((path / "snapshot.json").read_text())
    tables = {p.stem: pd.read_parquet(p) for p in sorted(path.glob("*.parquet"))}
    q = meta["quality"]
    return Snapshot(
        snapshot_id=meta["snapshot_id"],
        capabilities=Capabilities.model_validate(meta["capabilities"]),
        tables=tables,
        quality=QualityReport(errors=q["errors"], warnings=q["warnings"], checks=q["checks"]),
        created_at=datetime.fromisoformat(meta["created_at"]),
    )
