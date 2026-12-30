"""What the Hybrid (eval/model_bench/hybrid.py) does when a value is missing, a condition is asked of several branches,
or a result covers another period. Unknown is never zero; no figure is shown under a period it does not cover."""

import re

import pytest

from eval.model_bench import fixtures
from tests.test_model_bench_reader import ask_with

RESPONSE = fixtures.response
KPIS, COMPARE, RANKING = "/ai/tools/kpis", "/ai/tools/kpis/compare", "/ai/tools/branches/ranking"
WASTE, LABOUR = "/ai/results/waste", "/ai/results/labour"


@pytest.fixture
def without(monkeypatch):
    """Takes values out of one endpoint's rows: without(endpoint, branch, *fields)."""

    def take(endpoint, branch, *fields):
        def response(asked, args, *rest):
            data = RESPONSE(asked, args, *rest)
            for row in [r for k in ("branches", "ranking", "items") for r in data.get(k) or []]:
                if asked == endpoint and row.get("branch_id") == branch:
                    row.update({f: None for f in fields})
            return data

        monkeypatch.setattr(fixtures, "response", response)

    return take


def when(metric="labour_pct", value=23.5, op=">", test="level", then="labour", other="waste"):
    condition = {"metric": metric, "test": test, "op": op, "value": value, "then": then, "else": other}
    return {"workflow": "conditional", "condition": condition}


# ---------------------------------------------------------------- a condition over several branches
def test_a_condition_is_checked_for_every_branch_asked_about():
    message = "If labour % is above 23.5% in my Riyadh branches show the overtime, otherwise show the waste"
    out = ask_with(message, {**when(), "city": "Riyadh"})
    holds, fails = out["answer"].split("does not hold")
    assert "Al Malqa" in holds and "Al Sulimaniyah" in holds and "Olaya" not in holds
    assert "Olaya" in fails and "Al Malqa" not in fails.split("Basis")[0]
    assert "312 hours" in holds and "14,420 SAR" in fails and "88 hours" not in out["answer"]
    assert "Tahlia" not in out["answer"]


@pytest.mark.parametrize(
    "message, lang",
    [
        ("If waste % at Olaya is above 10%, show me its supplier prices", "en"),
        ("إذا نسبة الهدر في العليا فوق ١٠٪ وريني أسعار الموردين", "ar"),
    ],
)
def test_without_an_otherwise_a_condition_that_fails_shows_nothing_else(message, lang):
    form = {**when("waste_pct", 10, then="supplier_prices", other="labour"), "branches": ["R1"]}
    out = ask_with(message, form, lang=lang)
    assert [n for n, _ in out["calls"]] == ["get_kpis"]
    assert "5.8%" in out["answer"] and ("does not hold" in out["answer"] or "غير متحقق" in out["answer"])


@pytest.mark.parametrize(
    "words, lang",
    [("otherwise its staffing", "en"), ("if not, show its staffing", "en"), ("else the staffing", "en"),
     ("وإلا وريني العمالة", "ar"), ("وإذا لا وريني العمالة", "ar"), ("غير كذا وريني العمالة", "ar"),
     ("وإن لم يكن فاعرض العمالة", "ar"), ("ولو لا، العمالة", "ar")],
)  # fmt: skip
def test_the_otherwise_of_a_question_is_followed(words, lang):
    start = "If waste % at Olaya is above 10%, show its supplier prices, " if lang == "en" else (
        "إذا نسبة الهدر في العليا فوق ١٠٪ وريني أسعار الموردين، ")  # fmt: skip
    form = {**when("waste_pct", 10, then="supplier_prices", other="labour"), "branches": ["R1"]}
    assert [n for n, _ in ask_with(start + words, form, lang=lang)["calls"]] == ["get_kpis", "get_staffing_plan"]


def test_a_condition_on_an_unknown_value_is_not_decided(without):
    without(KPIS, "R2", "labour_pct")
    message = "If labour % is above 23.5% in my Riyadh branches show the overtime, otherwise show the waste"
    answer = ask_with(message, {**when(), "city": "Riyadh"})["answer"]
    unknown = next(line for line in answer.split("\n") if "could not be checked" in line)
    assert "Al Malqa" in unknown and "Olaya" not in unknown
    assert "312" not in answer and "4,710" not in answer  # neither of the two is done for it


def test_what_a_condition_shows_is_the_measure_asked_for():
    out = ask_with("If labour % at Al Malqa is above 25% show its overtime", {**when(value=25), "branches": ["R2"]})
    assert out["answer"].split("\n")[1].startswith("Overtime rose at **Al Malqa (R2)**")
    assert [n for n, _ in out["calls"]] == ["get_kpis", "get_staffing_plan"]


