"""Branch Eye AI service. Only .NET calls these endpoints (protected by an internal API key).

  GET  /internal/health          200 ok, or 503 not_ready when an engine's Python packages are missing
  POST /internal/runs            queue a run of ONE tenant (snapshot from .NET, engines, publish): 202 + run_id
  GET  /internal/runs/{run_id}   the run's state, and its report once finished (app/runs.py, C-024)
  POST /internal/chat            one assistant turn (text only in version 1)

Multi-tenant: every run names its tenant and brings that tenant's service token; the data .NET returns
must belong to that tenant, each tenant has its own cache and Signal Store, and one run per tenant at a time.

Run:  uvicorn app.main:app --port 8000 --reload
"""

from __future__ import annotations

import hmac
import logging

from functools import lru_cache
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from agent.context import SnapshotFacts
from agent.loop import FALLBACK_TEXT, Agent, AgentConfig
from agent.tools.availability import enabled_tools
from app.readiness import import_errors, missing_packages
from app.runs import QueueFull, RunFailure, RunQueue
from app.settings import DEV_INTERNAL_KEY, Settings, get_settings
from app.tenancy import TenantBusy, TenantError, check_tenant_id, tenant_dir, tenant_run_lock
from clients.dotnet_client import DotNetClient, DotNetError
from clients.llm_client import LOCAL_PROVIDERS, BlockedLLM, LLMClient, get_llm
from connect.orchestrator import Orchestrator, UnknownEngine, new_run_id
from connect.signal_store import SignalStore
from contracts import failures
from contracts.tools import ChatRequest, ChatResponse
from data.snapshot import TenantMismatch, build_snapshot, save_snapshot
from engines.registry import all_engines

app = FastAPI(title="Branch Eye AI service", version="0.1.0")
RUNS = RunQueue()  # this process's runs, one at a time (app/runs.py)
log = logging.getLogger(__name__)


def require_internal_key(
    x_internal_key: str | None = Header(default=None), settings: Settings = Depends(get_settings)
) -> None:
    expected = settings.internal_api_key
    if expected == DEV_INTERNAL_KEY and settings.environment != "dev":  # never the built-in key outside dev
        raise HTTPException(status_code=503, detail="internal key not configured")
    if x_internal_key is None or not hmac.compare_digest(x_internal_key.encode(), expected.encode()):
        raise HTTPException(status_code=401, detail="invalid internal key")


class RunRequest(BaseModel):
    tenant_id: str
    service_token: str | None = Field(
        default=None,
        description="Short-lived token scoped to this tenant, issued "
        "by .NET for this run. Falls back to BE_DOTNET_SERVICE_TOKEN (dev only).",
    )
    engines: list[str] | None = None  # None = all engines
    publish: bool = True


def tenant_client(settings: Settings, tenant_id: str, token: str | None = None) -> DotNetClient:
    return DotNetClient(
        settings.dotnet_base_url, token or settings.dotnet_service_token, settings.page_size, tenant_id=tenant_id
    )


@app.get("/internal/health")
def health() -> JSONResponse:
    """200 {"status": "ok"}, or 503 {"status": "not_ready", "missing": {engine: [packages]},
    "errors": {package: "ErrorType: message"}} when a package cannot be imported (F-01, N-01), or with
    errors.calendar_overrides when the moon-sighting overrides file is missing or invalid (C-028)."""
    errors = import_errors(all_engines())
    missing = {engine: sorted(packages) for engine, packages in errors.items()}
    detail = {pkg: why for packages in errors.values() for pkg, why in packages.items()}
    if calendar := calendar_config_error():
        detail["calendar_overrides"] = calendar
    if detail:
        return JSONResponse(status_code=503, content={"status": "not_ready", "missing": missing, "errors": detail})
    return JSONResponse(content={"status": "ok"})


def calendar_config_error() -> str | None:
    """Why the moon-sighting overrides (bundled table and BE_CALENDAR_OVERRIDES) cannot be read, or None: a
    container with a bad overrides file is unhealthy at once, not at the next night's run (C-028)."""
    from data import calendar as cal

    try:
        list(cal.override_rows(cal.OVERRIDES))
    except (OSError, ValueError, KeyError) as exc:
        return f"{type(exc).__name__}: {exc}"[:300]
    return None


@app.post("/internal/runs", status_code=202, dependencies=[Depends(require_internal_key)])
def run_engines(body: RunRequest, settings: Settings = Depends(get_settings)) -> JSONResponse:
    """Check the request, queue the run and answer 202 at once (C-024). What can be checked without .NET is answered
    here: 400 invalid tenant or unknown engine, 503 missing packages (flag), 409 a run of this tenant is already
    queued or running, 429 too many runs already waiting in this container (C-026). Everything else (.NET refusing
    the token, another tenant's data) ends the run as `failed`."""
    try:
        tenant = check_tenant_id(body.tenant_id)
        planned = Orchestrator(all_engines()).plan(body.engines)
        if settings.refuse_runs_when_not_ready:  # pending .NET confirmation (CONTRACTS_CHANGELOG C-001)
            missing = missing_packages(e for e in all_engines() if e.name in set(planned))
            if missing:
                raise HTTPException(
                    status_code=503,
                    detail=f"deployment error: missing packages {missing}; the image needs the ml extra",
                )
        job = RUNS.submit(
            tenant, new_run_id(), lambda run_id: _run(settings, tenant, body, run_id), settings.max_queued_runs
        )
    except (TenantError, UnknownEngine) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except TenantBusy as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except QueueFull as exc:  # one run at a time per container (C-026): too many already waiting
        raise HTTPException(status_code=429, detail=str(exc), headers={"Retry-After": "600"}) from exc
    url = f"/internal/runs/{job.run_id}?tenant_id={tenant}"
    content = {**(RUNS.view(job.run_id, tenant) or {}), "runs_ahead": RUNS.ahead_of(job), "status_url": url}
    return JSONResponse(status_code=202, content=content, headers={"Location": url})


