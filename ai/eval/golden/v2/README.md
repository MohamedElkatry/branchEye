# Golden evaluation set v2 (frozen 23 Dec 2026)

Every v1 case, unchanged, plus 16 multi-domain cases (group `multi`: 9 English, 7 Arabic). v1 had none, so the rule for
turning the specialists on (plan `docs/plans/ASSISTANT_AGENTS.md` §6.2) could not be measured on it. Same fake .NET data
as v1. Frozen before any model ran on it; `tests/test_golden_set.py` fails on any change.

New fields: `expect_all_tools` (every part's tool must be called, in any order; replaces the first-tool check) and
`expect_tier` (what the router should choose; reported, not part of a pass). The cases and the router's word lists were
written by the same author on the same day, so routing on them says little about real users' wording.

    python -m eval.benchmark                      # single agent vs router + specialists, and the rule's verdict
