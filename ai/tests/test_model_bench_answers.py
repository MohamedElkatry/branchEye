"""The Hybrid's answers are written by code (eval/model_bench/hybrid.py): the first sentence answers the question, every
cause comes from the root-cause data, no code word reaches the user, and a missing value is said, never read as zero."""

import re

import pytest

from eval.model_bench import fixtures
from tests.test_model_bench_reader import ask_with

R1 = {"branches": ["R1"]}


def first(message, form, lang="en", faults=None):
    return ask_with(message, form, faults, lang)["answer"].split("\n")[0]


@pytest.mark.parametrize(
    "message, form, lang, parts",
    [
        ("Net sales at Olaya?", {"workflow": "kpi", "metric": "net_sales", **R1}, "en",
         ["Olaya", "this month", "248,600 SAR"]),
        ("كم مبيعات العليا؟", {"workflow": "kpi", "metric": "net_sales", **R1}, "ar",
         ["Olaya", "هذا الشهر", "248,600 ريال"]),
        ("Rank my branches by sales", {"workflow": "compare_branches", "metric": "net_sales"}, "en",
         ["Highest net sales", "Olaya", "248,600", "Lowest", "Al Sulimaniyah", "172,900"]),
        ("Why did profit drop at Al Malqa?", {"workflow": "profit_drivers", "branches": ["R2"]}, "en",
         ["Operating profit fell at", "Al Malqa", "24,550 SAR vs 26,980 SAR last month", "-9%"]),
        ("Why did profit drop in Riyadh?", {"workflow": "profit_drivers"}, "en",
         ["Biggest fall in operating profit this month", "Al Sulimaniyah", "-22%"]),
        ("ليش نزل الربح بالرياض؟", {"workflow": "profit_drivers"}, "ar",
         ["أكبر انخفاض", "الربح التشغيلي", "Al Sulimaniyah", "-22%"]),
        ("How is waste at Olaya?", {"workflow": "waste", **R1}, "en",
         ["Olaya", "14,420 SAR vs 7,790 SAR last month", "+85.1%"]),
        ("Waste in my branches", {"workflow": "waste"}, "en", ["Highest waste cost", "Olaya", "14,420 SAR"]),
        ("Overtime at Al Malqa?", {"workflow": "labour", "branches": ["R2"]}, "en",
         ["Al Malqa", "312 hours vs 96 hours"]),
        ("Supplier prices at Olaya", {"workflow": "supplier_prices", **R1}, "en",
         ["Biggest price rise", "Arabica beans 1kg", "Al Bunn Trading", "61.5 SAR vs 53.9 SAR", "+14.1%"]),
        ("What is about to run out?", {"workflow": "inventory"}, "en",
         ["Arabica beans 1kg", "Al Sulimaniyah", "2.5 days"]),
        ("Why is food cost up at Al Sulimaniyah?", {"workflow": "food_cost", "branches": ["R3"]}, "en",
         ["Cost of sales rose at", "Al Sulimaniyah", "36.2% vs 31.9% last month", "+4.3"]),
    ],
)  # fmt: skip
def test_the_first_line_answers_the_question(message, form, lang, parts):
    line = first(message, form, lang)
    assert [p for p in parts if p not in line] == [], line


@pytest.mark.parametrize(
    "message, metric, lang, first_branch",
    [
        ("Which branch has the lowest sales?", "net_sales", "en", "Al Sulimaniyah"),
        ("Which branch sells the most?", "net_sales", "en", "Olaya"),
        ("مين أقل فرع في المبيعات؟", "net_sales", "ar", "Al Sulimaniyah"),
        ("Which is my best branch by labour %?", "labour_pct", "en", "Tahlia"),
        ("Which is my worst branch by labour %?", "labour_pct", "en", "Al Malqa"),
        ("مين أسوأ فرع في الربح؟", "operating_profit", "ar", "Al Sulimaniyah"),
        ("مين أفضل فرع في الربح؟", "operating_profit", "ar", "Olaya"),
    ],
)
def test_a_ranking_starts_from_the_end_that_was_asked_for(message, metric, lang, first_branch):
    line = first(message, {"workflow": "compare_branches", "metric": metric}, lang)
    named = min((line.index(n), n) for n in fixtures.NAMES.values() if n in line)
    assert named[1] == first_branch, line


def test_a_question_about_a_fall_that_did_not_happen_says_so():
    line = first("Why did profit drop in Jeddah?", {"workflow": "profit_drivers", "city": "Jeddah"})
    assert "rose" in line and "29,440 SAR vs 28,860 SAR" in line and "fell" not in line


def test_a_branch_that_did_not_fall_is_not_among_the_problems():
    out = ask_with("Why did profit drop?", {"workflow": "profit_drivers", "top_n": 5})["answer"]
    problems, rest = out.split("Did not fall")
    assert "Tahlia" not in problems and "Tahlia" in rest


def test_a_cause_is_given_only_when_the_data_names_one():
    malqa = ask_with("Why did profit drop at Al Malqa?", {"workflow": "profit_drivers", "branches": ["R2"]})["answer"]
    assert "Main driver in the root-cause data: labour and overtime." in malqa and "likely causes" in malqa
    faults = {"empty": ["/ai/results/root-causes"]}
    none = ask_with("Why did profit drop at Al Malqa?", {"workflow": "profit_drivers", "branches": ["R2"]}, faults)[
        "answer"
    ]
    assert "names no main driver" in none and "labour and overtime" not in none


