# ADR-0002: A broken deployment must say so (run `outcome`, health 503)

Date: 16 Dec 2026 · Status: accepted (Mohamed, Phase 0 decision D1). The 503 on `POST /internal/runs` is built but off,
pending the .NET developer's confirmation.

## Context
The production image shipped without the forecasting packages. Every run's forecast failed, yet `/internal/health`
answered `200 ok` and `POST /internal/runs` answered `200` (audit F-01, baseline N-01). The audit suggested turning
`ImportError` into `ModelError`, but the forecast engine serves seasonal naive on `ModelError`, so that would have hidden
the fault even better: a broken image would quietly serve the baseline everywhere.

## Options
1. Keep HTTP 200 and only add a top-level `outcome` to run responses. Weak: health checks still pass.
2. Crash at startup when a package is missing. Loud, but it also takes down the chat endpoint, which needs none of them.
3. **A readiness check** (`app/readiness.py`) that imports each engine's packages once; health answers 503 naming them;
   runs carry `outcome`; a refused run answers 503 before any .NET call (behind `BE_REFUSE_RUNS_WHEN_NOT_READY`).

## Decision
Option 3. `ImportError` (or an `OSError` from a native library, as with LightGBM without `libgomp1`) becomes
`MissingDependencyError`, never `ModelError`. The engine is `failed` with "missing package: …". Contract change C-001
in `docs/dotnet/CONTRACTS_CHANGELOG.md`.

## Consequences
- .NET alerts on `outcome != "completed"` and treats health 503 as unhealthy. The Docker `HEALTHCHECK` uses the same
  endpoint.
- Until the .NET developer confirms the scheduler handles a 503 from runs, that part stays off; with it off a broken
  run answers 200 with `outcome: "partial"`.
- CI proves both paths on the built image: with `ml` the demo forecast completes and is published; without `ml`
  health is 503 and the run is not `completed`.
