"""Typed client for the .NET backend. The ONLY way the AI service reaches data.

- Batch engine runs use the service token (`/ai/data/*`, `/ai/results/*`).
- Agent tool calls use the *user's* token (`/ai/tools/*`), so .NET re-checks permissions every call.
- Multi-tenant: every call carries `X-Tenant-Id`. .NET must reject a token that belongs to another tenant.
"""

from __future__ import annotations

from typing import Any

import hashlib
import json
from collections.abc import Mapping
import re

import httpx
import pandas as pd

from contracts.common import branch_id
from contracts.data import DATASETS, Capabilities


# .NET did not process the request: safe to send again. Not 502/504: a gateway can answer them after .NET stored it
RETRY_STATUSES = (408, 429, 503)


def result_key(kind: str, payload: Mapping[str, Any]) -> str:
    """The same key for the same result (its kind and content), whatever the attempt (proposed C-022)."""
    body = json.dumps(payload, sort_keys=True, default=str, separators=(",", ":"))
    return hashlib.sha256(f"{kind}\n{body}".encode()).hexdigest()[:32]


def _error_code(r: httpx.Response) -> str | None:
    """The token in {"error": ...} or {"detail": {"error": ...}}, only if it looks like one (a-z and _, at most 40)."""
    try:
        body = r.json()
    except ValueError:
        return None
    if not isinstance(body, dict):
        return None
    detail = body.get("detail")  # a string or null detail beside a top-level token must not hide it
    code = detail.get("error") if isinstance(detail, dict) and "error" in detail else body.get("error")
    return code if isinstance(code, str) and re.fullmatch(r"[a-z_]{1,40}", code) else None


class DotNetError(RuntimeError):
    """A call to .NET that failed: an HTTP error, no answer (network failure, timeout) or a body that is not JSON.
    The message may quote .NET's answer (fine for logs and the run endpoint, which .NET itself reads); the assistant
    uses only `status` and `kind` (agent/errors.py), never the text."""

    def __init__(
        self,
        message: str,
        status: int | None = None,
        sent: bool = True,
        kind: str = "http",
        error_code: str | None = None,
    ) -> None:
        super().__init__(message)
        self.error_code = (
            error_code  # .NET's own short token (`detail.error` or `error`, e.g. older_result); never free text
        )
        self.status = status  # the HTTP status; None when no answer came back
        self.sent = sent  # False when the request never left (connection refused, connect or pool timeout)
        self.kind = kind  # http (an error status) | timeout | transport | bad_response

    @property
    def retryable(self) -> bool:
        """Safe to send again without storing anything twice: the request never left, or .NET answered that it did
        not process it (408, 429, 503). A timeout after sending, a 500, a gateway's 502 or 504, or any other error is
        not retried:
        the first attempt may have been stored (PR #2 review, 23 Dec 2026)."""
        return (self.status is None and not self.sent) or self.status in RETRY_STATUSES


def _text_branch_ids(doc: Any) -> Any:
    """A result read back as .NET stored it, with every integer `branch_id` as the text the AI published (C-075): .NET
    may keep its int id. Anything else is left for the result contract to accept or refuse."""
    stack = [doc]
    while stack:
        cur = stack.pop()
        if isinstance(cur, dict):
            bid = cur.get("branch_id")
            if isinstance(bid, int) and not isinstance(bid, bool) and bid >= 1:
                cur["branch_id"] = str(bid)
            stack.extend(cur.values())
        elif isinstance(cur, list):
            stack.extend(cur)
    return doc


