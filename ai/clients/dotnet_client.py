"""Typed client for the .NET backend. The ONLY way the AI service reaches data.

- Batch engine runs use the service token (`/ai/data/*`, `/ai/results/*`).
- Agent tool calls use the *user's* token (`/ai/tools/*`), so .NET re-checks permissions every call.
- Multi-tenant: every call carries `X-Tenant-Id`. .NET must reject a token that belongs to another tenant.
"""

from __future__ import annotations

from typing import Any

import httpx
import pandas as pd

from contracts.data import DATASETS, Capabilities


class DotNetError(RuntimeError):
    """A .NET call failed. The message may quote .NET's answer (fine for logs and the run endpoint, which .NET
    itself reads); the assistant uses only `status` and `kind` (agent/errors.py), never the text."""

    def __init__(self, message: str, *, status: int | None = None, kind: str = "http") -> None:
        super().__init__(message)
        self.status = status
        self.kind = kind  # http (an error status) | timeout | transport | bad_response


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
        extra: dict[str, Any] = {} if timeout is None else {"timeout": timeout}
        r = self.http.get(
            path,
            params={k: v for k, v in (params or {}).items() if v is not None},
            headers=self._headers(token, tenant_id),
            **extra,
        )
        if r.status_code >= 400:
            raise DotNetError(f"GET {path} -> {r.status_code}: {r.text[:300]}", status=r.status_code)
        return r.json()

    def _post(
        self,
        path: str,
        body: Any,
        token: str | None = None,
        tenant_id: str | None = None,
        timeout: float | None = None,
        idempotency_key: str | None = None,
    ) -> Any:
        extra: dict[str, Any] = {} if timeout is None else {"timeout": timeout}
        headers = self._headers(token, tenant_id)
        if idempotency_key:  # C-033, proposed; .NET may ignore it
            headers["Idempotency-Key"] = idempotency_key
        r = self.http.post(path, json=body, headers=headers, **extra)
        if r.status_code >= 400:
            raise DotNetError(f"POST {path} -> {r.status_code}: {r.text[:300]}", status=r.status_code)
        return r.json()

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
        rows = self.fetch(dataset, **filters)
        cols = list(DATASETS[dataset].model_fields)
        return pd.DataFrame(rows, columns=cols) if not rows else pd.DataFrame(rows)

    # ------------------------------------------------------------ results (service token)
    def post_result(self, kind: str, payload: dict[str, Any]) -> Any:
        return self._post(f"/ai/results/{kind}", payload)

    def published_results(self, kind: str, **filters: Any) -> list[dict[str, Any]]:
        """Results of `kind` published earlier for this tenant, as published (C-006). Filters, all optional, sent as
        query parameters: branch_id, target, issued_from, issued_to (ISO dates, on the run's created_at). Read by
        live forecast accuracy (BE_FORECAST_ACCURACY); the mock serves it, .NET implements it (C-006)."""
        params = {k: str(v) for k, v in filters.items() if v is not None}
        items = self._get(f"/ai/results/{kind}", params=params or None).get("items", [])
        return [i for i in items if isinstance(i, dict)]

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
        try:
            if method == "GET":
                return self._get(endpoint, args, token=user_token, tenant_id=tenant_id, timeout=timeout)
            return self._post(
                endpoint,
                args,
                token=user_token,
                tenant_id=tenant_id,
                timeout=timeout,
                idempotency_key=idempotency_key,
            )
        except httpx.TimeoutException as exc:
            raise DotNetError(f"{method} {endpoint} timed out", kind="timeout") from exc
        except httpx.HTTPError as exc:
            raise DotNetError(f"{method} {endpoint} unreachable: {type(exc).__name__}", kind="transport") from exc
        except ValueError as exc:  # the body is not JSON
            raise DotNetError(f"{method} {endpoint} returned an unreadable body", kind="bad_response") from exc