# ---------------------------------------------------------------- a value that is missing
def test_a_branch_without_a_figure_is_not_the_lowest(without):
    without(RANKING, "R3", "net_sales")
    answer = ask_with("Which branch has the lowest sales?", {"workflow": "compare_branches", "metric": "net_sales"})
    first, rest = answer["answer"].split("\n", 1)
    assert first.startswith("Lowest net sales this month: **Al Malqa (R2)**") and "Al Sulimaniyah" not in first
    assert "No net sales figure for: **Al Sulimaniyah (R3)**" in rest


def test_a_branch_whose_change_is_unknown_is_not_said_to_have_held_up(without):
    without(COMPARE, "R3", "operating_profit_compare", "operating_profit_change_pct")
    answer = ask_with("Why did profit drop?", {"workflow": "profit_drivers"})["answer"]
    assert answer.startswith("Biggest fall in operating profit this month: **Olaya (R1)**")
    did_not = next(line for line in answer.split("\n") if line.startswith("Did not fall"))
    assert "Al Sulimaniyah" not in did_not
    assert "**Al Sulimaniyah (R3)**: operating profit 15,560 SAR (no earlier figure to compare)" in answer


def test_a_conflict_is_not_claimed_from_a_change_nobody_knows(without):
    without(WASTE, "R2", "waste_cost_change_pct", "waste_cost_compare")
    form = {"workflow": "profit_drivers", "branches": ["R2"]}
    assert "However" not in ask_with("Why did profit drop at Al Malqa?", form, {"conflict": True})["answer"]


FIELDS = [
    (KPIS, "net_sales"),
    (KPIS, "labour_pct"),
    (COMPARE, "operating_profit"),
    (COMPARE, "operating_profit_compare"),
    (COMPARE, "operating_profit_change_pct"),
    (COMPARE, "cost_of_sales_pct"),
    (COMPARE, "cost_of_sales_pct_change_pts"),
    (RANKING, "net_sales"),
    (WASTE, "waste_cost"),
    (WASTE, "waste_cost_compare"),
    (WASTE, "waste_cost_change_pct"),
    (WASTE, "top_items"),
    (LABOUR, "labour_cost"),
    (LABOUR, "overtime_hours"),
    (LABOUR, "overtime_hours_compare"),
    (LABOUR, "overstaffed_hours"),
    ("/ai/results/inventory", "days_of_cover"),
    ("/ai/results/inventory", "status"),
    ("/ai/results/root-causes", "main_driver"),
]
FLOWS = [
    {"workflow": "profit_drivers"},
    {"workflow": "kpi"},
    {"workflow": "kpi", "metric": "net_sales"},
    {"workflow": "compare_branches", "metric": "net_sales"},
    {"workflow": "compare_branches", "metric": "waste_cost"},
    {"workflow": "compare_branches", "metric": "overtime_hours"},
    {"workflow": "waste"},
    {"workflow": "labour"},
    {"workflow": "inventory"},
    {"workflow": "food_cost"},
    {"workflow": "biggest_change_detail", "metric": "operating_profit", "detail": "waste"},
    when("operating_profit", 10, test="fall", then="profit_drivers", other="kpi"),
]


@pytest.mark.parametrize("branches", [["R3"], []], ids=["one", "all"])
@pytest.mark.parametrize("form", FLOWS, ids=lambda f: "-".join(map(str, list(f.values())[:2]))[:40])
@pytest.mark.parametrize("endpoint, field", FIELDS, ids=lambda v: v.rsplit("/", 1)[-1])
def test_a_missing_value_is_never_shown_as_none_or_zero(endpoint, field, form, branches, without):
    without(endpoint, "R3", field)
    out = ask_with("If so, what about it, otherwise?", {**form, "branches": branches})
    answer = out["answer"]
    assert "None" not in answer and "couldn't be traced" not in answer, answer
    assert not re.search(r"(?<![\d.,])0(?:%| SAR| hours| pts)", answer), answer


# ---------------------------------------------------------------- the period a staffing result covers
def test_staffing_of_last_month_is_asked_for_last_month(monkeypatch):
    def response(asked, args, *rest):
        data = RESPONSE(asked, args, *rest)
        return {**data, "period": "last_month"} if str(args.get("date", "")).startswith("2026-11") else data

    monkeypatch.setattr(fixtures, "response", response)
    out = ask_with("Overtime at Al Malqa last month?", {"workflow": "labour", "branches": ["R2"]})
    assert [a["date"] for n, a in out["calls"] if n == "get_staffing_plan"] == ["2026-11-30"]
    assert "last month" in out["answer"].split("\n")[0] and "not last month" not in out["answer"]


