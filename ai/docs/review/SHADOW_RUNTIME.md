# Chronos-3 shadow runtime benchmark (not an SLA)

23 Dec 2026, `python -m eval.shadow_runtime --branches 5 25 100 200 --days 400` with `HF_HUB_OFFLINE=1`: the real
pinned Chronos-3 (`amazon/chronos-3-small@807c03969daa`), the shadow's limits as set (budget 600 s per tenant, hard
timeout 900 s), synthetic tenants (`eval.runtime_scale.synthetic_snapshot`), one spawned candidate process per tenant
as at night, model load included. Machine: a development Mac (macOS 27.2, arm64, CPU only).

| Branches | Days | Eligible | Scored | Batches | Outcome | Wall time |
|---|---|---|---|---|---|---|
| 5 | 400 | 5 | 5 | 1 | completed | 2.8 s |
| 25 | 400 | 25 | 25 | 1 | completed | 2.9 s |
| 100 | 400 | 100 | 100 | 1 | completed | 6.0 s |
| 200 | 400 | 200 | 200 | 2 | completed | 9.3 s |

**What this measures:** the nightly shadow itself: one forward forecast per eligible branch (contexts of up to 512
days, batches of 128 as in production). It does not include the production forecast, whose time is dominated by Rule
7's backtests (192 branches took over 90 minutes in the image, 21 Dec 2026), nor Stage 1's offline rolling-origin
evaluation (many origins), which is not a nightly job.

**What it does not show yet:** the production image's CPU, the real tenants' sizes and history lengths, and several
tenants sharing a machine. The 10/15-minute limits become production SLAs only after this benchmark runs there
(`docs/plans/CHRONOS3_SHADOW_PLAN.md` §10). Coverage is recorded every night either way (scored share per tenant).