class DotNetClient:
    def __init__(
        self,
        base_url: str,
        service_token: str,
        page_size: int = 10000,
        http: httpx.Client | None = None,
        timeout: float = 60.0,
        tenant_id: str | None = None,
    ):
        # `http` lets tests inject FastAPI's TestClient (an httpx.Client) pointed at the mock.
        self._owns_http = http is None
        self.http = http or httpx.Client(base_url=base_url, timeout=timeout)
        self.service_token = service_token
        self.page_size = page_size
        self.tenant_id = tenant_id

    # ------------------------------------------------------------ helpers
    def _headers(self, token: str | None = None, tenant_id: str | None = None) -> dict[str, str]:
        h = {"Authorization": f"Bearer {token or self.service_token}"}
        tid = tenant_id or self.tenant_id
        if tid:
            h["X-Tenant-Id"] = tid
        return h

    def _get(
        self,
        path: str,
        params: dict[str, Any] | None = None,
        token: str | None = None,
        tenant_id: str | None = None,
        timeout: float | None = None,
    ) -> Any:
        params = {k: v for k, v in (params or {}).items() if v is not None}
        return self._request("GET", path, params=params, headers=self._headers(token, tenant_id), timeout=timeout)

    def _post(
        self,
        path: str,
        body: Any,
        token: str | None = None,
        tenant_id: str | None = None,
        timeout: float | None = None,
        key: str | None = None,
    ) -> Any:
        headers = self._headers(token, tenant_id) | ({"Idempotency-Key": key} if key else {})
        return self._request("POST", path, json=body, headers=headers, timeout=timeout)

    def _request(self, method: str, path: str, timeout: float | None = None, **kw: Any) -> Any:
        """One call; a timeout, a network failure, an HTTP error or a body that is not JSON is a DotNetError."""
        if timeout is not None:
            kw["timeout"] = timeout  # the time left in the turn, for assistant tool calls
        try:
            r = (self.http.get if method == "GET" else self.http.post)(path, **kw)  # injected clients: get/post
        except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout) as exc:
            kind = "transport" if isinstance(exc, httpx.ConnectError) else "timeout"
            raise DotNetError(
                f"{method} {path}: not sent ({type(exc).__name__}: {exc})", sent=False, kind=kind
            ) from exc
        except httpx.TimeoutException as exc:
            raise DotNetError(f"{method} {path}: no answer in time ({type(exc).__name__})", kind="timeout") from exc
        except httpx.TransportError as exc:
            raise DotNetError(
                f"{method} {path}: network failure ({type(exc).__name__}: {exc})", kind="transport"
            ) from exc
        if r.status_code >= 400:
            raise DotNetError(
                f"{method} {path} -> {r.status_code}: {r.text[:300]}", status=r.status_code, error_code=_error_code(r)
            )
        try:
            return r.json()
        except ValueError as exc:
            raise DotNetError(
                f"{method} {path} -> {r.status_code}: the body is not JSON", status=r.status_code, kind="bad_response"
            ) from exc

    def close(self) -> None:
        """Close the connection pool this client opened (an injected `http` belongs to its caller)."""
        if self._owns_http:
            self.http.close()

    def __enter__(self) -> DotNetClient:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # ------------------------------------------------------------ data (service token)
    def capabilities(self) -> Capabilities:
        return Capabilities.model_validate(self._get("/ai/data/capabilities"))

    def fetch(self, dataset: str, **filters: Any) -> list[dict[str, Any]]:
        """Pull every page of one dataset.

        Pages must move forward and the row count must match `total` (the paging contract), so a
        looping cursor fails instead of hanging, and skipped/repeated rows fail instead of silently
        skewing every metric.
        """
        if dataset not in DATASETS:
            raise ValueError(f"unknown dataset {dataset}")
        rows: list[dict[str, Any]] = []
        page: int | None = 1
        total = None
        while page:
            body = self._get(f"/ai/data/{dataset}", {"page": page, "page_size": self.page_size, **filters})
            rows.extend(body["items"])
            total, nxt = body.get("total"), body.get("next_page")
            if nxt is not None and (nxt <= page or not body["items"]):
                raise DotNetError(f"{dataset}: bad paging, page {page} returned next_page {nxt}")
            if total is not None and len(rows) > total:
                raise DotNetError(f"{dataset}: got more rows ({len(rows)}) than total {total}")
            page = nxt
        if total is not None and len(rows) != total:
            raise DotNetError(f"{dataset}: got {len(rows)} rows, total says {total} (unstable paging?)")
        return rows

    def fetch_df(self, dataset: str, **filters: Any) -> pd.DataFrame:
        """Rows are not validated one by one (millions of sales lines), but every branch id gets the contract's
        canonical text (`contracts.common.branch_id`, P1-2): .NET sends ints, so joins, scope checks and published
        results compare like with like. A row with a bad branch id fails the fetch."""
        rows = self.fetch(dataset, **filters)
        if "branch_id" in DATASETS[dataset].model_fields:
            for i, row in enumerate(rows):
                if "branch_id" not in row:
                    continue
                if row["branch_id"] is None and not DATASETS[dataset].model_fields["branch_id"].is_required():
                    continue  # an optional id (alert thresholds: None = every branch)
                try:
                    row["branch_id"] = branch_id(row["branch_id"])
                except ValueError as exc:
                    raise DotNetError(
                        f"{dataset}: row {i} has an invalid branch_id ({exc})", kind="bad_response"
                    ) from exc
        cols = list(DATASETS[dataset].model_fields)
        return pd.DataFrame(rows, columns=cols) if not rows else pd.DataFrame(rows)

    # ------------------------------------------------------------ results (service token)
    def post_result(self, kind: str, payload: dict[str, Any]) -> Any:
        """With an Idempotency-Key that is the same for the same result: once .NET honours it (proposed C-022; an
        unknown header is ignored today), a repeat is never stored twice. Retries are limited to failures .NET
        certainly did not process (DotNetError.retryable), so none can duplicate a result in the meantime."""
        return self._post(f"/ai/results/{kind}", payload, key=result_key(kind, payload))

    def published_results(self, kind: str, **filters: Any) -> list[dict[str, Any]]:
        """Results of `kind` published earlier for this tenant, as published (C-006). Filters, all optional, sent as
        query parameters: branch_id, target, issued_from, issued_to (ISO dates, on the run's created_at). Read by
        live forecast accuracy (BE_FORECAST_ACCURACY); the mock serves it, .NET implements it (C-006)."""
        params = {k: str(v) for k, v in filters.items() if v is not None}
        items = self._get(f"/ai/results/{kind}", params=params or None).get("items", [])
        return [_text_branch_ids(i) for i in items if isinstance(i, dict)]

    # ------------------------------------------------------------ tools (user token)
    def call_tool(
        self,
        method: str,
        endpoint: str,
        args: dict[str, Any],
        user_token: str,
        tenant_id: str | None = None,
        timeout: float | None = None,
        idempotency_key: str | None = None,
    ) -> Any:
        """One assistant tool call. Every failure is a DotNetError with a `kind`, so the Tool Gateway can answer
        with a fixed code; `timeout` is the time left in the turn for this call."""
        if method == "GET":
            return self._get(endpoint, args, token=user_token, tenant_id=tenant_id, timeout=timeout)
        return self._post(
            endpoint, args, token=user_token, tenant_id=tenant_id, timeout=timeout, key=idempotency_key
        )  # C-033 for actions (proposed; .NET may ignore it)