def test_a_result_for_another_period_is_shown_under_its_own(monkeypatch):
    out = ask_with("Overtime at Al Malqa last month?", {"workflow": "labour", "branches": ["R2"]})
    first = out["answer"].split("\n")[0]
    assert "this month" in first and "312 hours" in first  # the bench's staffing always answers for this month
    assert "Note: staffing came back for this month, not for last month." in out["answer"]


# ---------------------------------------------------------------- the parts of a condition the words place
SWAPPED = [
    ("If labour % at Al Malqa is above 25% show its overtime, otherwise its waste", "en"),
    ("Show me Al Malqa's overtime if its labour % is above 25%, otherwise its waste", "en"),
    ("إذا نسبة العمالة في الملقا فوق ٢٥٪ وريني الأوفر تايم، وإلا الهدر", "ar"),
]


@pytest.mark.parametrize("message, lang", SWAPPED)
@pytest.mark.parametrize("metric", ["labour_pct", "waste_pct", "overtime_hours"])
def test_the_words_place_what_is_tested_and_what_follows(message, lang, metric):
    """The model swapped the two follow-ups, or tested the measure it should show."""
    form = {**when(metric, 25, then="waste", other="labour"), "branches": ["R2"]}
    out = ask_with(message, form, lang=lang)
    assert [n for n, _ in out["calls"]] == ["get_kpis", "get_staffing_plan"] and "27.6%" in out["answer"]


@pytest.mark.parametrize(
    "message, lang",
    [
        ("Look at food cost at Al Sulimaniyah. If it is over 30% show the supplier prices, otherwise the waste", "en"),
        ("شوف تكلفة الأكل في السليمانية، وإذا كانت فوق ٣٠٪ وريني أسعار الموردين وإلا الهدر", "ar"),
    ],
)
def test_the_tested_measure_can_be_named_before_the_if(message, lang):
    form = {**when("cost_of_sales_pct", 30, then="supplier_prices", other="waste"), "branches": ["R3"]}
    out = ask_with(message, form, lang=lang)
    assert [n for n, _ in out["calls"]] == ["get_kpis", "get_supplier_prices"] and "36.2%" in out["answer"]


def test_an_amount_the_model_read_stays_when_the_word_is_bare():
    form = {**when("waste_cost", 10000, then="supplier_prices", other="labour"), "branches": ["R1"]}
    out = ask_with("If waste at Olaya is above 10,000 SAR show the supplier prices", form)
    assert [n for n, _ in out["calls"]] == ["get_waste_summary", "get_supplier_prices"]


def test_a_follow_up_that_already_shows_the_topic_stays():
    form = {**when("operating_profit", 10, test="fall", then="profit_drivers", other="kpi"), "branches": ["R1"]}
    out = ask_with("If profit at Olaya fell more than 10% tell me why, start with the waste", form)
    assert "get_root_causes" in [n for n, _ in out["calls"]]


def test_a_tested_amount_is_the_one_shown():
    form = {**when("overtime_hours", 50, test="rise", then="labour"), "branches": ["R2"]}
    out = ask_with("If overtime rose more than 50% at Al Malqa show it", form)
    assert out["answer"].split("\n")[1].startswith("Overtime rose at **Al Malqa (R2)**")


def test_sales_that_fell_without_a_named_cause_are_not_listed_as_problems():
    answer = ask_with("Why did sales fall?", {"workflow": "profit_drivers", "metric": "net_sales"})["answer"]
    assert "names no main driver" in answer and "Top problems" not in answer and "no single driver" not in answer


# ---------------------------------------------------------------- one row back of several asked
@pytest.mark.parametrize(
    "message, form",
    [
        ("Rank Olaya and Al Malqa by sales",
         {"workflow": "compare_branches", "metric": "net_sales", "branches": ["R1", "R2"]}),
        ("Rank Olaya and Al Malqa by waste cost",
         {"workflow": "compare_branches", "metric": "waste_cost", "branches": ["R1", "R2"]}),
    ],
)  # fmt: skip
def test_a_branch_whose_row_is_missing_from_a_ranking_is_named(monkeypatch, message, form):
    """Two branches asked, one row back: the answer names the other as without a figure, never drops it."""

    def response(asked, args, *rest):
        data = RESPONSE(asked, args, *rest)
        for key in ("branches", "ranking"):
            if isinstance(data.get(key), list):
                data[key] = [r for r in data[key] if r.get("branch_id") != "R2"]
        return data

    monkeypatch.setattr(fixtures, "response", response)
    answer = ask_with(message, form)["answer"]
    assert "Olaya" in answer and "Al Malqa" in answer, answer
