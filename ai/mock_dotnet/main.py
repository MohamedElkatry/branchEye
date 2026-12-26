"""Mock .NET backend (multi-tenant).

Serves demo tenants through the same endpoints the real .NET backend will expose:
  GET  /ai/data/capabilities
  GET  /ai/data/{dataset}?page=1&page_size=10000&branch_id=&date_from=&date_to=
  POST /ai/results/{kind}        (engines write results here)
  GET  /ai/results/{kind}        (screens and the agent read them; C-006 filters target, branch_id,
                                  issued_from, issued_to)

Tenancy, like the real backend: the bearer token identifies ONE tenant. A request whose `X-Tenant-Id`
header names another tenant gets 403, an unknown token gets 401, and results are stored per tenant.

  token                          tenant
  dev-service-token, test-token  demo-coffee-chain   (Coffee Chain CSVs, 3 branches, one POS + ERP)
  multi-pos-token                demo-multi-pos      (3 branches, Foodics + Square + Odoo, SAR/AED)

Run:  uvicorn mock_dotnet.main:app --port 8001 --reload
"""

from __future__ import annotations

import hashlib
import json
import os
import threading
from datetime import date
from typing import Any

import pandas as pd
from fastapi import Depends, FastAPI, Header, HTTPException, Query

from contracts.data import DATASETS, Capabilities
from contracts.results import AlertsSummary
from mock_dotnet import multi_pos, rossmann
from mock_dotnet.csv_repo import DATE_COLUMN, load_tables

app = FastAPI(title="Branch Eye mock .NET backend", version="0.2.0")

TOKENS = {
    "dev-service-token": "demo-coffee-chain",
    "test-token": "demo-coffee-chain",
    "multi-pos-token": multi_pos.TENANT_ID,
    "rossmann-token": rossmann.TENANT_ID,
}  # public Kaggle data; served only when the files are present

COFFEE_CAPABILITIES = {
    "tenant_id": "demo-coffee-chain",
    "data_origin": "demo",
    "industry": "food_beverage",
    "currency": "USD",
    "reporting_currency": "USD",
    "timezone": "America/New_York",
    "available": ["sales", "orders", "expenses", "labour_hours", "inventory", "suppliers", "purchases", "waste", "bom"],
    "labour_account_codes": ["6100", "6110"],
    "vocabulary": {"product": "menu item", "item": "ingredient"},
    "sources": [
        {
            "source_id": "maven-pos",
            "kind": "pos",
            "vendor": "csv",
            "name": "Coffee Chain POS",
            "branch_ids": ["3", "5", "8"],
            "capabilities": ["sales", "orders", "inventory", "suppliers", "purchases", "waste", "bom"],
        },
        {
            "source_id": "coffee-erp",
            "kind": "erp",
            "vendor": "csv",
            "name": "Coffee Chain finance + rota",
            "branch_ids": ["3", "5", "8"],
            "capabilities": ["expenses", "labour_hours"],
        },
    ],
}

_RESULTS: dict[tuple[str, str], list[dict[str, Any]]] = {}


def require_tenant(
    authorization: str | None = Header(default=None), x_tenant_id: str | None = Header(default=None)
) -> str:
    """The real backend validates a JWT or a per-tenant service token. The mock maps fixed tokens to tenants."""
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="missing bearer token")
    tenant = TOKENS.get(authorization.removeprefix("Bearer "))
    if tenant is None:
        raise HTTPException(status_code=401, detail="unknown token")
    if x_tenant_id is not None and x_tenant_id != tenant:
        raise HTTPException(status_code=403, detail="token does not belong to this tenant")
    return tenant


def tenant_data(tenant: str) -> tuple[dict, dict[str, pd.DataFrame]]:
    if tenant == multi_pos.TENANT_ID:
        return multi_pos.capabilities(), multi_pos.load_tables()
    if tenant == rossmann.TENANT_ID:
        if not rossmann.available():
            raise HTTPException(status_code=404, detail=f"Rossmann files not found in {rossmann.data_dir()}")
        return rossmann.tenant()
    return COFFEE_CAPABILITIES, load_tables(os.getenv("BE_MOCK_DATA_DIR"))


@app.get("/ai/data/capabilities", response_model=Capabilities)
def capabilities(tenant: str = Depends(require_tenant)) -> Capabilities:
    return Capabilities.model_validate(tenant_data(tenant)[0])


@app.get("/ai/data/{dataset}")
def get_data(
    dataset: str,
    page: int = Query(1, ge=1),
    page_size: int = Query(5000, ge=1, le=20000),
    branch_id: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    tenant: str = Depends(require_tenant),
) -> dict[str, Any]:
    if dataset not in DATASETS:
        raise HTTPException(status_code=404, detail=f"unknown dataset '{dataset}'")
    caps, tables = tenant_data(tenant)
    df = tables.get(dataset)
    if df is None:
        df = pd.DataFrame(columns=list(DATASETS[dataset].model_fields))
    if branch_id and "branch_id" in df.columns:
        df = df[df["branch_id"] == branch_id]
    col = DATE_COLUMN.get(dataset)
    if col and date_from:
        df = df[df[col] >= date_from]
    if col and date_to:
        df = df[df[col] <= date_to]
    total = len(df)
    start = (page - 1) * page_size
    chunk = df.iloc[start : start + page_size]
    next_page = page + 1 if start + page_size < total else None
    return {
        "items": chunk.to_dict(orient="records"),
        "page": page,
        "page_size": page_size,
        "total": total,
        "next_page": next_page,
    }


