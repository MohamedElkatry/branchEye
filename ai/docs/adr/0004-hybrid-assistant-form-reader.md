# ADR-0004: Hybrid assistant: a small model fills a form, code does the rest

Date: 29 Dec 2026 · Status: **Proposed**. The owner chose the Hybrid on 28 Dec. This record still needs his sign-off,
because it changes one rule of ADR-0003. Evidence: `docs/review/MODEL_BENCH.md` (sections 1, 7 and 17).

## Context
ADR-0003 says that no LLM routes, delegates or authorizes. On the target server (4 vCPU, 8 GB, CPU only, 45 s), a local
3 to 8B model is too weak and too slow to run open tool loops (Autonomous) reliably. The 29 Dec benchmark compared two
paths on 195 runs and 4 models:
- **A, Autonomous:** the model picks tools in a loop and writes the answer.
- **B, Hybrid:** the model turns the question into a short form (what is asked, which branches, which period, which
  topics). Code reads the same question again, picks the tools, checks the evidence and writes the whole answer.

## Options
1. **Keep ADR-0003 as written** (code router plus model loops). On these models, the loops cost the most time and
   produced the most errors.
2. **Hybrid.** The model's only output is a form that code validates. Code fields (measure, city, period, "except",
   condition) override the model's fields when the question states them.
3. **A larger model** (27B). It does not fit the server's memory, and it was dropped on 28 Dec.

## Decision (proposed)
Option 2. The one change to ADR-0003: **the model fills the form that chooses the route.** Everything else stays:
- the form is checked by code against a closed schema (`eval/model_bench/hybrid.py`);
- tenant and branch scope come only from the session (C-034) and are checked by the Tool Gateway, never by the model;
- numbers come only from tool results and are written by code; the model never writes a number or a cause;
- the explanation the model writes is off by default (`--explain` in the bench); turning it on needs its own evaluation.

## Consequences
- Measured on the fake .NET with Qwen3.5-4B: 166 to 192 of 195 runs, and 51 to 104 of 120 runs on 40 new questions.
  The middle answer time fell from 8.4 s to 2.0 s on the Mac. There were no leaks and no invented numbers.
- The Hybrid lives in the bench (`eval/model_bench/hybrid.py`, `reader.py`). Moving it into the product is a separate step,
  behind a flag that stays off. It needs the real server run (gate 2) and the cache isolation tests first.
- A question the form cannot hold (an item name, an unknown city, "yesterday") must get a clear limitation, never an
  answer for something else. That is not complete today (`MODEL_BENCH.md` section 17).
- Results on `mock_dotnet` give at most **Mock Integration Ready**.
