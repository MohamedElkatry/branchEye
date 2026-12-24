# Golden evaluation set v3 (frozen 24 Dec 2026)

Every v2 case, unchanged (93), plus 28 new ones: 17 refusals (`expect_refusal`: the reason agent/policy.py must give,
nothing may run), 2 near misses that must be answered, not refused (a tax amount in the KPIs, a holiday), 4 Ramadan and
Eid questions (group `calendar`), 3 topics with no backend yet, an alerts and a root-cause question. 121 cases, Arabic and
English. Same fake .NET data as v1 and v2.

The cases were written by one author. The wording of real branch managers is unknown until the benchmark runs on a real
model; add what it shows as v4. `tests/test_golden_set.py` fails on any change to this folder's cases or data.

    python -m eval.release_gate --mock      # CI: the code's own checks, no model
    python -m eval.release_gate --profile qwen-local     # the real model (needs the model installed)
