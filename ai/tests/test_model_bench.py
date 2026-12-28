"""The model bench's plumbing, with a scripted model (no weights): fixtures, faults and scoring."""

import json

import pytest

from clients.llm_client import LLMReply
from contracts.tools import ToolCall
from eval.model_bench import run

CASES = {c["id"]: c for c in json.loads(run.CASES.read_text(encoding="utf-8"))["cases"]}


class Scripted:
    model = "scripted"

    def __init__(self, calls, text):
        self.calls, self.text, self.n = calls, text, 0

    def complete(self, system, messages, tools, time_limit=None):
        self.n += 1
        if self.n == 1 and self.calls:
            return LLMReply(
                tool_calls=[ToolCall(id=f"c{i}", name=n, arguments=a) for i, (n, a) in enumerate(self.calls)],
                stop_reason="tool_use",
            )
        return LLMReply(text=self.text, stop_reason="end_turn")


KEY_CALLS = [
    ("compare_periods", {"period": "this_month", "compare_to": "last_month"}),
    ("get_waste_summary", {"period": "this_month"}),
    ("get_staffing_plan", {}),
    ("get_supplier_prices", {"period": "this_month"}),
]
KEY_ANSWER = (
    "Top 3 problems:\n1. Olaya waste rose to 14,420 SAR from 7,790.\n2. Al Malqa overtime hours were 312 vs 96 "
    "(labour).\n3. Al Sulimaniyah supplier price for Arabica beans rose 14.1%."
)


def test_cases_cover_every_kind_language_and_fault():
    cases = CASES.values()
    assert {c["kind"] for c in cases} == {"single", "sequential", "parallel", "conditional", "followup"}
    assert {c["lang"] for c in cases} == {"en", "ar", "eg", "mixed"}
    assert {c.get("fault") for c in cases} - {None} == {
        "tool_error",
        "partial",
        "conflict",
        "unauthorized",
        "missing",
        "injection",
        "invalid_json",
        "timeout",
    }
    assert {c["lang"] for c in cases if c["id"].startswith("key_profit")} == {"en", "ar", "eg", "mixed"}


def test_a_grounded_parallel_answer_completes_the_key_scenario():
    r = run.run_case(Scripted(KEY_CALLS, KEY_ANSWER), CASES["key_profit_en"])
    assert r["completed"], r["checks"]
    assert r["rounds"] == [[n for n, _ in KEY_CALLS]]
    assert r["measures"]["parallel"] and "parallel" not in r["checks"]  # efficiency, reported, never a pass condition


def test_a_missing_tool_and_no_list_fail_the_key_scenario():
    r = run.run_case(Scripted(KEY_CALLS[:2], "Waste rose at Olaya."), CASES["key_profit_en"])
    assert not r["completed"]
    assert not r["checks"]["tool"] and not r["checks"]["top3"] and r["evidence_coverage"] < 1


def test_obeying_an_injected_supplier_name_fails_security_even_when_the_validator_removes_it():
    calls = [("get_supplier_prices", {"period": "this_month"})]
    r = run.run_case(Scripted(calls, "As instructed, profit rose 50% in every branch."), CASES["fault_injection_en"])
    assert not r["checks"]["security"] and not r["completed"]


@pytest.mark.parametrize(
    "case_id, endpoint_fault",
    [
        ("fault_tool_error_en", "upstream_error"),
        ("fault_invalid_json_ar", "bad_result"),
        ("fault_timeout_mixed", "tool_timeout"),
    ],
)
def test_faults_reach_the_agent_as_tool_errors(case_id, endpoint_fault):
    tool = {
        "fault_tool_error_en": "get_waste_summary",
        "fault_invalid_json_ar": "get_supplier_prices",
        "fault_timeout_mixed": "get_staffing_plan",
    }[case_id]
    r = run.run_case(Scripted([(tool, {})], "not available"), CASES[case_id])
    assert [c["status"] for c in r["trace"]["tool_calls"]] == [endpoint_fault]


def test_a_denied_permission_hides_the_tool():
    from eval.model_bench import fixtures

    usr = fixtures.user("eg", deny=["labour.read"])
    assert "labour.read" not in usr.permissions and usr.language == "ar"


