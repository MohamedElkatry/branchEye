"""Container smoke test for the AI service image (F-01, N-01, N-08). Exit code 0 = every check passed.

Run inside the image (CI does this for every PR):

    docker run --rm brancheye-ai python -m scripts.container_smoke --in-container
    docker run --rm brancheye-ai-noml python -m scripts.container_smoke --in-container --expect not-ready

--expect ready      (default) ML packages really import, health is 200, and a demo run (202, then polled until it
                    ends) completes: outcome "completed", forecast "completed", at least one forecast published to the
                    mock .NET. If the forecast fails, the engine's error, traceback and the API log tail are printed.
--expect not-ready  an image built with INSTALL_ML=false: health is 503 naming the forecast engine, a run reports
                    outcome "partial" with the forecast failed, and with BE_REFUSE_RUNS_WHEN_NOT_READY=true it is 503.
--in-container      also check, as the container's user: not root; `import app.main` works; every file under the
                    working directory is readable and none is writable except .cache; no .venv or Kaggle data.

Starts mock_dotnet and the API as subprocesses on localhost; the LLM stays off.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import tempfile
import time
from importlib import import_module
from pathlib import Path

import httpx

# the key the service was started with: production mode (the image's default) needs a real one (CI passes a random key)
KEY = {"X-Internal-Key": os.environ.get("BE_INTERNAL_API_KEY", "dev-internal-key")}
# The coffee_chain CSVs are git-ignored (public repo, README "Datasets"): an image built from a clean checkout has
# none, so the smoke run then uses the multi-POS tenant, which the mock generates in code.
_COFFEE = Path(__file__).resolve().parent.parent / "datasets" / "coffee_chain" / "02_sales_lines.csv"
_TOKEN = "dev-service-token" if _COFFEE.is_file() else "multi-pos-token"
TENANT = {"tenant_id": "demo-coffee-chain" if _COFFEE.is_file() else "demo-multi-pos", "service_token": _TOKEN}
MOCK_AUTH = {"Authorization": f"Bearer {_TOKEN}"}
ML = ("statsmodels", "lightgbm", "sklearn")


class Checks:
    def __init__(self) -> None:
        self.failed: list[str] = []

    def check(self, ok: bool, what: str, detail: object = "") -> None:
        print(f"{'PASS' if ok else 'FAIL'}  {what}" + (f"  ({detail})" if detail != "" else ""))
        if not ok:
            self.failed.append(what)


def check_files(c: Checks, root: Path) -> None:
    """The non-root user must read every file of the service and write none of them, except the cache dir."""
    unreadable, writable = [], []
    for path in [root, *root.rglob("*")]:
        rel = path.relative_to(root)
        if rel.parts[:1] == (".cache",):
            continue
        if not os.access(path, os.R_OK) or (path.is_dir() and not os.access(path, os.X_OK)):
            unreadable.append(str(rel))
        if os.access(path, os.W_OK):
            writable.append(str(rel))
    c.check(not unreadable, "every file readable by this user", f"{len(unreadable)} not: {unreadable[:3]}")
    c.check(not writable, "no file writable by this user (except .cache)", f"{len(writable)}: {writable[:3]}")
    cache = root / ".cache"
    c.check(cache.is_dir() and os.access(cache, os.W_OK), ".cache writable by this user")
    # An empty bytecode cache makes Python read every source file (a stale .pyc could otherwise mask a 600 file).
    fresh_pycache = {**os.environ, "PYTHONPYCACHEPREFIX": tempfile.mkdtemp(prefix="smoke-pyc-")}
    imported = subprocess.run(
        [sys.executable, "-c", "import app.main"], capture_output=True, text=True, env=fresh_pycache
    )
    last_line = (imported.stderr.strip().splitlines() or [""])[-1]
    c.check(imported.returncode == 0, "import app.main as this user", last_line[:200])


def explain(body: dict, api_log: Path) -> None:
    """Why did the forecast not complete? The engine's own warnings (message + traceback), then the API log tail."""
    print("\n--- forecast engine warnings (from the run response):")
    for line in body.get("warnings", {}).get("forecast", []) or ["(none)"]:
        print(line)
    print(f"--- last 40 lines of {api_log}:")
    print("\n".join(api_log.read_text(errors="replace").splitlines()[-40:]))
    print("---")


def start(app: str, port: int, logs: Path, **env: str) -> subprocess.Popen[bytes]:
    full_env = {**os.environ, "BE_LLM_PROVIDER": "", "BE_CACHE_DIR": str(logs / f"cache-{port}"), **env}
    log = (logs / f"{port}.log").open("w")
    return subprocess.Popen(
        [sys.executable, "-m", "uvicorn", app, "--port", str(port)], env=full_env, stdout=log, stderr=log
    )


def wait_for(url: str, proc: subprocess.Popen[bytes], log: Path, seconds: float = 60) -> None:
    """Wait until the server answers; stop at once, with its log, if the process has already exited."""
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            tail = "\n".join(log.read_text(errors="replace").splitlines()[-40:])
            raise SystemExit(f"FAIL  server for {url} exited with code {proc.returncode}; last log lines:\n{tail}")
        try:
            httpx.get(url, timeout=2)  # any HTTP answer (200 or 503) means the server is up
            return
        except httpx.HTTPError:
            time.sleep(0.5)
    raise SystemExit(f"FAIL  {url} did not start within {seconds:.0f} s")


