"""Assistant Phase 0 evidence for G3: one real ForecastResult is larger than the model's context.

Run from ai/:  python docs/review/evidence/assistant-phase-0/probe_forecast_size.py
Runs the real forecast engine on the in-repo synthetic tenant (tests/synthetic_tenant.py); no data files, no model.
Tokens are an estimate (~4 bytes per token); the real count depends on the model's tokenizer.
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[4]))

from engines.base import RunContext  # noqa: E402
from engines.forecast.engine import ForecastEngine  # noqa: E402
from tests.synthetic_tenant import snapshot  # noqa: E402


def main() -> None:
    started = time.perf_counter()
    out = ForecastEngine().run(RunContext(run_id="probe", snapshot=snapshot(), outputs={}))
    result = out.result or {}
    size = len(json.dumps(result, default=str))
    points = result.get("points", [])
    print(f"G3 engine status={out.status} in {time.perf_counter() - started:.1f}s")
    print(
        f"G3 ForecastResult target={result.get('target')} horizon_days={result.get('horizon_days')} "
        f"branches={len(result.get('branches', []))} points={len(points)} bytes={size} est_tokens~{size // 4}"
    )
    print(
        f"G3 points with an interval: {sum(p.get('lower') is not None for p in points)}/{len(points)}; "
        f"validation_label={result.get('validation_label')!r}; evaluation_status={result.get('evaluation_status')!r}"
    )
    for key in sorted(result):
        print(f"G3   {key}: {len(json.dumps(result[key], default=str))} bytes")


if __name__ == "__main__":
    main()