@app.get("/internal/runs/{run_id}", dependencies=[Depends(require_internal_key)])
def run_status(run_id: str, tenant_id: str = Query(...)) -> dict[str, Any]:
    """The run's state; 404 for a run this process does not know (restarted, forgotten) or of another tenant."""
    state = RUNS.view(run_id, tenant_id)
    if state is None:
        raise HTTPException(status_code=404, detail="unknown run")
    return state


def _run(settings: Settings, tenant: str, body: RunRequest, run_id: str) -> dict[str, Any]:
    """One run, in the queue's thread; the report is what GET shows once it is finished."""
    try:
        with (
            failures.run_context(tenant, run_id),  # a failure's log lines (e.g. a crashed quality check) name the run
            tenant_run_lock(tenant),
            tenant_client(settings, tenant, body.service_token) as client,
        ):
            snap = build_snapshot(client, expected_tenant=tenant)
            save_snapshot(snap, settings.cache_dir, keep=settings.snapshots_to_keep)
            store = SignalStore(tenant_dir(settings.cache_dir, tenant) / "signals.db", tenant_id=tenant)
            report = Orchestrator(all_engines(), store, publisher=client).run(
                snap, only=body.engines, publish=body.publish, run_id=run_id
            )
    except TenantMismatch as exc:  # .NET returned another tenant's data
        raise RunFailure("tenant_mismatch", 409, str(exc)) from exc
    except TenantBusy as exc:  # a run of this tenant outside the queue (another caller of the lock)
        raise RunFailure("tenant_busy", 409, str(exc)) from exc
    except DotNetError as exc:  # e.g. .NET refused the token for this tenant (401/403)
        raise RunFailure("dotnet_error", 502, f".NET backend: {exc}") from exc
    return {
        "tenant_id": tenant,
        "run_id": report.run_id,
        "snapshot_id": report.snapshot_id,
        "order": report.order,
        "status": report.status,
        "outcome": "nothing_to_do" if settings.outcome_nothing_to_do and report.nothing_to_do else report.outcome,
        "quality_errors": snap.quality.errors,
        "quality_warnings": snap.quality.warnings,
        "quality_checks": snap.quality.checks,
        "warnings": {k: v for k, v in report.warnings.items() if v},
    }


@app.post("/internal/chat", response_model=ChatResponse, dependencies=[Depends(require_internal_key)])
def chat(req: ChatRequest, settings: Settings = Depends(get_settings)) -> ChatResponse:
    try:
        tenant = check_tenant_id(req.user.tenant_id)
    except TenantError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    # Tool calls use the user's own token (+ X-Tenant-Id); the service token is never used for chat.
    try:
        with tenant_client(settings, tenant, token="unused-for-chat") as client:
            facts = SnapshotFacts(settings.cache_dir)  # branch timezones and freshness from the tenant's last run
            return Agent(llm_for(settings), client, agent_config(settings), facts=facts).chat(req)
    except Exception:  # failure isolation: whatever breaks, .NET gets the fixed reply, never a 500
        log.exception("chat turn failed")
        return ChatResponse(conversation_id=req.conversation_id, text=FALLBACK_TEXT["unavailable"][req.user.language])


def agent_config(settings: Settings) -> AgentConfig:
    return AgentConfig(
        deadline_s=settings.assistant_deadline_s,
        llm_call_cap_s=settings.llm_timeout_s,
        max_calls_per_round=settings.assistant_max_calls_per_round,
        max_calls_per_turn=settings.assistant_max_calls_per_turn,
        max_result_bytes=settings.assistant_max_result_bytes,
        tools=enabled_tools(settings.assistant_tools),
        message_max_chars=settings.assistant_message_max_chars,
        history_max_chars=settings.assistant_history_max_chars,
        stale_after_hours=settings.assistant_stale_after_hours,
    )


def llm_for(settings: Settings) -> LLMClient:
    """One LLM client per configuration, reused across requests (keeps its HTTP connection pool). A provider
    outside our own infrastructure is blocked unless BE_LLM_ALLOW_EXTERNAL is set (PDPL review first)."""
    if settings.llm_provider and settings.llm_provider not in LOCAL_PROVIDERS and not settings.llm_allow_external:
        log.error("LLM provider %r is external and BE_LLM_ALLOW_EXTERNAL is off", settings.llm_provider)
        return BlockedLLM(f"external LLM provider {settings.llm_provider!r} is off (BE_LLM_ALLOW_EXTERNAL=false)")
    return _cached_llm(
        settings.llm_provider,
        settings.llm_model,
        settings.llm_api_key,
        settings.llm_timeout_s,
        settings.llm_max_retries,
        settings.llm_max_tokens,
        settings.llm_effort,
        settings.llm_fallbacks,
        settings.llm_base_url,
        settings.llm_think,
    )


@lru_cache(maxsize=4)
def _cached_llm(
    provider: str,
    model: str,
    api_key: str,
    timeout: float,
    max_retries: int,
    max_tokens: int,
    effort: str,
    fallbacks: bool,
    base_url: str = "",
    think: bool = False,
) -> LLMClient:
    if not provider:
        return get_llm("")
    return get_llm(
        provider,
        model,
        api_key,
        timeout=timeout,
        max_retries=max_retries,
        max_tokens=max_tokens,
        effort=effort,
        fallbacks=fallbacks,
        base_url=base_url,
        think=think,
    )
