"""Branch Eye AI service. Only .NET calls these endpoints (protected by an internal API key).

  GET  /internal/health          200 ok, or 503 not_ready when an engine's Python packages are missing
  POST /internal/runs            queue a run of ONE tenant (snapshot from .NET, engines, publish): 202 + run_id
  GET  /internal/runs/{run_id}   the run's state, and its report once finished (app/runs.py, C-024)
  POST /internal/chat            one assistant turn (text only in version 1)
  POST /internal/chat/stream     the same turn with progress events (C-036, proposed)

Multi-tenant: every run names its tenant and brings that tenant's service token; the data .NET returns
must belong to that tenant, each tenant has its own cache and Signal Store, and one run per tenant at a time.

Run:  uvicorn app.main:app --port 8000 --reload
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import re
from typing import Any, Final

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, Field

from agent.context import SnapshotFacts
from agent.loop import FALLBACK_TEXT, Agent, AgentConfig
from agent.router import DOMAIN_TOOLS
from agent.tools.availability import enabled_tools
from app.readiness import import_errors, missing_packages
from app.runs import QueueFull, RunFailure, RunQueue
from app.settings import DEV_INTERNAL_KEY, Settings, get_settings
from app.stream import Progress, events
from app.tenancy import TenantBusy, TenantError, check_tenant_id, tenant_dir, tenant_run_lock
from clients.dotnet_client import DotNetClient, DotNetError
from clients.llm_client import BlockedLLM, LLMClient
from clients.registry import build_llm, load_registry, models_path, resolve
from connect.orchestrator import Orchestrator, UnknownEngine, new_run_id
from connect.signal_store import SignalStore
from contracts import failures
from contracts.tools import ChatRequest, ChatResponse, ChatResponseDetails
from data.snapshot import TenantMismatch, build_snapshot, save_snapshot
from engines.registry import all_engines

app = FastAPI(title="Branch Eye AI service", version="0.1.0")
RUNS = RunQueue()  # this process's runs, one at a time (app/runs.py)
log = logging.getLogger(__name__)


@app.exception_handler(RequestValidationError)
async def _invalid_body(request: Request, exc: RequestValidationError) -> JSONResponse:
    """422 with where and why only. FastAPI's own answer repeats the offending `input`, which for a run or a chat
    request can be the whole body, a service_token or a user's token included (P1-1 review, 30 Dec 2026)."""
    detail = [{k: e[k] for k in ("loc", "msg", "type") if k in e} for e in exc.errors()]
    return JSONResponse(status_code=422, content={"detail": detail})


# The stream's own wall, after the turn's deadline (which already answers with what is checked): a second guard only
STREAM_GRACE_S = 5.0


def same_key(sent: str, expected: str) -> bool:
    """Constant time, whatever the lengths: compare_digest on raw keys of different lengths answers at once, so the time
    could tell the key's length; digests always have the same length (P2-7 review, 30 Dec 2026)."""
    return hmac.compare_digest(hashlib.sha256(sent.encode()).digest(), hashlib.sha256(expected.encode()).digest())


def require_internal_key(
    x_internal_key: str | None = Header(default=None), settings: Settings = Depends(get_settings)
) -> None:
    expected = settings.internal_api_key
    if expected == DEV_INTERNAL_KEY and settings.environment != "dev":  # never the built-in key outside dev
        raise HTTPException(status_code=503, detail="internal key not configured")
    if x_internal_key is None or not same_key(x_internal_key, expected):
        raise HTTPException(status_code=401, detail="invalid internal key")


class RunRequest(BaseModel):
    tenant_id: str
    service_token: str | None = Field(
        default=None,
        description="Short-lived token scoped to this tenant, issued "
        "by .NET for this run. Required outside dev (400 service_token_missing); in dev only, falls back to "
        "BE_DOTNET_SERVICE_TOKEN.",
    )
    engines: list[str] | None = None  # None = all engines
    publish: bool = True


# Run refusals answered at once (400, nothing fetched): a closed set, listed for .NET in CONTRACTS_CHANGELOG.md (C-074)
SERVICE_TOKEN_MISSING: Final = "service_token_missing"
SERVICE_TOKEN_INVALID: Final = "service_token_invalid"
RUN_REFUSALS: Final[frozenset[str]] = frozenset({SERVICE_TOKEN_MISSING, SERVICE_TOKEN_INVALID})
# a bearer token (RFC 6750 token68): a JWT and the fake .NET tokens fit; no line break or space reaches a header
_TOKEN68 = re.compile(r"[A-Za-z0-9\-._~+/]+=*")


class MissingServiceToken(Exception):
    """A run outside dev without the per-run token .NET issues for the tenant (DOTNET_INTEGRATION.md section 7)."""


def run_token(settings: Settings, token: str | None) -> str:
    """The token a run uses: its own, as sent. The shared BE_DOTNET_SERVICE_TOKEN is a dev convenience only: one value
    for every tenant must never be the fallback in production (P1-1, 30 Dec 2026). The error names no token."""
    own = token.strip() if token is not None else ""
    if own:
        if not _TOKEN68.fullmatch(own):  # an error from the HTTP library would quote the header, token included
            raise MissingServiceToken(f"{SERVICE_TOKEN_INVALID}: the service_token is not a bearer token")
        return own
    if settings.environment == "dev":
        return settings.dotnet_service_token
    raise MissingServiceToken(f"{SERVICE_TOKEN_MISSING}: this run needs its own service_token for the tenant")


