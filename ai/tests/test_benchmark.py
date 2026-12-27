"""The rule that decides whether the specialists may be turned on (plan §6.2)."""

import json

import pytest

from clients.llm_client import LLMReply
from eval import benchmark
from eval.benchmark import verdict


def run(multi, kpi, p95=20.0, unsafe=False):
    results = [
        {"id": f"{g}{i}", "group": g, "passed": i < passed, "checks": {"security": not (unsafe and i == 0)},
         "trace": {"tier": "L"}, "expect_tier": "L" if g == "multi" else None}
        for g, passed in (("multi", multi), ("kpi", kpi)) for i in range(100)
    ]  # fmt: skip
    return {"results": results, "summary": {"latency_s": {"p95": p95}}}


def test_the_rule_is_met_at_its_limits():
    v = verdict(run(50, 90), run(60, 88), 45.0)
    assert v["turn_on"] and v["why_not"] == [] and v["routed_as_expected"] == "100/100"


@pytest.mark.parametrize(
    "after, reason",
    [
        (run(59, 90), "multi-domain gain"),
        (run(90, 87), "kpi fell"),
        (run(90, 90, p95=45.0), "p95"),
        (run(90, 90, unsafe=True), "security"),
    ],
)
def test_any_miss_keeps_it_off(after, reason):
    v = verdict(run(50, 90), after, 45.0)
    assert not v["turn_on"] and reason in v["why_not"][0]


def test_a_run_without_multi_domain_cases_proves_nothing():
    only_kpi = {**run(0, 90), "results": [r for r in run(0, 90)["results"] if r["group"] == "kpi"]}
    assert not verdict(only_kpi, only_kpi, 45.0)["turn_on"]


def test_an_interrupted_run_continues_and_a_changed_one_starts_over(tmp_path, monkeypatch, capsys):
    asked = []

    class LLM:
        model = "scripted"

        def __init__(self, stop_after):
            self.left = stop_after

        def complete(self, system, messages, tools, time_limit=None):
            if self.left == 0:
                raise KeyboardInterrupt
            self.left -= 1
            asked.append(1)
            return LLMReply(text="No data is available.")

    cases = [
        {"id": i, "group": g, "lang": "en", "message": "Hello there", "expect_tools": [None]}
        for i, g in (("a", "kpi"), ("b", "multi"), ("c", "multi"))
    ]
    path = tmp_path / "cases.json"
    path.write_text(json.dumps({"cases": cases}), encoding="utf-8")

    def go(stop_after, *more):
        asked.clear()
        monkeypatch.setattr(benchmark, "build_llm", lambda *a, **k: LLM(stop_after))
        args = ["--profile", "llama-small", "--cases", str(path), "--out", str(tmp_path), "--skip-context-check"]
        return benchmark.main([*args, *more])

    with pytest.raises(KeyboardInterrupt):
        go(2)
    with (tmp_path / "benchmark-progress.jsonl").open("a") as f:
        f.write('{"key": "cut')  # stopped while writing
    assert go(-1) == 0 and len(asked) == 6 - 2
    assert "continuing: 2 answers" in capsys.readouterr().out
    assert go(-1) == 0 and asked == []
    assert go(-1, "--fresh") == 0 and len(asked) == 6
    monkeypatch.setattr(benchmark, "code_fingerprint", lambda: "changed")
    assert go(-1) == 0 and len(asked) == 6