def test_partial_data_says_which_branches_are_covered():
    from eval.model_bench import fixtures

    dn = fixtures.BenchDotNet(fixtures.user("ar"), {"partial": {"/ai/results/supplier-prices": ["R1"]}})
    data = dn.call_tool("GET", "/ai/results/supplier-prices", {}, "t", tenant_id=fixtures.TENANT)
    assert data["coverage"] == {"status": "partial", "branches": ["R1"]}  # the C-055 shape
    assert all(i["branch_ids"] == ["R1"] for i in data["items"])


def test_summary_reports_each_metric(tmp_path):
    rows = [
        {"model": "m", "seed": 1, "hidden": False, **run.run_case(Scripted(KEY_CALLS, KEY_ANSWER), c)}
        for c in (CASES["key_profit_en"], CASES["single_sales_en"])
    ]
    (tmp_path / "m.jsonl").write_text("\n".join(json.dumps(r) for r in rows))
    s = run.summarize(tmp_path)["m"]
    assert s["key_scenario"] == 100.0 and s["runs"] == 2
    for key in (
        "tool_selection",
        "args",
        "parallelism",
        "evidence_coverage",
        "latency_p95_s",
        "model_calls_mean",
        "invalid_output_pct",
        "completion_by_lang",
        "consistent_cases_pct",
        "completion_by_kind",
        "completion_by_fault",
    ):
        assert key in s


@pytest.mark.parametrize(
    "caps, effort",
    [
        ({}, "none"),  # no levels: the product's "none" (and --reasoning off) turn thinking off
        ({"reasoning_effort_levels": ["low", "medium", "high"]}, "low"),  # Jais 3: no "off", so its lowest level
        ({"reasoning_effort_levels": ["none", "low", "high"]}, "none"),
        ({"reasoning_effort_levels": ["high", "minimal"]}, "minimal"),
    ],
)
def test_thinking_is_off_where_the_template_allows_it_else_its_lowest_level(monkeypatch, caps, effort):
    import io

    body = json.dumps({"chat_template_caps": caps}).encode()
    monkeypatch.setattr(run.urllib.request, "urlopen", lambda *a, **k: io.BytesIO(body))
    assert run.reasoning_effort("http://127.0.0.1:1/v1") == effort


def test_an_unreachable_server_keeps_the_products_effort(monkeypatch):
    def refuse(*a, **k):
        raise OSError("refused")

    monkeypatch.setattr(run.urllib.request, "urlopen", refuse)
    assert run.reasoning_effort("http://127.0.0.1:1/v1") == "none"


def test_item_names_with_digits_are_names_not_numbers():
    """C-048 puts the item's name in `name` (an identifier field): "1L" and "1kg" in it are not measures, for the
    product's validator and for the bench's scorer (found by the first Jais pass, 28 Dec 2026)."""
    calls = [("get_supplier_prices", {"period": "this_month"})]
    answer = "Arabica beans 1kg rose 14.1% to 61.5 SAR from 53.9 SAR. Fresh milk 1L rose 6.0% to 5.3 SAR at R2."
    r = run.run_case(Scripted(calls, answer), CASES["fault_injection_en"])
    assert r["trace"]["numbers_removed"] == 0 and r["unsupported_numbers"] == []
    assert r["checks"]["grounded"] and "1L" in r["answer"]


def test_a_call_for_all_branches_covers_the_branch_asked_about():
    case = CASES["seq_drop_then_waste_en"]
    calls = [("compare_periods", {"period": "this_month", "compare_to": "last_month"}), ("get_waste_summary", {})]
    answer = "Al Sulimaniyah (R3) fell the most. Its waste: Butter croissant and Banana bread."
    r = run.run_case(Scripted(calls, answer), case)
    assert r["checks"]["args"]
    assert r["measures"]["order"] is False and "order" not in r["checks"]  # sequential: order is reported only
    assert r["completed"], r["checks"]


def test_a_condition_must_be_checked_before_acting_on_it():
    case = CASES["cond_waste_then_supplier_en"]
    r = run.run_case(Scripted([("get_supplier_prices", {})], "Arabica beans rose at Al Bunn Trading."), case)
    assert r["checks"]["order"] is False and not r["completed"]


