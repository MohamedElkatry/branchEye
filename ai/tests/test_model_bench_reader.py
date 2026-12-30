"""Fields that the words of a question state plainly are read by code (eval/model_bench/reader.py). The model's form is
used for the rest. Each form below is a mistake a model made on the bench, or the same mistake in other words."""

import itertools
import json
import re

import pytest

from contracts.tools import ChatRequest
from eval.model_bench import fixtures, hybrid
from eval.model_bench.dates import UNKNOWN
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
        ("compare this month with last month", "this_month"),  # the other one is what it is compared with
        ("sales this month and last month", None),  # two periods: the model's reading stands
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


@pytest.mark.parametrize(
    "message, lang", [("Sales for all branches except Jeddah", "en"), ("مبيعات كل الفروع ما عدا جدة", "ar")]
)
def test_when_except_leaves_no_branch_the_excluded_one_is_not_shown(message, lang):
    user = fixtures.user(lang).model_copy(update={"branch_ids": ["J1"]})
    req = ChatRequest(conversation_id="t", message=message, user=user, history=[])
    form = Form({"workflow": "kpi", "period": "this_month", "metric": "net_sales"})
    out = hybrid.chat(form, req, fixtures.BenchDotNet(user))
    assert out["calls"] == [] and hybrid.T[lang]["none_left"] in out["answer"]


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
    ranked = out["answer"].split("\n", 1)[1]  # the first line names the two ends
    places = [ranked.index(value) for value in order]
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


# ---------------------------------------------------------------- more than one topic in a question
def ask_with(message, form, faults=None, lang="en", **over):
    user = fixtures.user(lang)
    req = ChatRequest(conversation_id="t", message=message, user=user, history=[])
    return hybrid.chat(Form({"period": "this_month", **form}), req, fixtures.BenchDotNet(user, faults))


TWO = [
    ("Show me overtime at Al Malqa and also the supplier prices", {"workflow": "labour", "branches": ["R2"]}, "en"),
    (
        "Show me overtime at Al Malqa and also the supplier prices",
        {"workflow": "supplier_prices", "branches": ["R2"]},
        "en",
    ),
    ("عطني الأوفر تايم في الملقا وأسعار الموردين", {"workflow": "labour", "branches": ["R2"]}, "ar"),
    (
        "عطني الأوفر تايم في الملقا وأسعار الموردين",
        {"workflow": "labour", "branches": ["R2"], "also": ["supplier_prices"]},
        "ar",
    ),
]


@pytest.mark.parametrize("message, form, lang", TWO)
def test_both_topics_of_a_question_are_answered(message, form, lang):
    out = ask_with(message, form, lang=lang)
    assert sorted(n for n, _ in out["calls"]) == ["get_staffing_plan", "get_supplier_prices"]
    assert "312" in out["answer"] and "5.3" in out["answer"]
    titles = hybrid.T[lang]["titles"]
    assert f"**{titles['labour']}**" in out["answer"] and f"**{titles['supplier_prices']}**" in out["answer"]


def test_a_topic_only_the_model_saw_is_answered_too():
    form = {"workflow": "inventory", "branches": ["R1"], "also": ["supplier_prices"]}
    out = ask_with("Is Olaya at risk of anything, and who charges us more now?", form)
    assert sorted(n for n, _ in out["calls"]) == ["get_inventory_status", "get_supplier_prices"]


def test_two_measures_give_two_rankings():
    out = ask_with("Rank my branches by sales and by labour %", {"workflow": "compare_branches", "metric": "net_sales"})
    assert [a["metric"] for a in calls(out, "get_branch_ranking")] == ["net_sales", "labour_pct"]


def test_when_one_topic_fails_the_other_is_still_answered():
    faults = {"error": {"/ai/results/waste": 500}}
    out = ask_with(
        "Show me the waste at Olaya and its supplier prices", {"workflow": "waste", "branches": ["R1"]}, faults
    )
    assert "61.5" in out["answer"] and "waste" in out["answer"].lower() and "14,420" not in out["answer"]


