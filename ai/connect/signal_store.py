"""Signal Store: where engines share results.

Every engine writes typed Signals here; any engine (and the Insight Builder) reads them by tenant,
type, branch, product, item and time overlap. SQLite keeps it simple for now; the same interface can
move to Postgres when there are many clients.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import date
from pathlib import Path

from contracts.signals import Signal

_SCHEMA = """
CREATE TABLE IF NOT EXISTS signals (
  signal_id TEXT PRIMARY KEY,
  tenant_id TEXT NOT NULL,
  type TEXT NOT NULL,
  engine TEXT NOT NULL,
  branch_id TEXT, product_id TEXT, item_id TEXT, category TEXT,
  period_start TEXT NOT NULL, period_end TEXT NOT NULL,
  severity TEXT, input_snapshot_id TEXT,
  body TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_sig_lookup ON signals (tenant_id, type, branch_id, period_start, period_end);
"""


class SignalStore:
    """Pass `tenant_id` to bind the store to one tenant: writing or reading another tenant's signals then
    raises. Production keeps one store per tenant (a file per tenant now, Postgres + row-level security later)."""

    def __init__(self, path: str | Path = ":memory:", tenant_id: str | None = None):
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(path), check_same_thread=False)
        self.db.executescript(_SCHEMA)
        self.tenant_id = tenant_id

    def _check(self, tenant_id: str) -> None:
        if self.tenant_id is not None and tenant_id != self.tenant_id:
            raise PermissionError(f"signal store of tenant {self.tenant_id!r} used for tenant {tenant_id!r}")

    def add(self, signals: list[Signal]) -> int:
        for s in signals:
            self._check(s.tenant_id)
        rows = [
            (
                s.signal_id,
                s.tenant_id,
                s.type,
                s.engine,
                s.scope.branch_id,
                s.scope.product_id,
                s.scope.item_id,
                s.scope.category,
                s.period.start.isoformat(),
                s.period.end.isoformat(),
                s.severity,
                s.input_snapshot_id,
                s.model_dump_json(),
            )
            for s in signals
        ]
        self.db.executemany("INSERT OR REPLACE INTO signals VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)", rows)
        self.db.commit()
        return len(rows)

    def replace(self, tenant_id: str, engine: str, window: tuple[date, date], signals: list[Signal]) -> int:
        """Make `signals` the complete output of `engine` for `window`, atomically.

        A completed engine run is authoritative for the data window it analysed: a problem it no longer
        finds must disappear (otherwise insights keep resurrecting issues that were fixed). Signals outside
        the window are history and are kept. Call this even with an empty list.
        """
        self._check(tenant_id)
        for s in signals:
            if s.engine != engine or s.tenant_id != tenant_id:
                raise ValueError(f"signal {s.signal_id} belongs to {s.tenant_id}/{s.engine}, not {tenant_id}/{engine}")
        rows = [
            (
                s.signal_id,
                s.tenant_id,
                s.type,
                s.engine,
                s.scope.branch_id,
                s.scope.product_id,
                s.scope.item_id,
                s.scope.category,
                s.period.start.isoformat(),
                s.period.end.isoformat(),
                s.severity,
                s.input_snapshot_id,
                s.model_dump_json(),
            )
            for s in signals
        ]
        with self.db:  # one transaction: readers never see a half-replaced set
            self.db.execute(
                "DELETE FROM signals WHERE tenant_id = ? AND engine = ? AND period_start <= ? AND period_end >= ?",
                (tenant_id, engine, window[1].isoformat(), window[0].isoformat()),
            )
            self.db.executemany("INSERT OR REPLACE INTO signals VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)", rows)
        return len(rows)

    def query(
        self,
        tenant_id: str,
        *,
        types: list[str] | None = None,
        branch_id: str | None = None,
        product_id: str | None = None,
        item_id: str | None = None,
        overlaps: tuple[date, date] | None = None,
    ) -> list[Signal]:
        self._check(tenant_id)
        sql, args = "SELECT body FROM signals WHERE tenant_id = ?", [tenant_id]
        if types:
            sql += f" AND type IN ({','.join('?' * len(types))})"
            args += types
        for col, val in (("branch_id", branch_id), ("product_id", product_id), ("item_id", item_id)):
            if val is not None:
                sql += f" AND {col} = ?"
                args.append(val)
        if overlaps:
            sql += " AND period_start <= ? AND period_end >= ?"
            args += [overlaps[1].isoformat(), overlaps[0].isoformat()]
        return [Signal.model_validate(json.loads(r[0])) for r in self.db.execute(sql, args)]