def _order(body: dict[str, Any]) -> tuple[str, int] | None:
    """(data_as_of, result_version) of a result, or None for one without the C-055 envelope."""
    run = body.get("run") or {}
    if run.get("data_as_of") is None or run.get("result_version") is None:
        return None
    return str(run["data_as_of"]), int(run["result_version"])


def _newest(stored: list[dict[str, Any]], target: str | None) -> dict[str, Any] | None:
    scoped = [b for b in stored if b.get("target") == target and _order(b) is not None]
    return max(scoped, key=lambda b: _order(b) or ("", 0), default=None)


# Idempotency-Key -> payload digest, per (tenant, result kind): the scope .NET must use (dotnet/IDEMPOTENCY_SCOPE.md)
_RESULT_KEYS: dict[tuple[str, str], dict[str, str]] = {}
_RESULTS_LOCK = threading.Lock()  # FastAPI runs sync endpoints in a thread pool: check and store as one step


@app.post("/ai/results/{kind}")
def post_result(
    kind: str,
    body: dict[str, Any],
    tenant: str = Depends(require_tenant),
    idempotency_key: str | None = Header(default=None),
) -> dict[str, Any]:
    run = body.get("run") or {}
    if run.get("tenant_id") not in (None, tenant):
        raise HTTPException(status_code=403, detail="result belongs to another tenant")
    with _RESULTS_LOCK:
        stored = _RESULTS.get((tenant, kind), [])
        seen = _RESULT_KEYS.setdefault((tenant, kind), {})
        digest = hashlib.sha256(json.dumps(body, sort_keys=True, default=str).encode()).hexdigest()
        if idempotency_key and idempotency_key in seen:
            if seen[idempotency_key] != digest:  # the same key for another payload in the same scope
                raise HTTPException(status_code=409, detail="Idempotency-Key was used for a different payload")
            # a repeat of a stored result: answered, never stored twice (checked before "older": a retry is no news)
            return {"stored": False, "duplicate": True, "kind": kind, "count": len(_RESULTS.get((tenant, kind), []))}
        newer = _newest(stored, body.get("target"))
        new_order, stored_order = _order(body), None if newer is None else _order(newer)
        if new_order is not None and stored_order is not None and new_order < stored_order:
            # C-055: a result older than the stored one of the same scope is refused, never applied
            raise HTTPException(status_code=409, detail={"error": "older_result", "stored": stored_order})
        if idempotency_key:
            seen[idempotency_key] = digest
        _RESULTS.setdefault((tenant, kind), []).append(body)
    return {"stored": True, "kind": kind, "count": len(_RESULTS[(tenant, kind)])}


@app.get("/ai/results/{kind}")
def get_results(
    kind: str,
    tenant: str = Depends(require_tenant),
    branch_id: str | None = None,
    target: str | None = None,
    issued_from: date | None = None,
    issued_to: date | None = None,
) -> dict[str, Any]:
    """C-006: the payloads as published, oldest first. Optional filters: `branch_id` (forecasts holding it, whole;
    every alerts document, trimmed to the branch's items, possibly none, C-040), `target`, and run.created_at day
    within issued_from..issued_to (inclusive)."""

    def keep(body: dict[str, Any]) -> bool:
        if target is not None and body.get("target") != target:
            return False
        # forecasts: only those holding the branch. Alerts: every document, trimmed below (possibly to no item), so
        # a newer run where the branch has no alert is never hidden behind an older one that had some
        rows = body.get("branches", [])
        if branch_id is not None and kind != "alerts" and not any(b.get("branch_id") == branch_id for b in rows):
            return False
        created = str((body.get("run") or {}).get("created_at") or "")[:10]
        if issued_from is not None and (not created or created < issued_from.isoformat()):
            return False
        return issued_to is None or (bool(created) and created <= issued_to.isoformat())

    def trim(body: dict[str, Any]) -> dict[str, Any]:
        """C-040: an alerts document keeps only the branch's items, with its counts recomputed from them."""
        if branch_id is None or kind != "alerts":
            return body
        items = [a for a in body["items"] if a.get("branch_id") == branch_id]
        summary = AlertsSummary.of(items).model_dump()
        mine = [a for a in body.get("resolved_items", []) if a.get("branch_id") == branch_id]
        cover = [c for c in body.get("branch_coverage", []) if c.get("branch_id") == branch_id]
        return {**body, "items": items, "summary": summary, "resolved_items": mine, "branch_coverage": cover}

    return {"kind": kind, "items": [trim(b) for b in _RESULTS.get((tenant, kind), []) if keep(b)]}


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}