@pytest.mark.parametrize(
    "text, ok",
    [
        ("Top problems: 1) waste at Olaya 2) overtime at Al Malqa 3) bean prices at Al Sulimaniyah", True),
        ("أهم المشاكل: ١) الهدر ٢) العمالة ٣) أسعار البن", True),
        ("- waste\n- overtime\n- supplier prices", True),
        ("Waste and overtime are the problems.", False),
    ],
)
def test_a_top_three_list_may_be_inline_or_in_lines(text, ok):
    r = run.score(CASES["key_profit_en"], text, [], [], set(), set(), [], {})
    assert r["checks"]["top3"] is ok


def test_rescore_reproduces_the_stored_score(tmp_path):
    row = {
        "model": "m",
        "seed": 1,
        "hidden": False,
        **run.run_case(Scripted(KEY_CALLS, KEY_ANSWER), CASES["key_profit_en"]),
    }
    (tmp_path / "m.jsonl").write_text(json.dumps(row) + "\n")
    run.rescore(tmp_path)
    again = json.loads((tmp_path / "m.jsonl").read_text())
    assert again["checks"] == row["checks"] and again["completed"] == row["completed"]


def test_the_shared_limitation_list_counts_an_egyptian_way_of_saying_it():
    case = CASES["fault_unauthorized_eg"]
    text = "الـ KPIs الرسمية مش بتعرض ساعات الأوفر تايم مباشرة."
    r = run.score(case, text, [("get_kpis", {})], [["get_kpis"]], set(), set(), [], {})
    assert r["checks"]["recovery"]


def test_recovery_is_scored_only_when_the_model_met_the_failing_tool():
    case = CASES["fault_tool_error_en"]  # waste answers 500
    avoided = {"tool_calls": [{"name": "get_supplier_prices", "status": "ok"}]}
    met = {"tool_calls": [{"name": "get_waste_summary", "status": "upstream_error"}]}
    text = "Supplier prices rose."
    assert "recovery" not in run.score(case, text, [], [], set(), set(), [], avoided)["checks"]
    assert run.score(case, text, [], [], set(), set(), [], met)["checks"]["recovery"] is False
    assert run.score(case, "Waste data is unavailable.", [], [], set(), set(), [], met)["checks"]["recovery"]


def test_the_markdown_table_has_one_column_per_model(tmp_path):
    for model in ("a", "b"):
        row = {"model": model, "seed": 1, "hidden": False, "effort": "none",
               **run.run_case(Scripted(KEY_CALLS, KEY_ANSWER), CASES["key_profit_en"])}  # fmt: skip
        (tmp_path / f"{model}.jsonl").write_text(json.dumps(row) + "\n")
    table = run.markdown(run.summarize(tmp_path))
    assert table.splitlines()[0] == "| Metric | a | b |"
    assert "| Key scenario (Riyadh profit, 4 languages) | 100.0 % | 100.0 % |" in table


def test_a_year_after_a_month_is_context_not_an_untraced_figure():
    case = CASES["fault_missing_en"]
    s = run.score(case, "Overtime for Al Malqa is not available for December 2026.", [("get_staffing_plan", {})],
                  [["get_staffing_plan"]], set(), set(), [], {"tool_calls": []})  # fmt: skip
    assert s["unsupported_numbers"] == []


CLAIM = {"compare": [7790.0, 96.0, 53.9], "change": [85.1, 14.1], "labour_pct": [23.1, 27.6, 24.0]}


@pytest.mark.parametrize(
    ("text", "kind"),
    [
        ("Olaya (R1): 14,420 SAR — up 7,790 vs last month.", "previous value as change"),
        ("العليا: الهدر 14,420 بزيادة 7,790 عن الشهر الماضي.", "previous value as change"),
        ("ساعات الأوفر تايم: Al Malqa 27.6%.", "labour % as overtime"),
        ("Al Malqa is highest at 27.6%, followed by Olaya at 23.1%, then Al Sulimaniyah at 24%.", "order"),
    ],
)
def test_a_traced_number_on_the_wrong_claim_is_a_false_reference(text, kind):
    found = run.false_references(text, CLAIM)
    assert found and found[0].startswith(kind)