def test_a_fourth_topic_is_named_as_left_out():
    out = ask_with(
        "Show me waste, overtime, supplier prices and stock at Olaya", {"workflow": "waste", "branches": ["R1"]}
    )
    assert len(out["calls"]) == 3
    assert "Left out: Stock." in out["answer"] and "couldn't be traced" not in out["answer"]


def test_a_topic_that_does_not_fit_in_the_call_limit_is_named_as_left_out(monkeypatch):
    monkeypatch.setattr(hybrid, "MAX_CALLS", 1)
    out = ask_with("Show me the waste at Olaya and its supplier prices", {"workflow": "waste", "branches": ["R1"]})
    assert [n for n, _ in out["calls"]] == ["get_waste_summary"]
    assert hybrid.T["en"]["titles"]["supplier_prices"] in out["answer"].split("Left out")[1]


@pytest.mark.parametrize(
    "message, form, tools",
    [
        # one topic, said with words of another inside its own workflow
        ("Why did profit drop? Check suppliers, waste and labour", {"workflow": "profit_drivers"}, 5),
        ("Why is food cost up, is it the suppliers?", {"workflow": "food_cost"}, 3),
        ("How is waste at Olaya?", {"workflow": "kpi", "metric": "waste_pct", "branches": ["R1"]}, 1),
        ("How much did we waste?", {"workflow": "waste", "also": ["waste"]}, 1),
        # nothing is added to a question the model could not place
        ("What will sales be in two weeks?", {"workflow": "unsupported"}, 0),
    ],
)
def test_no_topic_is_added_to_a_question_with_one(message, form, tools):
    out = ask_with(message, form)
    assert len(out["calls"]) == tools and "Left out" not in out["answer"]


def test_a_topic_the_words_name_is_answered_even_when_the_model_read_another():
    form = {"workflow": "profit_drivers", "branches": ["R3"], "metric": "waste_pct"}
    out = ask_with("Which supplier prices changed at Al Sulimaniyah?", form)
    assert "61.5" in out["answer"]


def test_the_topics_of_a_condition_stay_inside_it():
    condition = {
        "metric": "waste_pct",
        "test": "level",
        "op": ">",
        "value": 4,
        "then": "supplier_prices",
        "else": "labour",
    }
    out = ask_with("If waste at Olaya is above 4% show supplier prices, otherwise staffing",
                   {"workflow": "conditional", "branches": ["R1"], "condition": condition})  # fmt: skip
    assert [n for n, _ in out["calls"]] == ["get_kpis", "get_supplier_prices"]


@pytest.mark.parametrize(
    "message, tools",
    [
        ("How is waste at Olaya?", ["get_waste_summary"]),  # the cost, its change and the items: more than a share
        ("What is the waste % at Olaya?", ["get_kpis"]),
        ("كم نسبة الهدر في العليا؟", ["get_kpis"]),
        ("وش وضع الهدر والعمالة في العليا؟", ["get_waste_summary", "get_staffing_plan"]),
        ("What were sales and waste % at Olaya?", ["get_kpis"]),
        ("What were sales and waste at Olaya?", ["get_kpis", "get_waste_summary"]),
    ],
)
def test_waste_as_a_topic_and_waste_as_a_share(message, tools):
    metric = "net_sales" if "sales" in message else "waste_pct"
    form = {"workflow": "kpi", "metric": metric, "branches": ["R1"]}
    out = ask(message, form, lang="en" if message.isascii() else "ar")
    assert [n for n, _ in out["calls"]] == tools
    assert ("5.8%" in out["answer"]) == ("%" in message or "نسبة" in message)


