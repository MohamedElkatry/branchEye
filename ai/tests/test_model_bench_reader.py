"""Fields that the words of a question state plainly are read by code (eval/model_bench/reader.py). The model's form is
used for the rest. Each form below is a mistake a model made on the bench, or the same mistake in other words."""

import itertools
import json

import pytest

from contracts.tools import ChatRequest
from eval.model_bench import fixtures, hybrid
from eval.model_bench.reader import earlier, read

CITIES = ["Jeddah", "Riyadh"]
RIYADH, ALL = fixtures.RIYADH, fixtures.ALL


class Form:
    """A model that fills the form as given and explains nothing."""

    model, temperature = "form", 0.0

    def __init__(self, form):
        self.form = form

    def _send(self, payload, time_limit):
        asked = payload["response_format"]["json_schema"]["schema"]["properties"]
        content = json.dumps(self.form) if "workflow" in asked else "not json"
        return {"choices": [{"message": {"content": content}, "finish_reason": "stop"}], "usage": {}}


def ask(message, form, history=(), lang="en"):
    user = fixtures.user(lang)
    req = ChatRequest(conversation_id="t", message=message, user=user, history=list(history))
    return hybrid.chat(Form({"period": "this_month", **form}), req, fixtures.BenchDotNet(user))


def calls(out, tool):
    return [a for n, a in out["calls"] if n == tool]


@pytest.mark.parametrize(
    "message, measures",
    [
        ("How are sales at Olaya?", ["net_sales"]),
        ("كم مبيعات العليا؟", ["net_sales"]),
        ("كم إيرادات الفروع هالشهر؟", ["net_sales"]),
        ("ليش نزلت أرباح فرع الملقا؟", ["operating_profit"]),
        ("What is our profit margin?", ["operating_margin_pct"]),
        ("كم هامش الربح في جدة؟", ["operating_margin_pct"]),
        ("Why is food cost up?", ["cost_of_sales_pct"]),
        ("كم تكلفة المبيعات في العليا؟", ["cost_of_sales_pct"]),
        ("ليش تكلفة الأكل زادت؟", ["cost_of_sales_pct"]),
        ("Rank branches by labour %", ["labour_pct"]),
        ("Compare sales and waste", ["net_sales", "waste_pct"]),
        ("Which suppliers raised prices?", []),
    ],
)
def test_the_measures_a_question_names(message, measures):
    assert read(message, CITIES).measures == measures


NAMED = ["الرياض", "بالرياض", "في الرياض", "للرياض", "لفروع الرياض", "Riyadh", "in Riyadh", "my Riyadh branches"]


@pytest.mark.parametrize("where", NAMED)
def test_a_city_is_read_in_every_form(where):
    said = read(f"كم المبيعات {where} هالشهر؟", CITIES)
    assert said.cities == ["Riyadh"] and not said.left_out


def test_two_cities_joined_by_and_are_both_read():
    assert read("قارن الرياض وجدة", CITIES).cities == ["Jeddah", "Riyadh"]


EXCEPT = [
    "كل الفروع ما عدا {}",
    "كل الفروع عدا {}",
    "كل الفروع غير {}",
    "كل الفروع باستثناء فروع {}",
    "كل الفروع إلا {}",
    "all branches except {}",
    "all branches except for the {} branches",
    "every branch other than {}",
    "all my branches, not counting {}",
]


@pytest.mark.parametrize("phrase, city", list(itertools.product(EXCEPT, [("Jeddah", "جدة"), ("Riyadh", "الرياض")])))
def test_an_excluded_city_is_left_out_and_never_asked_about(phrase, city):
    english, arabic = city
    said = read("Sales in " + phrase.format(english if phrase.isascii() else arabic), CITIES)
    assert said.left_out == [english] and said.cities == []


@pytest.mark.parametrize(
    "message, period",
    [
        ("مبيعات هالشهر", "this_month"),
        ("مبيعات هالأسبوع", "this_week"),
        ("مبيعات الشهر اللي راح", "last_month"),
        ("مبيعات الشهر السابق", "last_month"),
        ("sales last week", "last_week"),
        ("compare this month with last month", None),  # two periods: the model's reading stands
        ("sales", None),
    ],
)
def test_the_period_a_question_names(message, period):
    assert read(message, CITIES).period == period


