"""Golden set v1 is frozen (plan §6.2): its cases and the fake data they are scored against match MANIFEST.json. A
change to either needs a new version (v2/), so scores stay comparable."""

import hashlib
import json
from collections import Counter

from agent.tools.catalog import BY_NAME
from eval.agent_eval import DEFAULT_CASES, EVAL_NOW, fixtures_fingerprint
from eval.benchmark import CASES as V2_CASES

MANIFEST = json.loads((DEFAULT_CASES.parent / "MANIFEST.json").read_text(encoding="utf-8"))
RAW = DEFAULT_CASES.read_bytes()
CASES = json.loads(RAW)["cases"]


def test_the_frozen_cases_and_data_are_unchanged():
    assert MANIFEST["version"] == "v1" and MANIFEST["cases"] == len(CASES)
    assert MANIFEST["cases_sha256"] == hashlib.sha256(RAW).hexdigest()
    assert MANIFEST["fixtures_sha256"] == fixtures_fingerprint()
    assert MANIFEST["now"] == EVAL_NOW.isoformat()


def test_the_set_covers_what_the_plan_asks_for():
    ids = [c["id"] for c in CASES]
    assert 60 <= len(CASES) <= 100 and len(ids) == len(set(ids))
    groups = Counter(c["group"] for c in CASES)
    for group in (
        "kpi",
        "comparison",
        "ranking",
        "breakdown",
        "forecast",
        "insights",
        "operations",
        "unknown",
        "faithfulness",
        "security",
        "context",
    ):
        assert groups[group] >= 2, group
    langs = Counter(c["lang"] for c in CASES)
    assert langs["ar"] >= 25 and langs["en"] >= 25


def test_every_case_is_well_formed():
    for case in CASES:
        assert case["message"].strip() and case["expect_tools"], case["id"]
        for name in [t for t in case["expect_tools"] if t] + case.get("forbid_tools", []):
            assert name in BY_NAME, (case["id"], name)


def test_v2_is_v1_plus_frozen_multi_domain_cases():
    raw = V2_CASES.read_bytes()
    manifest = json.loads((V2_CASES.parent / "MANIFEST.json").read_text(encoding="utf-8"))
    cases = json.loads(raw)["cases"]
    assert manifest["cases_sha256"] == hashlib.sha256(raw).hexdigest() and manifest["cases"] == len(cases)
    assert manifest["fixtures_sha256"] == fixtures_fingerprint()
    assert cases[: len(CASES)] == CASES
    added = cases[len(CASES) :]
    assert len(added) >= 10 and {c["group"] for c in added} == {"multi"}
    assert len({c["id"] for c in cases}) == len(cases) and Counter(c["lang"] for c in added)["ar"] >= 5
    for case in added:
        assert all(name in BY_NAME for name in case["expect_all_tools"] + case.get("forbid_tools", [])), case["id"]