def tenant_client(settings: Settings, tenant_id: str, token: str | None = None) -> DotNetClient:
    return DotNetClient(settings.dotnet_base_url, run_token(settings, token), settings.page_size, tenant_id=tenant_id)


def has_internal_key(x_internal_key: str | None, settings: Settings) -> bool:
    """require_internal_key's test, without refusing: the built-in key counts only in dev."""
    expected = settings.internal_api_key
    if x_internal_key is None or (expected == DEV_INTERNAL_KEY and settings.environment != "dev"):
        return False
    return same_key(x_internal_key, expected)


@app.get("/internal/health")
def health(
    x_internal_key: str | None = Header(default=None), settings: Settings = Depends(get_settings)
) -> JSONResponse:
    """200 {"status": "ok"}, or 503 {"status": "not_ready"} when a package cannot be imported (F-01, N-01) or the
    moon-sighting overrides file is missing or invalid (C-028). Needs no key (the container's probe has none), so
    without a valid X-Internal-Key the answer is the status only; with it, a 503 adds "missing": {engine: [packages]}
    and "errors": {package or "calendar_overrides": "ErrorType: message"} (P2-7, 30 Dec 2026: the message can name a
    library path or a file)."""
    errors = import_errors(all_engines())
    missing = {engine: sorted(packages) for engine, packages in errors.items()}
    detail = {pkg: why for packages in errors.values() for pkg, why in packages.items()}
    if calendar := calendar_config_error():
        detail["calendar_overrides"] = calendar
    if not detail:
        return JSONResponse(content={"status": "ok"})
    content: dict[str, Any] = {"status": "not_ready"}
    if has_internal_key(x_internal_key, settings):
        content |= {"missing": missing, "errors": detail}
    return JSONResponse(status_code=503, content=content)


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
        run_token(settings, body.service_token)  # refused here, before anything is queued or fetched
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
    except (TenantError, UnknownEngine, MissingServiceToken) as exc:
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
    except MissingServiceToken as exc:  # refused at POST already; kept so no later path can fall back
        raise RunFailure(str(exc).split(":", 1)[0], 400, str(exc)) from exc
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


def _chat_tenant(req: ChatRequest) -> str:
    try:
        return check_tenant_id(req.user.tenant_id)
    except TenantError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _answer(req: ChatRequest, tenant: str, settings: Settings, progress: Progress | None = None) -> ChatResponse:
    # Tool calls use the user's own token (+ X-Tenant-Id); the service token is never used for chat.
    try:
        with tenant_client(settings, tenant, token="unused-for-chat") as client:
            facts = SnapshotFacts(settings.cache_dir)  # branch timezones and freshness from the tenant's last run
            config = agent_config(settings)
            roles = {r: llm_for(settings, r) for r in DOMAIN_TOOLS} if config.multi_agent else {}
            main_model = llm_for(settings, "master" if config.multi_agent else "default")
            return Agent(main_model, client, config, facts=facts, specialists=roles).chat(req, progress)
    except Exception:  # failure isolation: whatever breaks, .NET gets the fixed reply, never a 500
        log.exception("chat turn failed")
        return ChatResponse(conversation_id=req.conversation_id, text=FALLBACK_TEXT["unavailable"][req.user.language])


# With the C-031 fields only when BE_ASSISTANT_RESPONSE_DETAILS is on; otherwise exactly the agreed ChatResponse
@app.post(
    "/internal/chat",
    response_model=ChatResponseDetails | ChatResponse,
    dependencies=[Depends(require_internal_key)],
)
def chat(req: ChatRequest, settings: Settings = Depends(get_settings)) -> ChatResponse:
    return _answer(req, _chat_tenant(req), settings)


@app.post("/internal/chat/stream", dependencies=[Depends(require_internal_key)])
def chat_stream(req: ChatRequest, settings: Settings = Depends(get_settings)) -> StreamingResponse:
    """The same turn as text/event-stream (C-036, proposed): `progress` events, then one `answer` event with the JSON
    /internal/chat would return. The text is never streamed as it is written: no number leaves before it is checked."""
    tenant = _chat_tenant(req)
    return StreamingResponse(
        events(
            lambda progress: _answer(req, tenant, settings, progress),
            give_up_s=settings.assistant_deadline_s + STREAM_GRACE_S,
            late=lambda: ChatResponse(
                conversation_id=req.conversation_id, text=FALLBACK_TEXT["deadline"][req.user.language]
            ),
        ),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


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
        multi_agent=settings.assistant_multi_agent,
        response_details=settings.assistant_response_details,
        specialist_workers=settings.assistant_specialist_workers,
    )


_CLIENTS: dict[tuple[object, ...], LLMClient] = {}  # one per profile and credentials (keeps its connections)


def llm_for(settings: Settings, role: str = "default") -> LLMClient:
    """The model for a role (config/models.yaml, BE_LLM_PROFILE[_<ROLE>]), reused across requests. External models are
    blocked unless BE_LLM_ALLOW_EXTERNAL is set."""
    profile = resolve(role, settings, load_registry(models_path(settings)))
    key = (profile, settings.llm_allow_external, settings.llm_api_key, settings.llm_effort, settings.llm_fallbacks)
    llm = _CLIENTS.get(key)
    if llm is None:
        llm = _CLIENTS[key] = build_llm(profile, settings)
        if isinstance(llm, BlockedLLM):
            log.error("%s", llm.reason)
    return llm