def test_the_measure_named_wins_over_the_models():
    out = ask(
        "رتب فروعي حسب المبيعات هالشهر", {"workflow": "compare_branches", "metric": "operating_profit"}, lang="ar"
    )
    assert calls(out, "get_branch_ranking") == [{"metric": "net_sales", "period": "this_month"}]
    assert out["trace"]["words_over_model"] == {"metric": ["operating_profit", "net_sales"]}


@pytest.mark.parametrize(
    "message, lang", [("Why did sales fall at Olaya?", "en"), ("ليش نزلت مبيعات العليا هالشهر؟", "ar")]
)
def test_a_why_question_is_answered_about_the_measure_it_names(message, lang):
    out = ask(message, {"workflow": "profit_drivers", "branches": ["R1"], "metric": "operating_profit"}, lang=lang)
    assert calls(out, "get_root_causes")[0]["metric"] == "net_sales"
    assert "248,600" in out["answer"] and "31,080" not in out["answer"]
    # the test data only names a cause for profit, so none is given for sales
    assert "14,420" not in out["answer"]


def test_with_two_measures_named_the_models_choice_stands():
    form = {"workflow": "compare_branches", "metric": "operating_profit"}
    out = ask("Rank the branches by profit, not by sales", form)
    assert calls(out, "get_branch_ranking")[0]["metric"] == "operating_profit"


def test_a_city_the_model_left_out_limits_the_answer():
    out = ask("Which supplier prices went up in Riyadh?", {"workflow": "waste"})
    assert "Olaya" in out["answer"] and "Tahlia" not in out["answer"]


def test_one_branch_inside_the_named_city_stays_one_branch():
    out = ask("How is waste at Olaya in Riyadh?", {"workflow": "waste", "branches": ["R1"]})
    assert calls(out, "get_waste_summary")[0]["branch_id"] == "R1"


def test_a_branch_of_another_city_beside_the_city_is_kept():
    out = ask("Compare Tahlia with the Riyadh branches", {"workflow": "waste", "branches": ALL})
    assert "Tahlia" in out["answer"] and "Olaya" in out["answer"]


@pytest.mark.parametrize("form", [{}, {"city": "Jeddah"}, {"branches": ["J1"]}, {"branches": ALL}])
def test_all_branches_except_a_city(form):
    out = ask("كم هدر كل الفروع ما عدا جدة؟", {"workflow": "waste", **form}, lang="ar")
    assert "Olaya" in out["answer"] and "Tahlia" not in out["answer"]


def test_a_condition_nobody_set_is_dropped():
    condition = {"metric": "labour_pct", "test": "level", "op": ">", "value": 33, "then": "waste", "else": "labour"}
    out = ask("Show me the waste at Olaya", {"workflow": "conditional", "branches": ["R1"], "condition": condition})
    assert [n for n, _ in out["calls"]] == ["get_waste_summary"] and "condition" not in out["answer"].lower()


def test_the_measure_of_a_condition_is_the_one_named():
    condition = {
        "metric": "labour_pct",
        "test": "level",
        "op": ">",
        "value": 4,
        "then": "supplier_prices",
        "else": "labour",
    }
    out = ask("If waste at Olaya is above 4%, show supplier prices", {"workflow": "conditional", "branches": ["R1"],
                                                                     "condition": condition})  # fmt: skip
    assert "5.8%" in out["answer"] and "get_supplier_prices" in [n for n, _ in out["calls"]]


HISTORY = [{"role": "user", "content": "What were sales at Olaya last month?"}, {"role": "assistant", "content": "..."}]


def test_a_follow_up_keeps_the_period_and_the_measure_of_the_question_before():
    form = {"workflow": "kpi", "branches": ["J1"], "metric": "operating_profit"}
    out = ask("And Tahlia?", form, HISTORY)
    assert calls(out, "get_kpis") == [{"period": "last_month", "branch_id": "J1"}]
    assert "205,100" in out["answer"]