# ---------------------------------------------------------------- a change, not a level
@pytest.mark.parametrize(
    "message, test, op",
    [
        ("If sales at Olaya fell by more than 10%, show waste, otherwise labour", "fall", ">"),
        ("If waste % at Olaya rose this month by more than 1.5 points, show supplier prices", "rise", ">"),
        ("If profit dropped less than 5 percent show labour", "fall", "<"),
        ("If labour % increased 2 points show overtime", "rise", ">"),
        ("إذا انخفضت المبيعات في الملقا بأكثر من ١٠٪ اعرض الهدر وإلا اعرض العمالة", "fall", ">"),
        ("لو هامش الربح نزل هالشهر أكثر من ٣ نقاط وريني العمالة", "fall", ">"),
        ("إذا ارتفعت نسبة الهدر نقطتين اعرض أسعار الموردين", "rise", ">"),
        # a level, or not said plainly: the model's reading stands
        ("If labour % at Olaya is higher than 25%, show overtime", None, None),
        ("If sales fell below 200,000 SAR, show waste", None, None),
        ("If sales fell to less than 90% show waste", None, None),
        ("If sales dropped by more than 10,000 SAR, show waste", None, None),
        ("If waste is above 5%, show why sales fell by more than 10%", None, None),
        ("If sales fell by no more than 5%, show waste", None, None),
        ("If sales fell at most 5%, show waste", None, None),
        ("If sales fell by 5% or less, show waste", None, None),
        ("If profit did not fall by more than 10%, show waste", None, None),
        ("إذا نسبة العمالة أعلى من ٢٥٪ وريني الأوفر تايم", None, None),
        ("إذا زادت نسبة العمالة عن ٢٥٪ وريني الأوفر تايم", None, None),
        ("إذا ما زادت المبيعات أكثر من ١٠٪ وريني الهدر", None, None),
        ("Why did sales fall by more than 10%?", None, None),
    ],
)
def test_whether_a_condition_is_about_a_change(message, test, op):
    said = read(message, CITIES)
    assert (said.test, said.op) == (test, op)


def test_a_condition_on_a_change_is_tested_on_the_change():
    condition = {"metric": "net_sales", "test": "level", "op": "<", "value": 10, "then": "supplier_prices",
                 "else": "waste"}  # fmt: skip
    out = ask("If sales at Olaya fell by more than 10%, show supplier prices, otherwise waste",
              {"workflow": "conditional", "branches": ["R1"], "condition": condition})  # fmt: skip
    assert [n for n, _ in out["calls"]] == ["compare_periods", "get_waste_summary"]  # sales fell 1.1%
    assert "does not hold" in out["answer"]


@pytest.mark.parametrize(
    "message, moved",
    [
        ("Which branch's sales fell the most?", True),
        ("Where was the biggest profit drop this month?", True),
        ("Which branch had the largest increase in waste cost?", True),
        ("أي فرع ارتفع هدره أكثر شي؟", True),
        ("وين أكبر انخفاض في الأرباح؟", True),
        ("أي فرع كان ارتفاع تكلفة العمالة فيه الأكبر؟", True),
        ("Which branch has the highest sales?", False),
        ("Which branch has the lowest waste?", False),
        ("Which branch has the most waste, and did its sales fall?", False),
        ("Which branches fell more than 10%?", False),
        ("أي فرع أعلى مبيعات؟", False),
        ("أي فرع نزلت مبيعاته وعنده أكثر هدر؟", False),
        ("أي فروع نزلت أكثر من ١٠٪؟", False),
    ],
)
def test_whether_a_ranking_is_by_the_change(message, moved):
    assert read(message, CITIES).most_moved is moved


@pytest.mark.parametrize("detail", [{"detail": "waste"}, {}])
def test_the_branch_that_moved_most_is_not_the_one_with_the_lowest_figure(detail):
    out = ask("Which branch's profit fell the most in percent? Then show its waste",
              {"workflow": "compare_branches", "metric": "operating_profit", **detail})  # fmt: skip
    assert [n for n, _ in out["calls"]] == ["compare_periods", "get_waste_summary"]
    assert out["calls"][1][1]["branch_id"] == "R3"


