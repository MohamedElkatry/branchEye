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
from data.quality import SETTINGS, QualityReport, normalize_setting, parse_dates, run_quality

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

# What already happened cannot be dated ahead (a delivery due next week or a price list for next month can).
PAST_ONLY = {
    "sales-lines": "business_date",
    "orders": "business_date",
    "stock-counts": "count_date",
    "waste": "waste_date",
    "erp-daily-sales": "business_date",
}

# How .NET writes a DateTime that holds a day: midnight, with or without a zone.
MIDNIGHT = r"^(\d{4}-\d{2}-\d{2})[T ]00:00(?::00(?:\.0+)?)?(?:Z|[+-]\d{2}:?\d{2})?$"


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


def drop_future_rows(tables: dict[str, pd.DataFrame]) -> list[str]:
    """Leave out rows dated after tomorrow (UTC; a branch east of it is a day ahead) and say so: a wrong device clock.
    Every window ends on the tenant's last day, so one such sale would leave all the branches looking out of date."""
    last = pd.Timestamp(datetime.now(timezone.utc).date()) + pd.Timedelta(days=1)
    notes = []
    for name, col in PAST_ONLY.items():
        if name not in tables or col not in tables[name].columns:
            continue
        on = parse_dates(tables[name][col])
        late = on > last
        if late.any():
            tables[name] = tables[name][~late].reset_index(drop=True)
            n = int(late.sum())
            notes.append(
                f"{name}: {n} row{'s' if n > 1 else ''} dated in the future (up to {on.max().date()}) left out: "
                "check the clock of the device or system that sent them"
            )
    return notes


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
    dates = [(n, c) for n, cols in DATE_COLUMNS.items() if n in tables for c in cols if c in tables[n].columns]
    for name, c in dates:  # the branch's day as written, never moved to UTC
        tables[name][c] = tables[name][c].replace(MIDNIGHT, r"\1", regex=True)
    future = drop_future_rows(tables)
    quality = run_quality(tables, caps)
    quality.warnings += unread + future
    for name, c in dates:  # invalid dates become NaT: the quality gate has already reported them and blocks the engines
        tables[name][c] = parse_dates(tables[name][c])
    return Snapshot(
        snapshot_id=f"snap_{_fingerprint(tables, caps.tenant_id)}", capabilities=caps, tables=tables, quality=quality
    )


BRANCH_FACT_FIELDS = ("name", "country", "jurisdiction", "city", "timezone")


def branch_facts_for_meta(tables: dict[str, pd.DataFrame]) -> dict[str, dict[str, str | None]]:
    """What the assistant's Context Builder needs per branch, written into snapshot.json at save time so a chat turn
    never reads Parquet: the descriptive fields and the last business date with a sale (ISO date, or None)."""
    branches = tables.get("branches")
    if branches is None or "branch_id" not in branches:
        return {}
    last: dict[str, str] = {}
    sales = tables.get("sales-lines")
    if sales is not None and {"branch_id", "business_date"} <= set(sales.columns):
        days = pd.to_datetime(sales["business_date"], errors="coerce", format="mixed")
        for bid, day in days.groupby(sales["branch_id"].astype(str)).max().items():
            if not pd.isna(day):
                last[str(bid)] = day.date().isoformat()
    out: dict[str, dict[str, str | None]] = {}
    for row in branches.to_dict("records"):
        bid = str(row.get("branch_id"))
        entry: dict[str, str | None] = {k: row[k] if isinstance(row.get(k), str) else None for k in BRANCH_FACT_FIELDS}
        entry["observed_until"] = last.get(bid)
        out[bid] = entry
    return out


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
        "branch_facts": branch_facts_for_meta(snap.tables),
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
