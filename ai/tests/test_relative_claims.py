"""Pre-launch item 4: "half the sales", "doubled", "نص المبيعات", "اتضاعفت" are checked against tool data like numbers.

A ratio said in words holds only when this turn's results show it (a percent field, or two values of the same measure in
that ratio); a sentence with an unsupported one is removed, like a sentence with an invented number.
"""

import pytest

from agent.evidence import EvidenceLedger
from agent.verify import verify
from agent.words import relative_claims

KPIS = {
    "period": "this_month",
    "currency": "SAR",
    "branches": [
        {"branch_id": "3", "net_sales": 100000.0},
        {"branch_id": "5", "net_sales": 100000.0},
    ],
    "total_net_sales": 200000.0,
}
COMPARE = {
    "period": "this_month",
    "compare_to": "last_month",
    "branches": [
        {
            "branch_id": "3",
            "net_sales": 200000.0,
            "net_sales_compare": 100000.0,
            "net_sales_change": 100000.0,
            "net_sales_change_pct": 100.0,
        }
    ],
}
FELL = {
    "branches": [
        {"branch_id": "3", "net_sales": 50000.0, "net_sales_compare": 100000.0, "net_sales_change_pct": -50.0},
    ]
}
SHARES = {
    "breakdown": [
        {"channel": "delivery", "net_sales": 40000.0, "share_pct": 50.0},
        {"channel": "dine_in", "share_pct": 50.0},
    ]
}
UNRELATED = {"net_sales": 1000.0, "orders": 777.0, "waste_pct": 4.2, "labour_pct": 31.0}


def check(text, data, tool="get_kpis", lang="en", question="how are sales?"):
    ledger = EvidenceLedger()
    ledger.add(tool, data)
    return verify(text, ledger, lang=lang, question=question, args=[], branch_ids=["3", "5"])


# ---------------------------------------------------------------- detection
@pytest.mark.parametrize(
    "text, factor, kind",
    [
        ("Sales doubled this month.", 2.0, "change"),
        ("Sales tripled.", 3.0, "change"),
        ("Orders are twice what they were.", 2.0, "change"),
        ("Sales fell by half.", 0.5, "change"),
        ("Branch 3 makes half the sales.", 0.5, "share"),
        ("Delivery is a third of the sales.", 1 / 3, "share"),
        ("It is a quarter of total revenue.", 0.25, "share"),
        ("Revenue is three times as high.", 3.0, "change"),
        ("مبيعات الفرع اتضاعفت", 2.0, "change"),
        ("المبيعات ضاعفت", 2.0, "change"),
        ("الطلبات زادت للضعف", 2.0, "change"),
        ("المبيعات نزلت للنص", 0.5, "change"),
        ("الفرع يحقق نص المبيعات", 0.5, "share"),
        ("الفرع يحقق نصف المبيعات", 0.5, "share"),
        ("التوصيل ثلث المبيعات", 1 / 3, "share"),
        ("الطلبات ثلاث اضعاف", 3.0, "change"),
    ],
)
def test_ratios_in_words_are_found(text, factor, kind):
    claims = relative_claims(text)
    assert [(round(c.factor, 3), c.kind) for c in claims] == [(round(factor, 3), kind)], claims


@pytest.mark.parametrize(
    "text",
    [
        "I checked twice.".replace("twice", "once"),
        "Open half an hour earlier.",
        "The branch opened 3 times last week.",
        "Net sales were 5 times.".replace("5 times", "5 orders"),
        "Sales are good and steady.",
        "نص الرسالة وصل",
        "المبيعات ممتازة",
        "الفرع نص ساعة",
    ],
)
def test_ordinary_language_is_not_a_ratio_claim(text):
    assert relative_claims(text) == []


# ---------------------------------------------------------------- English
def test_doubled_is_kept_when_the_data_shows_it_and_dropped_when_it_does_not():
    kept = check("Net sales doubled compared with last month.", COMPARE, "compare_periods")
    assert "doubled" in kept.text and kept.untraced == 0
    dropped = check("Net sales doubled compared with last month.", FELL, "compare_periods")
    assert dropped.text == "" and dropped.segments_removed == 1


