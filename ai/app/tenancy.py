"""Tenant isolation helpers for the multi-tenant SaaS.

Rules enforced here and in the callers:
  - every run and every chat turn names ONE tenant, and every .NET call carries `X-Tenant-Id`;
  - the data .NET returns must belong to that tenant (capabilities.tenant_id is checked) or the run stops;
  - each tenant's cache, snapshots and Signal Store live in their own folder (SQLite file per tenant now,
    Postgres with row-level security later);
  - one run at a time per tenant.
"""

from __future__ import annotations

import re
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

_TENANT_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")


class TenantError(ValueError):
    pass


class TenantBusy(RuntimeError):
    pass


def check_tenant_id(tenant_id: str) -> str:
    """Tenant ids become folder names and headers, so only a safe character set is allowed."""
    if not isinstance(tenant_id, str) or not _TENANT_ID.match(tenant_id) or ".." in tenant_id:
        raise TenantError(f"invalid tenant id {tenant_id!r}")
    return tenant_id


def tenant_dir(base: str | Path, tenant_id: str) -> Path:
    path = Path(base) / "tenants" / check_tenant_id(tenant_id)
    path.mkdir(parents=True, exist_ok=True)
    return path


_locks: dict[str, threading.Lock] = {}
_locks_guard = threading.Lock()


@contextmanager
def tenant_run_lock(tenant_id: str) -> Iterator[None]:
    """One engine run per tenant at a time (in this process). A queue with per-tenant keys replaces this
    when runs move to workers."""
    with _locks_guard:
        lock = _locks.setdefault(check_tenant_id(tenant_id), threading.Lock())
    if not lock.acquire(blocking=False):
        raise TenantBusy(f"a run is already in progress for tenant {tenant_id}")
    try:
        yield
    finally:
        lock.release()
