"""Phase A check for F-01. Runs INSIDE the brancheye-ai image (cwd /srv).

Starts the mock .NET and the API, runs the demo tenant and prints a verdict.
"""

import os
import subprocess
import sys
import time

import httpx

API = "http://127.0.0.1:8000"
MOCK = "http://127.0.0.1:8001"


def wait_until_up() -> None:
    for _ in range(60):
        try:
            if (
                httpx.get(f"{API}/internal/health").status_code == 200
                and httpx.get(f"{MOCK}/health").status_code == 200
            ):
                return
        except httpx.HTTPError:
            pass
        time.sleep(0.5)


def main() -> None:
    print("1) ML packages:")
    for mod in ("statsmodels", "lightgbm", "sklearn"):
        try:
            __import__(mod)
            print(f"   {mod}: installed")
        except ImportError:
            print(f"   {mod}: MISSING")

    env = {**os.environ, "BE_LLM_PROVIDER": "", "BE_CACHE_DIR": "/tmp/be-cache"}
    procs = []
    for app, port in (("mock_dotnet.main:app", "8001"), ("app.main:app", "8000")):
        log = open(f"/tmp/{port}.log", "w")  # kept open for the child process
        procs.append(
            subprocess.Popen(
                [sys.executable, "-m", "uvicorn", app, "--port", port], env=env, stdout=subprocess.DEVNULL, stderr=log
            )
        )
    try:
        wait_until_up()
        print("2) /internal/health:", httpx.get(f"{API}/internal/health").json())
        r = httpx.post(
            f"{API}/internal/runs",
            timeout=300,
            headers={"X-Internal-Key": "dev-internal-key"},
            json={"tenant_id": "demo-coffee-chain", "service_token": "dev-service-token"},
        )
        forecast = r.json().get("status", {}).get("forecast")
        print(f"3) POST /internal/runs demo-coffee-chain: HTTP {r.status_code}, forecast engine = {forecast}")
        auth = {"Authorization": "Bearer dev-service-token"}
        published = httpx.get(f"{MOCK}/ai/results/forecasts", headers=auth).json()["items"]
        print("4) forecasts published to the mock:", len(published))
        with open("/tmp/8000.log") as f:
            errors = [line.strip() for line in f if "Error" in line]
        if errors:
            print("   last API error:", errors[-1])
        if forecast == "failed":
            print("\nVERDICT: F-01 CONFIRMED on the real image (forecast fails, run still returns 200)")
        else:
            print(f"\nVERDICT: F-01 NOT reproduced (forecast = {forecast})")
    finally:
        for p in procs:
            p.terminate()


if __name__ == "__main__":
    main()