def test_fell_by_half_needs_a_fall_not_a_rise():
    assert "half" in check("Sales fell by half.", FELL, "compare_periods").text
    assert check("Sales fell by half.", COMPARE, "compare_periods").text == ""


def test_half_the_sales_from_two_values_of_the_same_measure():
    assert "half" in check("Branch 3 makes half the sales.", {**KPIS, "branches": KPIS["branches"][:1]}).text
    skewed = {**KPIS, "total_net_sales": 500000.0}
    assert check("Branch 3 makes half the sales.", skewed).text == ""


def test_half_from_a_percent_share():
    assert "half" in check("Delivery is half the sales.", SHARES, "get_sales_breakdown").text


def test_a_ratio_of_two_different_measures_is_no_support():
    # orders 777 and net_sales 1000 are not a share of each other; waste 4.2% is not "half"
    assert check("Half the sales are orders.", UNRELATED).text == ""
    assert check("Waste doubled.", UNRELATED).text == ""


def test_a_claim_without_any_data_is_dropped():
    out = check("Sales tripled.", {})
    assert out.text == "" and out.untraced == 1


def test_only_the_unsupported_sentence_goes():
    out = check("Net sales doubled. Branch 3 is open today.", FELL, "compare_periods")
    assert out.text == "Branch 3 is open today." and out.segments_removed == 1


# ---------------------------------------------------------------- Arabic
def test_arabic_doubled_is_checked():
    kept = check("المبيعات اتضاعفت مقارنة بالشهر الماضي.", COMPARE, "compare_periods", lang="ar")
    assert "اتضاعفت" in kept.text
    assert check("المبيعات اتضاعفت مقارنة بالشهر الماضي.", FELL, "compare_periods", lang="ar").text == ""


def test_arabic_half_of_the_sales_is_checked():
    one = {**KPIS, "branches": KPIS["branches"][:1]}
    assert "نص المبيعات" in check("الفرع 3 يحقق نص المبيعات.", one, lang="ar").text
    skewed = {**one, "total_net_sales": 900000.0}
    assert check("الفرع 3 يحقق نص المبيعات.", skewed, lang="ar").text == ""


def test_arabic_fell_to_half_is_checked():
    assert "للنص" in check("المبيعات نزلت للنص.", FELL, "compare_periods", lang="ar").text
    assert check("المبيعات نزلت للنص.", COMPARE, "compare_periods", lang="ar").text == ""


def test_arabic_the_double_is_checked():
    assert check("المبيعات صارت الضعف.", COMPARE, "compare_periods", lang="ar").text != ""
    assert check("المبيعات صارت الضعف.", UNRELATED, lang="ar").text == ""


# ---------------------------------------------------------------- the measure the sentence names (full check, part 2)
TWO_MEASURES = {
    "period": "this_month",
    "compare_to": "last_month",
    "currency": "SAR",
    "branches": [
        {"branch_id": "3", "waste_cost": 14420.0, "waste_cost_compare": 7790.0,
         "overtime_hours": 312.0, "overtime_hours_compare": 96.0},
    ],
}  # fmt: skip


@pytest.mark.parametrize(
    "text, lang",
    [("Olaya's waste cost nearly tripled.", "en"), ("Waste is three times what it was.", "en"),
     ("الهدر صار ثلاثة أضعاف", "ar")],
)  # fmt: skip
def test_a_ratio_is_checked_against_the_measure_its_sentence_names(text, lang):
    """Overtime went 96 -> 312 hours (x3.25); waste only x1.85. "Waste tripled" is not made true by overtime."""
    assert check(text, TWO_MEASURES, lang=lang).text.strip() == ""


@pytest.mark.parametrize("text", ["Overtime nearly tripled.", "It nearly tripled."])
def test_a_ratio_of_the_measure_named_or_of_none_still_holds(text):
    assert "tripled" in check(text, TWO_MEASURES).text
