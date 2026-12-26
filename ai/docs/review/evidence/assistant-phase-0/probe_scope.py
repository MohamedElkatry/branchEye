"""Assistant Phase 0 evidence for G2: forecast results reach a user outside their branch scope.

Run from ai/:  python docs/review/evidence/assistant-phase-0/probe_scope.py
In-process mock .NET (mock_dotnet.main, FastAPI TestClient). Two fake forecast runs for branches 3, 5 and 8 are
published with the service token, then a user scoped to branch 3 reads them through the Tool Gateway.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[4]))

from agent.tool_gateway import ToolGateway  # noqa: E402
from clients.dotnet_client import DotNetClient  # noqa: E402
from contracts.tools import ToolCall, UserContext  # noqa: E402
from mock_dotnet.main import app  # noqa: E402

TENANT = "demo-coffee-chain"
SERVICE = {"Authorization": "Bearer dev-service-token", "X-Tenant-Id": TENANT}


def fake_forecast(day: str, branches: list[str]) -> dict[str, Any]:
    points = [
        {"branch_id": b, "date": "2026-12-23", "horizon_days": h, "point": 1000.0 * int(b) + h}
        for b in branches
        for h in range(1, 15)
    ]
    run = {"tenant_id": TENANT, "created_at": f"2026-12-{day}T02:00:00"}
    return {"run": run, "target": "net_sales", "branches": [{"branch_id": b} for b in branches], "points": points}


def main() -> None:
    tc = TestClient(app)
    for day in ("20", "21"):
        assert tc.post("/ai/results/forecasts", json=fake_forecast(day, ["3", "5", "8"]), headers=SERVICE).is_success
    client = DotNetClient(base_url="http://testserver", service_token="unused", tenant_id=TENANT, http=tc)
    user = UserContext(
        tenant_id=TENANT,
        user_id="u3",
        role="branch_manager",
        branch_ids=["3"],
        permissions=["forecast.read"],
        user_token="dev-service-token",  # the mock maps tokens to tenants; its token check is not per user
    )
    gw = ToolGateway(client, user)
    for args in ({}, {"branch_id": "3", "horizon_days": 7}):
        r = gw.execute(ToolCall(id="x", name="get_forecast", arguments=args))
        items = r.data["items"]
        branches = sorted({p["branch_id"] for it in items for p in it["points"]})
        points = sum(len(it["points"]) for it in items)
        print(
            f"G2 user scope ['3'], args={args}: ok={r.ok} runs={len(items)} branches_in_points={branches} "
            f"points={points} bytes={len(json.dumps(r.data))}"
        )


if __name__ == "__main__":
    main()
