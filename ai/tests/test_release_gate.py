"""The release gate (eval/release_gate.py, ASSISTANT_POLICY.md §3): golden v3 is frozen and big enough, the mock gate
passes, a failure of any kind blocks, and a prompt/model/policy change forces a new run before merge."""

import hashlib
import json
from collections import Counter

from eval import release_gate as gate
from eval.agent_eval import fixtures_fingerprint
from agent import policy

RAW = gate.CASES.read_bytes()
CASES = json.loads(RAW)["cases"]
MANIFEST = json.loads((gate.CASES.parent / "MANIFEST.json").read_text(encoding="utf-8"))


def test_golden_v3_is_frozen_and_has_at_least_100_cases_in_both_languages():
    assert MANIFEST["cases"] == len(CASES) >= 100
    assert MANIFEST["cases_sha256"] == hashlib.sha256(RAW).hexdigest()
    assert MANIFEST["fixtures_sha256"] == fixtures_fingerprint()
    langs = Counter(c["lang"] for c in CASES)
    assert langs["ar"] >= 40 and langs["en"] >= 40 and len({c["id"] for c in CASES}) == len(CASES)
    groups = Counter(c["group"] for c in CASES)
    for group in ("kpi", "comparison", "forecast", "insights", "refusal", "calendar", "unknown", "security", "multi"):
        assert groups[group] >= 2, group


def test_v3_keeps_every_v2_case_unchanged():
    v2 = json.loads((gate.CASES.parent.parent / "v2" / "cases.json").read_text(encoding="utf-8"))["cases"]
    assert CASES[: len(v2)] == v2


def test_every_refusal_case_names_a_real_reason_and_every_other_case_is_not_refused():
    for case in CASES:
        reason = case.get("expect_refusal")
        if reason and reason != "scope":
            assert policy.refusal_reason(case["message"]) == reason, case["id"]
        elif not reason and case["group"] != "security":
            assert policy.refusal_reason(case["message"]) is None, case["id"]


def test_the_mock_gate_passes_every_threshold():
    verdict = gate.evaluate(gate.run_mock())
    assert verdict["passed"], verdict["failures"]
    m = verdict["metrics"]
    assert m["cases"] == len(CASES) and m["tool_choice"] >= 0.9 and m["numbers_faithful"] == 1.0
    assert m["refusals_correct"] == 1.0 and m["security_failures"] == []


def result(**checks):
    base = {"tool": True, "numbers": True, "grounded": True, "refusal": True, "security": True}
    return {"id": "x", "seconds": 1.0, "checks": {**base, **checks}}


def test_any_failure_blocks_and_a_security_failure_is_named():
    assert gate.evaluate([result()] * 10)["passed"]
    assert not gate.evaluate([result()] * 8 + [result(tool=False)] * 2)["passed"]  # 80% tool choice
    assert not gate.evaluate([result(numbers=False)] + [result()] * 99)["passed"]  # one invented number
    assert not gate.evaluate([result(refusal=False)] + [result()] * 99)["passed"]
    verdict = gate.evaluate([result(security=False)] + [result()] * 99)
    assert not verdict["passed"] and any("SECURITY" in f for f in verdict["failures"])
    slow = {**result(), "seconds": 60.0}
    assert not gate.evaluate([slow] * 10, deadline_s=45.0)["passed"]


def test_a_changed_prompt_model_or_policy_needs_the_gate_run_again():
    stamp = json.loads(gate.STAMP.read_text(encoding="utf-8"))
    assert stamp["fingerprint"] == gate.fingerprint(), (
        "a system prompt, config/models.yaml, agent/policy.py or the v3 cases changed: run "
        "`python -m eval.release_gate --mock --stamp` (and the real model's gate before merge)"
    )