def run_demo(api: str, seconds: float = 600) -> tuple[httpx.Response, dict]:
    """POST the demo run (202, C-024) and poll its state until it ends: (the POST response, the run report; on a
    failed run {"error": ...}; {} when the POST was not accepted)."""
    r = httpx.post(f"{api}/internal/runs", headers=KEY, json=TENANT, timeout=30)
    if r.status_code != 202:
        return r, {}
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        state = httpx.get(f"{api}{r.json()['status_url']}", headers=KEY, timeout=30).json()
        if state["status"] not in ("queued", "running"):
            return r, state.get("result") or {"error": state.get("error")}
        time.sleep(1)
    raise SystemExit(f"FAIL  run {r.json()['run_id']} did not end within {seconds:.0f} s")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--expect", choices=["ready", "not-ready"], default="ready")
    parser.add_argument("--in-container", action="store_true")
    args = parser.parse_args()
    c = Checks()
    logs = Path(os.environ.get("SMOKE_LOG_DIR", "/tmp/brancheye-smoke"))
    logs.mkdir(parents=True, exist_ok=True)

    if args.in_container:
        c.check(os.getuid() != 0, "runs as a non-root user", f"uid {os.getuid()}")
        for path in (".venv", "datasets/rossmann", "datasets/client_demo", "data/external", "notebooks"):
            c.check(not Path(path).exists(), f"image holds no {path}")
        check_files(c, Path.cwd())
        if c.failed:  # the service cannot start correctly; stop before the HTTP checks
            print(f"\n{len(c.failed)} CHECK(S) FAILED: {c.failed}")
            return 1

    import_failures = {}
    for module in ML:  # a real import: an installed package can still fail to load its native library
        try:
            import_module(module)
        except Exception as exc:
            import_failures[module] = f"{type(exc).__name__}: {exc}"[:200]
    if args.expect == "ready":
        c.check(not import_failures, "ML packages import", import_failures or list(ML))
    else:
        c.check(set(import_failures) == set(ML), "ML packages absent (INSTALL_ML=false image)", import_failures)

    print(f"tenant: {TENANT['tenant_id']}")
    procs = [start("mock_dotnet.main:app", 8001, logs), start("app.main:app", 8000, logs)]
    if args.expect == "not-ready":
        procs.append(start("app.main:app", 8002, logs, BE_REFUSE_RUNS_WHEN_NOT_READY="true"))
    try:
        wait_for("http://127.0.0.1:8001/health", procs[0], logs / "8001.log")
        wait_for("http://127.0.0.1:8000/internal/health", procs[1], logs / "8000.log")
        health = httpx.get("http://127.0.0.1:8000/internal/health", headers=KEY)  # details need the key (P2-7)
        open_health = httpx.get("http://127.0.0.1:8000/internal/health")  # the probe's view: the status only
        run, body = run_demo("http://127.0.0.1:8000")
        published = httpx.get("http://127.0.0.1:8001/ai/results/forecasts", headers=MOCK_AUTH).json()["items"]
        forecast, outcome = body.get("status", {}).get("forecast"), body.get("outcome")

        if args.expect == "ready":
            c.check(health.status_code == 200 and health.json() == {"status": "ok"}, "health 200 ok", health.text)
            c.check(run.status_code == 202, "run accepted with 202", run.status_code)
            c.check(forecast == "completed", "forecast engine completed", forecast)
            c.check(outcome == "completed", "run outcome completed", outcome)
            c.check(len(published) >= 1, "forecast published to .NET", len(published))
            if forecast != "completed":
                explain(body, logs / "8000.log")
        else:
            missing = health.json().get("missing", {}) if health.status_code == 503 else {}
            c.check(health.status_code == 503 and "forecast" in missing, "health 503 names the forecast", health.text)
            c.check(
                open_health.json() == {"status": "not_ready"}, "health without the key: status only", open_health.text
            )
            c.check(run.status_code == 202 and forecast == "failed", "run 202 with forecast failed", forecast)
            c.check(outcome == "partial", "run outcome partial, not completed", outcome)
            c.check(not published, "no forecast published", len(published))
            wait_for("http://127.0.0.1:8002/internal/health", procs[2], logs / "8002.log")
            refused, _ = run_demo("http://127.0.0.1:8002")
            c.check(refused.status_code == 503, "flag on: run refused with 503", refused.text[:120])
    finally:
        for p in procs:
            p.terminate()
        for p in procs:
            try:
                p.wait(timeout=10)
            except subprocess.TimeoutExpired:
                p.kill()

    print(f"\n{'ALL CHECKS PASSED' if not c.failed else f'{len(c.failed)} CHECK(S) FAILED: {c.failed}'}")
    return 1 if c.failed else 0


if __name__ == "__main__":
    sys.exit(main())