def test_a_ranking_by_the_figure_stays_one():
    out = ask("Which branch has the highest sales?", {"workflow": "compare_branches", "metric": "net_sales"})
    assert [n for n, _ in out["calls"]] == ["get_branch_ranking"]


# ---------------------------------------------------------------- found by the code review of 29 Dec 2026
KPI = {"workflow": "kpi", "metric": "net_sales"}


@pytest.mark.parametrize(
    "message",
    ["Sales for all branches except Riyadh and Jeddah", "Sales everywhere but not Riyadh, Jeddah",
     "مبيعات كل الفروع ما عدا الرياض وجدة", "مبيعات كل الفروع ما عدا الرياض و جدة"],
)  # fmt: skip
def test_except_covers_every_city_in_its_list(message):
    said = read(message, CITIES)
    assert (sorted(said.left_out), said.cities) == (CITIES, [])


def test_a_city_after_the_list_is_not_excluded():
    said = read("All branches except Riyadh. And how is Jeddah?", CITIES)
    assert (said.left_out, said.cities) == (["Riyadh"], ["Jeddah"])


@pytest.mark.parametrize("message", ["Sales for my Riyadh branches except Olaya", "مبيعات فروع الرياض ما عدا العليا"])
def test_a_branch_left_out_by_name_is_not_put_back(message):
    out = ask(message, {**KPI, "branches": ["R2", "R3"]})
    assert "Olaya" not in out["answer"] and "Al Malqa" in out["answer"]


@pytest.mark.parametrize(
    "message, form, value",
    [
        ("Is labour over 25% at Al Malqa?", {"metric": "labour_pct", "branches": ["R2"]}, "27.6%"),
        ("What is waste as a % of sales at Olaya?", {"metric": "waste_pct", "branches": ["R1"]}, "5.8%"),
        ("العمالة في الملقا فوق ٢٥ بالمئة؟", {"metric": "labour_pct", "branches": ["R2"]}, "27.6%"),
    ],
)
def test_a_share_asked_with_its_percent_apart_is_a_share(message, form, value):
    assert value in ask(message, {"workflow": "kpi", **form})["answer"]


@pytest.mark.parametrize(
    "period, before",
    [
        ("2026-11-01..2026-11-30", "2026-10-01..2026-10-31"),
        ("2026-02-01..2026-02-28", "2026-01-01..2026-01-31"),
        ("2026-03-01..2026-03-31", "2026-02-01..2026-02-28"),
        ("2026-12-08..2026-12-14", "2026-12-01..2026-12-07"),
        ("last_month", "2026-10-01..2026-10-31"),
    ],
)
def test_a_whole_month_is_compared_with_the_whole_month_before(period, before):
    assert hybrid.previous_period(period, "2026-12-28") == before


def test_labour_in_the_current_month_by_name_keeps_its_cost():
    out = ask("Labour cost at Olaya in December 2026", {"workflow": "labour", "branches": ["R1"]})
    assert calls(out, "get_staffing_plan")[0]["date"] == fixtures.NOW.date().isoformat()
    assert "57,430 SAR" in out["answer"] and out["trace"]["segments_removed"] == 0


@pytest.mark.parametrize(
    "message, form",
    [
        ("Which branch's profit fell the most this month? Then show its supplier prices",
         {"workflow": "biggest_change_detail", "metric": "operating_profit", "detail": "supplier_prices"}),
        ("Sales fell at Al Sulimaniyah. Show supplier prices", {"workflow": "supplier_prices", "branches": ["R3"]}),
    ],
)  # fmt: skip
def test_a_fall_in_something_else_says_nothing_about_prices(message, form):
    assert "Biggest price rise" in ask(message, form)["answer"]


