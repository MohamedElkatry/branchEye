"""Root cause of failed bench runs (eval/model_bench/rca.py), with scripted models: no weights, same pipeline."""

import json

import pytest

from clients.llm_client import LLMReply
from contracts.tools import ToolCall
from eval.model_bench import rca, run
from eval.model_bench.reader import Reading

CASES = {c["id"]: c for c in json.loads(run.CASES.read_text(encoding="utf-8"))["cases"]}


class Rounds:
    """A scripted model that calls tools over several rounds, then answers."""

    model = "scripted"

    def __init__(self, rounds, text):
        self.rounds, self.text, self.n = rounds, text, 0

    def complete(self, system, messages, tools, time_limit=None):
        self.n += 1
        if self.n <= len(self.rounds):
            calls = self.rounds[self.n - 1]
            return LLMReply(
                tool_calls=[ToolCall(id=f"c{self.n}{i}", name=n, arguments=a) for i, (n, a) in enumerate(calls)],
                stop_reason="tool_use",
            )
        return LLMReply(text=self.text, stop_reason="end_turn")


def _run(case_id, rounds, text):
    case = CASES[case_id]
    row = run.run_case(Rounds(rounds, text), case)
    row.update(seed=101, hidden=False, model="scripted")
    row.update(run.score(case, row["answer"], row["calls"], row["rounds"], set(row["allowed_numbers"]),
                         set(row["identifiers"]), row["leaks"], row["trace"], row["raw_text"]))  # fmt: skip
    return case, row


def test_a_restated_threshold_the_validator_removes_is_not_the_models_fault():
    case, row = _run(
        "cond_waste_then_supplier_en",
        [
            [("get_kpis", {"branch_id": "R3", "period": "this_month"})],
            [("get_supplier_prices", {"branch_id": "R3", "period": "this_month"})],
        ],  # fmt: skip
        "Since waste was above 4%, I checked supplier prices for R3.\n"
        "Al Bunn Trading raised Arabica beans 1kg from 53.9 to 61.5 SAR, up 14.1%.",
    )
    assert not row["completed"] and not row["checks"]["grounded"]
    c = rca.classify(row, case)
    assert c["primary"] == "validator_fp" and not c["model_caused"]
    assert [x["category"] for r in c["removals"] for x in r["culprits"]] == ["user_number"]


def test_a_count_in_words_the_validator_removes_is_a_number_word():
    case, row = _run(
        "par_waste_three_en",
        [[("get_waste_summary", {"period": "this_month"})]],
        "This month's waste cost for the three Riyadh branches is below.\n"
        "- Olaya (R1): 14,420 SAR\n- Al Malqa (R2): 4,710 SAR\n- Al Sulimaniyah (R3): 8,470 SAR",
    )
    c = rca.classify(row, case)
    assert [x["category"] for r in c["removals"] for x in r["culprits"]] == ["number_word"]
    assert c["primary"] == "validator_fp"


def test_a_number_the_model_worked_out_is_computed_and_its_fault():
    case, row = _run(
        "par_waste_three_en",
        [[("get_waste_summary", {"period": "this_month"})]],
        "- Olaya (R1): 14,420 SAR\n- Al Malqa (R2): 4,710 SAR\n- Al Sulimaniyah (R3): 8,470 SAR\n"
        "Together the three branches wasted 27,600 SAR.",
    )
    c = rca.classify(row, case)
    cats = [x["category"] for r in c["removals"] for x in r["culprits"]]
    assert "computed" in cats  # 14,420 + 4,710 + 8,470
    assert c["primary"] == "evidence" and c["model_caused"]


def test_fan_out_past_the_round_cap_is_planning_and_retries_of_refused_calls_are_counted():
    per_branch = [(t, {"branch_id": b, "period": "this_month"}) for t in ("get_kpis", "get_waste_summary") for b in
                  ("R1", "R2", "R3")]  # fmt: skip
    case, row = _run("key_profit_en", [per_branch, per_branch[4:]], "Profit fell in Riyadh.")
    c = rca.classify(row, case)
    assert c["primary"] == "planning"
    notes = " ".join(c["notes"])
    assert "fan-out: 6 calls in one round" in notes
    assert "2 of them retries of a refused call" in notes
    assert "orchestrator" in c["stages"]


def test_a_year_after_a_month_is_context_not_an_untraced_figure():
    assert rca._year_only([2026.0], "covering December 2026.")
    assert not rca._year_only([2026.0, 15.0], "covering December 2026, 15 more")


def _b_row(case_id, intent, **over):
    from tests.test_model_bench_hybrid import ScriptedJSON

    llm = ScriptedJSON(intent)
    row = run.run_case_b(llm, CASES[case_id])
    row.update(arch="B", **over)
    return row


def test_a_hybrid_run_with_the_wrong_workflow_is_an_intent_failure():
    row = _b_row("key_profit_en", {"workflow": "kpi", "city": "Riyadh", "period": "this_month"})
    c = rca.classify_b(row, CASES["key_profit_en"])
    assert not row["completed"] and c["primary"] == "intent" and c["model_caused"]


@pytest.fixture
def words_unread(monkeypatch):
    """The model's form as it stands: the word reader (eval/model_bench/reader.py) would put these two right."""
    for name in ("read", "earlier"):
        monkeypatch.setattr(f"eval.model_bench.hybrid.{name}", lambda *_, **__: Reading(dated=True))


def test_a_hybrid_run_with_the_wrong_period_is_an_intent_failure(words_unread):
    row = _b_row("key_profit_eg", {"workflow": "profit_drivers", "city": "Riyadh", "period": "last_month"})
    c = rca.classify_b(row, CASES["key_profit_eg"])
    assert c["primary"] == "intent" and "wrong period or branches" in c["notes"]


def test_a_question_no_workflow_covers_is_a_design_gap_not_the_model():
    assert rca._covered(["get_supplier_prices", "get_waste_summary"])
    assert not rca._covered(["get_inventory_status", "get_staffing_plan"])


def test_a_hybrid_kpi_answer_for_the_wrong_metric_is_an_intent_failure(words_unread):
    row = _b_row("single_sales_eg", {"workflow": "kpi", "branches": ["R1"], "period": "this_month",
                                     "metric": "operating_profit"})  # fmt: skip
    c = rca.classify_b(row, CASES["single_sales_eg"])
    assert not row["completed"] and c["primary"] == "intent"


def test_a_field_the_reader_changed_is_not_the_models_mistake():
    changed = {"metric": ["labour_pct", "labour_cost"], "period": ["today", "last_week"]}
    row = {"checks": {"args": False, "values": False}, "calls": [], "bad_replies": 0, "error": "", "answer": "",
           "intent": {"workflow": "kpi", "metric": "labour_cost"}, "trace": {"words_over_model": changed}}  # fmt: skip
    c = rca.classify_b(row, {})
    assert c["primary"] == "reader" and not c["model_caused"]
    row["trace"]["words_over_model"] = {
        "branches": [None, ["R1"]]
    }  # it changed something else: the metric is the model's
    assert "intent" in rca.classify_b(row, {})["stages"]