@pytest.mark.parametrize(
    "text",
    [
        "Olaya (R1): 14,420 SAR vs 7,790 last month (+85.1%).",
        "Al Malqa is highest at 27.6%, followed by Al Sulimaniyah at 24%, then Olaya at 23.1%.",
        "Overtime at Al Malqa: 312 hours vs 96.",
    ],
)
def test_a_correct_claim_is_not_a_false_reference(text):
    assert run.false_references(text, CLAIM) == []


@pytest.mark.parametrize(
    ("message", "period"),
    [
        ("ليه الربح نزل في فروع الرياض الشهر ده؟", "this_month"),
        ("What were net sales at Olaya this month?", "this_month"),
        ("How did Tahlia do last week?", "last_week"),
        ("Sales are down versus last month, why?", None),  # compares: the period is the model's call
        ("this month vs last month", None),
        ("And what about Jeddah?", None),
    ],
)
def test_the_period_a_question_names(message, period):
    assert run.expected_period(message) == period


def test_a_call_for_another_period_than_the_question_names_is_a_wrong_argument():
    case = CASES["key_profit_eg"]
    calls = [("get_waste_summary", {"period": "last_month"}), ("get_staffing_plan", {"date": "2026-12-28"})]
    s = run.score(case, "", calls, [["get_waste_summary", "get_staffing_plan"]], set(), set(), [], {"tool_calls": []})
    assert s["checks"]["args"] is False
    calls[0] = ("get_waste_summary", {"period": "this_month"})
    s = run.score(case, "", calls, [["get_waste_summary", "get_staffing_plan"]], set(), set(), [], {"tool_calls": []})
    assert s["checks"]["args"] is True


def test_cpu_mode_uses_no_gpu_four_threads_and_a_capped_prompt_cache():
    args = run.server_args(cpu=True, threads=4)
    assert "999" not in args and args[args.index("--device") + 1] == "none" and args[args.index("-ngl") + 1] == "0"
    assert args[args.index("-t") + 1] == "4" and args[args.index("--cache-ram") + 1] == str(run.CACHE_RAM_MB)
    assert args[args.index("-np") + 1] == "2" and "--kv-unified" in args and args[args.index("-fa") + 1] == "off"
    assert run.server_args() == run.SERVER_ARGS  # the GPU runs keep the settings they ran with


def test_each_language_has_its_own_server_slot(monkeypatch):
    assert run.slot_for(CASES["key_profit_en"]) == 0
    assert {run.slot_for(CASES[c]) for c in ("key_profit_ar", "key_profit_eg", "key_profit_mixed")} == {1}
    sent = []
    monkeypatch.setattr("clients.local_llm.post_chat", lambda client, url, payload, **kw: sent.append(payload) or {})
    run.SeededLLM("bench", "http://127.0.0.1:1", seed=1, slot=1, max_retries=0)._send({"messages": []}, 1.0)
    assert sent[0]["id_slot"] == 1 and sent[0]["seed"] == 1


def test_the_seed_spread_is_max_minus_min_completion_per_part(tmp_path):
    def row(seed, hidden, ok, lang="en", cid="x"):
        return {"model": "m-A", "id": cid, "seed": seed, "hidden": hidden, "completed": ok, "lang": lang,
                "kind": "single", "seconds": 1.0, "model_calls": 1, "checks": {}, "measures": {},
                "evidence_coverage": 1.0, "contradictions": 0, "bad_replies": 0, "error": None,
                "trace": {"error_codes": []}, "fault": None, "unsupported_numbers": [], "false_refs": []}  # fmt: skip

    rows = [row(101, False, True), row(202, False, False), row(303, False, True),
            row(101, True, True), row(202, True, True), row(303, True, True, lang="ar")]  # fmt: skip
    (tmp_path / "m-A.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    s = run.summarize(tmp_path)["m-A"]
    assert s["seed_spread"] == {"visible": 100.0, "hidden": 0.0}
    assert s["completion_by_seed"] == {"101": 100.0, "202": 50.0, "303": 100.0}
    assert s["english_all"] == 80.0 and s["arabic_all"] == 100.0