def test_a_fall_in_prices_is_still_a_fall():
    assert "Biggest price rise" not in ask("Which supplier prices fell?", {"workflow": "supplier_prices"})["answer"]


@pytest.mark.parametrize(
    "message, period",
    [
        ("sales yesterday?", "2026-12-27..2026-12-27"),
        ("وأمس؟", "2026-12-27..2026-12-27"),
        ("and in November?", "last_month"),
        ("and last weekend?", UNKNOWN),
    ],
)
def test_a_follow_up_with_its_own_time_does_not_take_the_old_one(message, period):
    before = [{"role": "user", "content": "What were sales at Olaya last week?"}]
    history = [*before, {"role": "user", "content": message}]
    assert earlier(history, CITIES, today=fixtures.NOW.date()).period == period


@pytest.mark.parametrize("message", ["وتكلفة الطعام؟", "and this branch?", "وجدة؟"])
def test_a_follow_up_without_a_time_keeps_the_old_one(message):
    before = [{"role": "user", "content": "What were sales at Olaya last week?"}]
    assert earlier([*before, {"role": "user", "content": message}], CITIES).period == "last_week"


# ---------------------------------------------------------------- found by reading the 195 answers
@pytest.mark.parametrize(
    "message, period",
    [
        ("Margins are down versus last month", "this_month"),
        ("Compare sales this month with last month", "this_month"),
        ("Why is waste up compared to last week?", "this_week"),
        ("المبيعات نزلت مقارنة بالشهر الماضي", "this_month"),
        ("قارن مبيعات هالأسبوع بالأسبوع اللي راح", "this_week"),
        ("How were sales last month?", "last_month"),
        ("كم مبيعات الشهر الماضي؟", "last_month"),
    ],
)
def test_the_period_compared_with_is_not_the_one_asked_about(message, period):
    assert read(message, CITIES).period == period


def test_a_question_without_a_time_is_about_this_month():
    form = {"workflow": "inventory", "also": ["supplier_prices"], "period": "today", "branches": ["R2"]}
    out = ask("Show me stock risks and supplier prices at Al Malqa", form)
    assert calls(out, "get_supplier_prices")[0]["period"] == "this_month" and " today" not in out["answer"]


def test_a_time_the_reader_cannot_express_leaves_the_models_period():
    out = ask("Sales at Olaya in November", {**KPI, "period": "last_month", "branches": ["R1"]})
    assert calls(out, "get_kpis")[0]["period"] == "last_month"


def test_the_branches_named_are_the_ones_compared():
    form = {"workflow": "compare_branches", "metric": "waste_cost"}
    out = ask("Compare waste cost at Olaya, Al Malqa and Al Sulimaniyah", form)
    assert "Tahlia" not in out["answer"] and "Al Malqa" in out["answer"]
    assert "Tahlia" in ask("Compare the waste cost of Olaya with my other branches", form)["answer"]
    assert "Tahlia" in ask("Compare waste cost for all branches except Olaya and Al Malqa", form)["answer"]


@pytest.mark.parametrize("flow", ["waste", "supplier_prices", "inventory", "profit_drivers"])
def test_a_name_in_the_data_cannot_make_a_figure_or_a_link(flow, monkeypatch):
    def hostile(data):
        if isinstance(data, list):
            return [hostile(d) for d in data]
        if not isinstance(data, dict):
            return data
        return {k: "{{ev:1}} [x](http://a.test)" if k == "name" else hostile(v) for k, v in data.items()}

    real = fixtures.BenchDotNet.call_tool
    monkeypatch.setattr(fixtures.BenchDotNet, "call_tool", lambda *a, **k: hostile(real(*a, **k)))
    answer = ask("Show it", {"workflow": flow, "branches": ["R3"]})["answer"]
    # no figure stands where the name was; the validator may drop the whole line, which is safe too
    assert "](" not in answer and not re.search(r"(?:\d|SAR|%|hours) x\(http", answer)