def test_a_follow_up_of_a_follow_up_still_knows_them():
    history = [*HISTORY, {"role": "user", "content": "And Tahlia?"}, {"role": "assistant", "content": "..."}]
    before = earlier(history, CITIES)
    assert (before.measures, before.period) == (["net_sales"], "last_month")


def test_a_new_question_does_not_take_the_period_of_the_old_one():
    out = ask("How much waste did my Riyadh branches have so far?", {"workflow": "waste"}, HISTORY)
    assert calls(out, "get_waste_summary")[0]["period"] == "this_month"


@pytest.mark.parametrize("message", ["وش أسعار الموردين اللي تغيرت؟", "وين أكثر هدر عندنا في الفروع؟"])
def test_a_saudi_question_word_is_not_a_connective(message):
    assert not read(message, CITIES).leans


# ---------------------------------------------------------------- ranking by a figure that is not a KPI
@pytest.mark.parametrize(
    "message, measure",
    [
        ("Compare the waste cost of my branches", "waste_cost"),
        ("How much does the cost of waste differ between branches?", "waste_cost"),
        ("رتب الفروع حسب تكلفة الهدر", "waste_cost"),
        ("Rank branches by waste %", "waste_pct"),
        ("نسبة الهدر في كل فرع", "waste_pct"),
        ("Which branch has the highest labour cost?", "labour_cost"),
        ("مين أعلى فرع في تكلفة العمالة؟", "labour_cost"),
        ("Rank by labour cost %", "labour_pct"),
        ("Rank my branches by overtime", "overtime_hours"),
        ("وش أكثر فرع عنده ساعات أوفر تايم؟", "overtime_hours"),
        ("أي فرع فيه أكثر عمل إضافي؟", "overtime_hours"),
    ],
)
def test_an_amount_and_a_share_are_different_measures(message, measure):
    assert read(message, CITIES).measures == [measure]


@pytest.mark.parametrize(
    "message, tool, order",
    [
        ("Rank my branches by waste cost", "get_waste_summary", ["14,420", "8,470", "4,710", "4,630"]),
        ("رتب فروعي حسب تكلفة الهدر", "get_waste_summary", ["14,420", "8,470", "4,710", "4,630"]),
        ("Rank my branches by labour cost", "get_staffing_plan", ["57,430", "54,210", "47,320", "41,500"]),
        ("Rank my branches by overtime hours", "get_staffing_plan", ["312", "88", "80", "70"]),
    ],
)
def test_branches_rank_by_a_figure_of_another_result(message, tool, order):
    form = {"workflow": "compare_branches", "metric": "waste_pct"}
    out = ask(message, form, lang="en" if message.isascii() else "ar")
    assert [n for n, _ in out["calls"]] == [tool]
    places = [out["answer"].index(value) for value in order]
    assert places == sorted(places)


def test_a_figure_outside_the_kpis_is_not_asked_of_the_kpi_tool():
    out = ask("What is the waste cost at Olaya?", {"workflow": "kpi", "branches": ["R1"], "metric": "waste_pct"})
    assert [n for n, _ in out["calls"]] == ["get_waste_summary"] and "14,420 SAR" in out["answer"]


def test_a_condition_can_be_on_a_waste_amount():
    condition = {
        "metric": "waste_pct",
        "test": "level",
        "op": ">",
        "value": 10000,
        "then": "supplier_prices",
        "else": "labour",
    }
    form = {"workflow": "conditional", "branches": ["R1"], "condition": condition}
    out = ask("If waste cost at Olaya is above 10,000 SAR show supplier prices, otherwise staffing", form)
    assert [n for n, _ in out["calls"]] == ["get_waste_summary", "get_supplier_prices"] and "14,420 SAR" in out[
        "answer"
    ]


def test_the_biggest_rise_in_waste_cost_is_found_in_the_waste_result():
    form = {"workflow": "biggest_change_detail", "metric": "waste_pct", "detail": "supplier_prices"}
    out = ask("Which branch's waste cost rose most? Show its supplier prices", form)
    assert [n for n, _ in out["calls"]] == ["get_waste_summary", "get_supplier_prices"]
    assert out["calls"][1][1]["branch_id"] == "R1" and "+85.1%" in out["answer"]
