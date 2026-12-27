"""Asynchronous engine runs (C-024): POST /internal/runs queues one tenant's run and answers 202 with its run_id;
GET /internal/runs/{run_id}?tenant_id= reports it.

A full run takes far longer than an HTTP request should stay open (192 branches took over 90 minutes), so the run
happens in a background thread and .NET polls for the result. States:

    queued    accepted, waiting for the run before it
    running   building the snapshot from .NET, running the engines, publishing the results
    finished  done: `result` holds the run report (the body the synchronous endpoint used to answer with)
    failed    the run could not complete: `error` = {code, http_status, detail} (what the synchronous endpoint
              would have answered: 409 tenant_mismatch, 502 dotnet_error, 500 internal_error)

State lives in this process's memory: a restarted container has forgotten its runs (GET answers 404), and .NET
starts the run again. The last KEEP_FINISHED finished or failed runs are kept; older ones are forgotten (404).

One run at a time per container (C-026): a forecast already spreads one run over every core (BE_FORECAST_WORKERS=auto),
so two runs side by side would oversubscribe CPU and memory. Runs wait in this queue (one worker thread, and RUN_SLOT
for any other queue in the process); at most `max_queued` wait, beyond that a run is refused (QueueFull, 429). The
image starts one uvicorn process (`--workers 1`, so a WEB_CONCURRENCY setting cannot start more).
"""

from __future__ import annotations

import logging
import threading
from collections import OrderedDict
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from app.tenancy import TenantBusy

log = logging.getLogger("brancheye.runs")

KEEP_FINISHED = 500  # finished or failed runs remembered for GET; queued and running runs are always kept
ACTIVE = ("queued", "running")
RUN_SLOT = threading.Lock()  # one run at a time in this process, whichever queue it came from


class QueueFull(RuntimeError):
    pass


class RunFailure(Exception):
    """A run that could not complete, with the HTTP answer the synchronous endpoint would have given."""

    def __init__(self, code: str, http_status: int, detail: str) -> None:
        super().__init__(detail)
        self.code, self.http_status, self.detail = code, http_status, detail


def _now() -> datetime:
    return datetime.now(timezone.utc)


@dataclass
class RunJob:
    run_id: str
    tenant_id: str
    status: str = "queued"
    accepted_at: datetime = field(default_factory=_now)
    started_at: datetime | None = None
    finished_at: datetime | None = None
    result: dict[str, Any] | None = None
    error: dict[str, Any] | None = None

    def view(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "run_id": self.run_id,
            "tenant_id": self.tenant_id,
            "status": self.status,
            "accepted_at": self.accepted_at.isoformat(),
            "started_at": self.started_at.isoformat() if self.started_at else None,
            "finished_at": self.finished_at.isoformat() if self.finished_at else None,
        }
        if self.result is not None:
            out["result"] = self.result
        if self.error is not None:
            out["error"] = self.error
        return out


Work = Callable[[str], dict[str, Any]]  # run_id -> the run report


class RunQueue:
    """The runs of this process, run one after another in one background thread."""

    def __init__(self, keep: int = KEEP_FINISHED) -> None:
        self.keep = keep
        self._lock = threading.Lock()
        self._jobs: OrderedDict[str, RunJob] = OrderedDict()
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="brancheye-run")

    def submit(self, tenant_id: str, run_id: str, work: Work, max_queued: int | None = None) -> RunJob:
        """Queue `work`; TenantBusy if this tenant already has a run queued or running, QueueFull if `max_queued`
        runs are already waiting."""
        with self._lock:
            if any(j.tenant_id == tenant_id and j.status in ACTIVE for j in self._jobs.values()):
                raise TenantBusy(f"a run is already queued or in progress for tenant {tenant_id}")
            waiting = sum(j.status == "queued" for j in self._jobs.values())
            if max_queued is not None and waiting >= max_queued:
                raise QueueFull(f"{waiting} runs are already waiting in this container (limit {max_queued})")
            job = RunJob(run_id=run_id, tenant_id=tenant_id)
            self._jobs[run_id] = job
            self._forget_old()
        self._executor.submit(self._run, job, work)
        return job

    def get(self, run_id: str) -> RunJob | None:
        with self._lock:
            return self._jobs.get(run_id)

    def view(self, run_id: str, tenant_id: str) -> dict[str, Any] | None:
        """The run's state, read under the lock (never half updated); None if unknown or of another tenant."""
        with self._lock:
            job = self._jobs.get(run_id)
            return job.view() if job is not None and job.tenant_id == tenant_id else None

    def ahead_of(self, job: RunJob) -> int:
        """Runs queued or running before `job`."""
        with self._lock:
            ids = [j.run_id for j in self._jobs.values() if j.status in ACTIVE]
        return ids.index(job.run_id) if job.run_id in ids else 0

    def _run(self, job: RunJob, work: Work) -> None:
        with RUN_SLOT:  # never two runs side by side in this process (C-026)
            with self._lock:
                job.status, job.started_at = "running", _now()
            self._work(job, work)

    def _work(self, job: RunJob, work: Work) -> None:
        try:
            result = work(job.run_id)
        except RunFailure as exc:
            self._finish(job, "failed", error={"code": exc.code, "http_status": exc.http_status, "detail": exc.detail})
        except Exception as exc:  # noqa: BLE001 (recorded on the run; the queue goes on with the next one)
            log.exception("run %s for tenant %s failed", job.run_id, job.tenant_id)
            detail = f"unexpected error ({type(exc).__name__}); see the AI service log for run {job.run_id}"
            self._finish(job, "failed", error={"code": "internal_error", "http_status": 500, "detail": detail})
        else:
            self._finish(job, "finished", result=result)

    def _finish(self, job: RunJob, status: str, **fields: Any) -> None:
        with self._lock:
            for k, v in fields.items():
                setattr(job, k, v)
            job.status, job.finished_at = status, _now()
            self._forget_old()

    def _forget_old(self) -> None:
        done = [k for k, j in self._jobs.items() if j.status not in ACTIVE]
        for k in done[: max(0, len(done) - self.keep)]:
            del self._jobs[k]