FLOWS = [
    {"workflow": "profit_drivers"},
    {"workflow": "kpi"},
    {"workflow": "kpi", "metric": "labour_pct"},
    {"workflow": "compare_branches", "metric": "waste_cost"},
    {"workflow": "waste"},
    {"workflow": "waste", **R1},
    {"workflow": "labour"},
    {"workflow": "labour", **R1},
    {"workflow": "supplier_prices"},
    {"workflow": "inventory"},
    {"workflow": "food_cost"},
    {"workflow": "biggest_change_detail", "metric": "operating_profit", "detail": "waste"},
]


@pytest.mark.parametrize("lang", ["en", "ar"])
@pytest.mark.parametrize("form", FLOWS, ids=lambda f: "-".join(map(str, f.values())))
def test_no_code_word_reaches_the_user(form, lang):
    answer = ask_with("?", form, lang=lang)["answer"]
    assert not re.search(r"[A-Za-z]+_[A-Za-z_]+", answer), answer
    assert "None" not in answer and "{" not in answer
    if lang == "ar":
        assert not re.search(r"expired|production|reorder|month|hours", answer), answer


def test_the_basis_says_the_period_in_words():
    form = {"workflow": "kpi", **R1}
    assert "Basis: branch R1; this month; data until 2026-12-27." in ask_with("?", form)["answer"]
    assert "الأساس: الفرع R1; هذا الشهر; البيانات حتى 2026-12-27." in ask_with("?", form, lang="ar")["answer"]


def test_overstaffed_hours_are_not_said_as_a_rise_in_labour():
    answer = ask_with("العمالة في الملقا", {"workflow": "labour", "branches": ["R2"]}, lang="ar")["answer"]
    assert "زيادة في العمالة" not in answer and "ساعات بموظفين أكثر من الحاجة: 18" in answer


def test_a_price_that_fell_is_not_called_unchanged(monkeypatch):
    monkeypatch.setattr(fixtures, "SUPPLIER", [("Fresh milk 1L", "Najd Dairy", 4.6, 5.0, ["R1"])])
    answer = ask_with("Supplier prices at Olaya", {"workflow": "supplier_prices", **R1})["answer"]
    assert "No supplier price rose this month" in answer.split("\n")[0]
    assert "4.6 SAR vs 5 SAR" in answer and "-8%" in answer and "unchanged" not in answer


def test_code_writes_the_answer_and_the_model_is_asked_once():
    form = {"workflow": "profit_drivers"}
    assert len(ask_with("Why did profit drop?", form)["trace"]["llm_calls"]) == 1


def test_the_waste_of_one_branch_is_listed_by_item():
    answer = ask_with("Show Olaya's waste by item", {"workflow": "waste", **R1})["answer"]
    assert "Fresh milk 1L: 5,210 SAR (expired)" in answer and "Butter croissant: 3,980 SAR (over-production)" in answer


def test_stock_of_several_branches_names_each_one():
    answer = ask_with("What is about to run out?", {"workflow": "inventory"})["answer"]
    listed = [line for line in answer.split("\n") if re.match(r"\d\. ", line)]
    assert len(listed) == 4 and all(sum(n in line for n in fixtures.NAMES.values()) == 1 for line in listed)


def test_the_biggest_change_without_a_topic_lists_every_branch():
    form = {"workflow": "biggest_change_detail", "metric": "net_sales"}
    out = ask_with("Which branch's sales grew the most?", form)
    assert out["answer"].startswith("Biggest rise in net sales this month: **Tahlia (J1)**")
    assert [n for n, _ in out["calls"]] == ["compare_periods"]
    assert all(name in out["answer"] for name in fixtures.NAMES.values())


@pytest.mark.parametrize("period, rose", [("this_month", True), ("this_week", False), ("last_month", False)])
def test_a_price_that_changed_outside_the_period_did_not_change_in_it(period, rose):
    """The price in force since 1 December (`effective_from`) is no change of this week or of November."""
    form = {"workflow": "supplier_prices", "period": period, **R1}
    answer = ask_with(f"Which supplier prices went up {period.replace('_', ' ')}?", form)["answer"]
    head, rest = answer.split("\n", 1)
    assert head.startswith("Biggest price rise" if rose else "No supplier price rose")
    assert "61.5 SAR" in rest and "53.9 SAR" in rest and "+14.1%" in rest  # the change is shown, with its date
    assert ("since 2026-12-01" in rest) is not rose and "couldn't be traced" not in answer


def test_the_topic_the_words_name_is_shown_for_the_branch_that_moved_most():
    form = {"workflow": "biggest_change_detail", "metric": "operating_profit"}  # the model left the detail out
    out = ask_with("Which branch's profit fell most? Then show its supplier prices.", form)
    assert [(n, a.get("branch_id")) for n, a in out["calls"]] == [
        ("compare_periods", None),
        ("get_supplier_prices", "R3"),
    ]
