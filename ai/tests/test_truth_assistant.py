"""What a manager asks the assistant, against the raw days of tests/assistant_world.py added up. Rows Q1 to Q14 of
docs/plans/AI_FULL_CHECK_ASSISTANT.md. The scripted form is the best a model can return with the form's five periods, so
what is tested here is the code around it."""

from __future__ import annotations

import itertools
import re
from dataclasses import replace
from typing import Any

import pytest

from eval.model_bench.reader import is_known_place

from contracts.tools import PageContext
from eval.model_bench import fixtures, hybrid
from tests import assistant_world as w


@pytest.fixture(autouse=True)
def world(monkeypatch):
    monkeypatch.setattr(fixtures, "facts", w.facts)


def ask(message: str, form: dict[str, Any], lang: str = "en", branches=None, history=None, **dotnet: Any):
    user = w.manager(lang, branches)
    api = w.WorldDotNet(user, **dotnet)
    out = hybrid.chat(w.Form(form), w.request(message, user, history), api)
    return out["answer"], out


def sales(branch: str, period: str) -> float:
    return w.value(branch, "net_sales", period) or 0.0


OLAYA = {"workflow": "kpi", "metric": "net_sales", "branches": ["R1"]}
OCT, NOV, NOV27, DEC27 = (f"2026-{a}..2026-{z}" for a, z in (
    ("10-01", "10-31"), ("11-01", "11-30"), ("11-01", "11-27"), ("12-01", "12-27")))  # fmt: skip


def test_no_two_figures_of_the_world_are_equal():
    periods = ["this_month", "last_month", "last_week", "yesterday", OCT, NOV27, "2026-07-01..2026-09-30", "2025-12-01..2025-12-27"]  # fmt: skip # noqa: E501
    seen: dict[float, tuple] = {}
    for b, m, p in itertools.product(w.NAMES, ("net_sales", "operating_profit", "waste_cost", "labour_cost"), periods):
        if (v := w.value(b, m, p)) is not None:
            assert v not in seen, (v, seen[v], (b, m, p))
            seen[v] = (b, m, p)


# ---------------------------------------------------------------- Q1: the time asked about
TIMES = [
    ("in October", "في أكتوبر", OCT),
    ("last October", "في شهر أكتوبر الماضي", OCT),
    ("in month 10", "في شهر ١٠", OCT),
    ("in November", "في نوفمبر", "last_month"),
    ("in December", "في ديسمبر", "this_month"),
    ("in October 2025", "في أكتوبر 2025", "2025-10-01..2025-10-31"),
    ("in November last year", "في نوفمبر السنة اللي فاتت", "2025-11-01..2025-11-30"),
    ("yesterday", "أمس", "2026-12-27..2026-12-27"),
    ("yesterday", "امبارح", "2026-12-27..2026-12-27"),
    ("the day before yesterday", "أول أمس", "2026-12-26..2026-12-26"),
    ("on 15 December", "يوم 15 ديسمبر", "2026-12-15..2026-12-15"),
    ("on December 15th", "في ١٥ من ديسمبر", "2026-12-15..2026-12-15"),
    ("on 15/12", "يوم 15/12/2026", "2026-12-15..2026-12-15"),
    ("on 2026-12-15", "يوم 15", "2026-12-15..2026-12-15"),
    ("on Friday", "يوم الجمعة", "2026-12-25..2026-12-25"),
    ("last Monday", "الاثنين اللي فات", "2026-12-21..2026-12-21"),
    ("3 days ago", "قبل ٣ أيام", "2026-12-25..2026-12-25"),
    ("from 1 to 10 December", "من 1 إلى 10 ديسمبر", "2026-12-01..2026-12-10"),
    ("between December 1 and December 10", "من ١ ديسمبر لغاية ١٠ ديسمبر", "2026-12-01..2026-12-10"),
    ("December 1-10", "من يوم 1 ديسمبر الى يوم 10 ديسمبر", "2026-12-01..2026-12-10"),
    ("from 25 November to 5 December", "من 25 نوفمبر الى 5 ديسمبر", "2026-11-25..2026-12-05"),
    ("from October to November", "من أكتوبر إلى نوفمبر", "2026-10-01..2026-11-30"),
    ("over the last 3 days", "آخر ٣ أيام", "2026-12-25..2026-12-27"),
    ("in the past three days", "اخر تلات ايام", "2026-12-25..2026-12-27"),
    ("in the last 2 weeks", "آخر أسبوعين", "2026-12-14..2026-12-27"),
    ("in the last two months", "آخر شهرين", "2026-10-01..2026-11-30"),
    ("in Q3", "في الربع الثالث", "2026-07-01..2026-09-30"),
    ("this quarter", "هذا الربع", "2026-10-01..2026-12-28"),
    ("last quarter", "الربع اللي فات", "2026-07-01..2026-09-30"),
    ("this year", "هذه السنة", "2026-01-01..2026-12-28"),
    ("so far this year", "السنة دي", "2026-01-01..2026-12-28"),
    ("last year", "السنة الماضية", "2025-01-01..2025-12-31"),
    ("in 2025", "سنة 2025", "2025-01-01..2025-12-31"),
    ("since 1 November", "من أول نوفمبر", "2026-11-01..2026-12-28"),
    ("since the beginning of the month", "من بداية الشهر", "this_month"),
    ("so far this month", "الشهر الحالي", "this_month"),
    ("last month", "الشهر اللي فات", "last_month"),
    ("last week", "الأسبوع الماضي", "last_week"),
]


@pytest.mark.parametrize("guess", ["this_month", "last_week"])
@pytest.mark.parametrize("english, arabic, period", TIMES)
def test_the_figure_is_of_the_time_asked_about(english, arabic, period, guess):
    truth = sales("R1", period)
    for message, lang in ((f"What were sales at Olaya {english}?", "en"), (f"كم مبيعات العليا {arabic}؟", "ar")):
        answer, out = ask(message, {**OLAYA, "period": guess}, lang)
        assert [a["period"] for _, a in out["calls"]] == [period], (message, answer)
        assert w.numbers(answer) == [truth], (message, answer)


UNPLACED = [
    ("over the weekend", "في نهاية الأسبوع"),
    ("in Ramadan", "في رمضان"),
    ("in the first week of December", "في أول أسبوع من ديسمبر"),
    ("in the middle of November", "في منتصف نوفمبر"),
    ("on Fridays", "كل جمعة"),
    ("in the month before last", "الشهر اللي قبل الماضي"),
    ("in the last few days", "آخر كم يوم"),
]


@pytest.mark.parametrize("english, arabic", UNPLACED)
def test_a_time_with_no_clear_dates_is_said_and_never_replaced(english, arabic):
    for message, lang in ((f"What were sales at Olaya {english}?", "en"), (f"كم مبيعات العليا {arabic}؟", "ar")):
        answer, out = ask(message, {**OLAYA, "period": "last_month"}, lang)
        assert w.numbers(answer) == [] and out["calls"] == [], (message, answer)
        assert ("which dates" in answer) if lang == "en" else ("الفترة" in answer), (message, answer)


@pytest.mark.parametrize(
    "message, lang",
    [
        ("What will we sell at Olaya tomorrow?", "en"),
        ("How much will Olaya sell next week?", "en"),
        ("كم بتكون مبيعات العليا بكرة؟", "ar"),
        ("توقع مبيعات العليا الأسبوع الجاي", "ar"),
        ("What were sales at Olaya in January 2027?", "en"),
    ],
)
def test_days_to_come_have_no_figure(message, lang):
    answer, out = ask(message, OLAYA, lang)
    assert w.numbers(answer) == [] and out["calls"] == [], answer
    assert ("forecast" in answer) if lang == "en" else ("توقع" in answer), answer


@pytest.mark.parametrize(
    "message, form, tool",
    [
        ("How many days of cover do we have at Olaya?", {"workflow": "inventory"}, "get_inventory_status"),
        ("Which items run out within a week at Olaya?", {"workflow": "inventory"}, "get_inventory_status"),
        ("كم يوم يكفينا المخزون في العليا؟", {"workflow": "inventory"}, "get_inventory_status"),
        ("Sales at Olaya may be low, how are they?", OLAYA, "get_kpis"),
        ("How are sales at Olaya these days?", OLAYA, "get_kpis"),
        ("كم مبيعات العليا هالأيام؟", OLAYA, "get_kpis"),
    ],
)
def test_a_time_word_that_names_no_period_changes_nothing(message, form, tool):
    answer, out = ask(message, {**form, "branches": ["R1"]}, "ar" if "؟" in message else "en")
    assert [t for t, _ in out["calls"]] == [tool] and w.numbers(answer), answer


def test_a_follow_up_keeps_the_dates_of_the_question_before_it():
    asked = "What were sales at Olaya in October?"
    before = [{"role": "user", "content": asked}, {"role": "assistant", "content": "…"}]
    answer, _ = ask("And Tahlia?", {**OLAYA, "branches": ["J1"], "period": "last_month"}, history=before)
    assert w.numbers(answer) == [sales("J1", OCT)], answer


# ---------------------------------------------------------------- Q2, Q3, Q14: what it is compared with
def change(branch: str, metric: str, now: str, was: str) -> list[float]:
    """What a comparison states: the figure, the one before it, and the change of an amount in percent."""
    a, b = w.value(branch, metric, now), w.value(branch, metric, was)
    assert a is not None and b is not None
    return [a, b, w.pct(a, b) or 0.0]


COMPARED = [
    ("Did sales drop at Olaya?", "هل نزلت مبيعات العليا؟", DEC27, NOV27),
    ("How are sales at Olaya doing against last month?", "كيف مبيعات العليا مقارنة بالشهر الماضي؟", DEC27, NOV27),
    ("Compare Olaya's sales this month with last month", "قارن مبيعات العليا هذا الشهر بالشهر الماضي", DEC27, NOV27),
    ("Did sales drop at Olaya last month?", "هل نزلت مبيعات العليا الشهر الماضي؟", "last_month", OCT),
    ("Sales at Olaya in November compared with October", "مبيعات العليا في نوفمبر مقارنة بأكتوبر", "last_month", OCT),
    ("Compare Olaya's sales in October and November", "قارن مبيعات العليا بين أكتوبر ونوفمبر", "last_month", OCT),
    ("How are sales at Olaya this month compared to last year?", "كيف مبيعات العليا هذا الشهر مقارنة بالسنة الماضية؟",
     DEC27, "2025-12-01..2025-12-27"),
    ("Did sales at Olaya rise against the same month last year?",
     "هل زادت مبيعات العليا عن نفس الشهر السنة اللي فاتت؟", DEC27, "2025-12-01..2025-12-27"),
    ("Are sales at Olaya this month up on October?", "هل مبيعات العليا هذا الشهر أعلى من أكتوبر؟", DEC27,
     "2026-10-01..2026-10-27"),
    ("Did sales at Olaya drop yesterday?", "هل نزلت مبيعات العليا أمس؟", "yesterday", "2026-12-20..2026-12-20"),
    ("Did sales at Olaya drop this quarter?", "هل نزلت مبيعات العليا هذا الربع؟", "2026-10-01..2026-12-27",
     "2026-07-01..2026-09-26"),
    ("Did sales at Olaya drop last week?", "هل نزلت مبيعات العليا الأسبوع الماضي؟", "last_week",
     "2026-12-13..2026-12-19"),  # Sunday weeks (C-073 default): the one before 20-26 Dec
]  # fmt: skip


@pytest.mark.parametrize("flow", ["kpi", "compare_branches"])
@pytest.mark.parametrize("english, arabic, now, was", COMPARED)
def test_a_change_is_measured_over_equal_days(english, arabic, now, was, flow):
    for message, lang in ((english, "en"), (arabic, "ar")):
        answer, _ = ask(message, {**OLAYA, "workflow": flow, "period": "last_month"}, lang)
        assert w.numbers(answer) == change("R1", "net_sales", now, was), (message, answer)


def test_a_rise_is_not_told_as_a_fall():
    """27 days of December against the 30 of November read as a fall of 9.7%; the same days rose by 0.3%."""
    truth = change("R1", "net_sales", DEC27, NOV27)
    assert truth[2] > 0 and sales("R1", DEC27) < sales("R1", NOV)
    answer, _ = ask("Why did sales change at Olaya?", {**OLAYA, "workflow": "profit_drivers"})
    assert answer.startswith("Net sales rose at **Olaya (R1)** this month: ") and w.numbers(answer) == truth, answer
    assert "last month up to the same day" in answer
    answer, _ = ask("ليش تغيرت مبيعات العليا؟", {**OLAYA, "workflow": "profit_drivers"}, "ar")
    assert "ارتفاع" in answer and "الشهر الماضي حتى نفس اليوم" in answer, answer


@pytest.mark.parametrize("limit, holds", [(5, False), (0.1, False)])
def test_a_condition_on_a_fall_is_tested_over_equal_days(limit, holds):
    cond = {"metric": "net_sales", "test": "fall", "op": ">", "value": limit, "then": "waste", "else": "labour"}
    form = {"workflow": "conditional", "branches": ["R1"], "condition": cond}
    answer, _ = ask(f"If sales at Olaya fell more than {limit}% show me the waste", form)
    assert "does not hold" in answer and "waste cost" not in answer.lower(), answer


def test_every_branch_is_compared_over_the_days_all_of_them_have(monkeypatch):
    """Al Malqa's data stopped on 10 December. Its 10 days are not set against the 27 of another month."""
    late = w.facts()
    late.branches["R2"] = replace(late.branches["R2"], data_until=w.date(2026, 12, 10))
    monkeypatch.setattr(fixtures, "facts", lambda: late)
    raw = w.day
    monkeypatch.setattr(w, "day", lambda b, d: None if b == "R2" and d > w.date(2026, 12, 10) else raw(b, d))
    form = {"workflow": "biggest_change_detail", "metric": "net_sales", "branches": ["R1", "R2"]}
    answer, _ = ask("Which branch's sales changed most?", form)
    first = change("R1", "net_sales", DEC27, NOV27)
    assert [n for n in w.numbers(answer) if n in first] and sales("R2", "last_month") not in w.numbers(answer), answer
    assert "Not compared" in answer and "2026-12-10" in answer, answer
    alone, _ = ask("Did sales drop at Al Malqa?", {**OLAYA, "branches": ["R2"]})
    assert w.numbers(alone)[:3] == change("R2", "net_sales", "2026-12-01..2026-12-10", "2026-11-01..2026-11-10"), alone


def test_a_branch_left_out_of_a_comparison_is_still_missed_in_the_next_topic(monkeypatch):
    late = w.facts()
    late.branches["R2"] = replace(late.branches["R2"], data_until=w.date(2026, 12, 10))
    monkeypatch.setattr(fixtures, "facts", lambda: late)
    raw = w.day
    monkeypatch.setattr(w, "day", lambda b, d: None if b == "R2" else raw(b, d))  # and no waste rows at all
    form = {"workflow": "compare_branches", "metric": "net_sales", "also": ["waste"], "branches": ["R1", "R2"]}
    answer, _ = ask("Did sales fall at Olaya and Al Malqa? Also show the waste cost", form)
    waste = answer[answer.lower().index("**waste") :]
    assert "Al Malqa" in waste, answer


def test_a_period_without_a_complete_day_is_not_compared():
    answer, _ = ask("Did sales drop at Olaya today?", OLAYA)
    assert w.numbers(answer) == [] and "2026-12-27" in answer, answer


def test_every_branch_shows_its_change_when_the_question_is_about_one():
    form = {**OLAYA, "workflow": "compare_branches", "branches": []}
    answer, _ = ask("قارن مبيعات هذا الشهر بالشهر الماضي", form, "ar")
    for b in ("R1", "R2", "R3", "J1"):
        assert set(change(b, "net_sales", DEC27, NOV27)) <= set(w.numbers(answer)), (b, answer)
    assert "لا يوجد رقم سابق" in answer  # Corniche opened this month


# ---------------------------------------------------------------- Q9: a result of its own dates
def test_a_result_to_the_last_day_of_data_is_the_period_asked_about():
    answer, _ = ask("Labour cost at Olaya this month", {"workflow": "labour", "branches": ["R1"]})
    assert "Note:" not in answer and "at **Olaya (R1)** this month" in answer, answer
    truth = [w.value("R1", m, p) for m in ("labour_cost", "overtime_hours") for p in (DEC27, NOV27)]
    assert set(truth) <= set(w.numbers(answer)), answer


def test_a_result_of_other_dates_is_shown_with_them():
    answer, _ = ask("Labour cost at Olaya yesterday", {"workflow": "labour", "branches": ["R1"]})
    note = "Note: staffing came back for 2026-12-01 to 2026-12-27, not for 2026-12-27."
    assert note in answer and "from 2026-12-01 to 2026-12-27" in answer.split("\n")[0], answer
    answer, _ = ask("تكلفة العمالة في العليا أمس", {"workflow": "labour", "branches": ["R1"]}, "ar")
    assert "عن من" not in answer and "عن الفترة من 2026-12-01 إلى 2026-12-27" in answer, answer


# ---------------------------------------------------------------- Q4, Q17: a place that is not the user's
STRANGE = [  # question, language, what a model picks for want of the right one, the place as the user wrote it
    ("What are net sales in Khobar this month?", "en", ["D1"], "Khobar"),
    ("what are net sales in khobar this month?", "en", [], "khobar"),
    ("Net sales at the Hittin branch this month?", "en", ["R1"], "Hittin"),
    ("Hittin branch sales this month", "en", [], "Hittin"),
    ("What were sales at Hittin last month?", "en", ["R1"], "Hittin"),
    ("Did Hittin's sales drop this month?", "en", ["R1"], "Hittin"),
    ("How much did branch R9 sell this month?", "en", [], "R9"),
    ("Labour cost at King Road this month", "en", ["R1"], "King Road"),
    ("Net sales in Egypt this month", "en", [], "Egypt"),
    ("Net sales in Dubai this month", "en", ["D1"], "Dubai"),
    ("كم مبيعات فرع الخبر هالشهر؟", "ar", ["D1"], "الخبر"),
    ("كم مبيعات فروع مكة؟", "ar", [], "مكة"),
    ("مبيعات الخبر كام الشهر ده؟", "ar", ["D1"], "الخبر"),
    ("كم مبيعات فرع النخيل هذا الشهر؟", "ar", [], "النخيل"),
    ("كم المبيعات في مصر هذا الشهر؟", "ar", [], "مصر"),
    ("كم مبيعات فرع رقم 99؟", "ar", [], "99"),
]


@pytest.mark.parametrize("message, lang, guess, place", STRANGE)
def test_a_place_that_is_not_the_users_is_said_and_never_replaced(message, lang, guess, place):
    metric = "labour_cost" if "Labour" in message else "net_sales"
    answer, out = ask(message, {"workflow": "kpi", "metric": metric, "branches": guess}, lang)
    assert out["calls"] == [], (message, answer)
    # a city or country is repeated; any other name never is (it may be another branch's: merged rule, 30 Dec)
    generic = "can't find that branch" in answer or "ما لقيت هذا الفرع" in answer
    said = place in answer if is_known_place(place) else generic
    assert said and "Olaya (R1)" in answer and not re.search(r"\d{3}", answer.replace("99", "")), answer


def test_a_branch_outside_the_users_access_is_answered_like_one_that_does_not_exist():
    """A manager of Al Malqa asks about Olaya: no other branch's figures, and no hint that Olaya exists."""
    form = {"workflow": "kpi", "metric": "net_sales", "branches": ["R2"]}
    real, _ = ask("What are net sales at Olaya this month?", form, branches=["R2"])
    fake, _ = ask("What are net sales at Hittin this month?", form, branches=["R2"])
    assert w.numbers(real) == [] and real.replace("Olaya", "Hittin") == fake, real


def test_the_users_own_branch_is_still_shown_next_to_a_place_that_is_not_theirs():
    form = {"workflow": "compare_branches", "metric": "net_sales", "branches": ["R1", "D1"]}
    answer, _ = ask("Compare net sales at Olaya and Khobar this month", form)
    assert w.numbers(answer) == [sales("R1", "this_month")] and "Khobar" in answer, answer


@pytest.mark.parametrize(
    "message, branches",
    [
        ("Net sales at Sulimaniyah this month", ["R3"]),  # part of the name
        ("Net sales at Sulaimaniyah this month", ["R3"]),  # other spellings
        ("Net sales at Malga this month", ["R2"]),
        ("Net sales at Olaia branch this month", ["R1"]),
        ("What Were Net Sales At Olaya This Month?", ["R1"]),
        ("NET SALES AT OLAYA THIS MONTH", ["R1"]),
        ("Net Sales for Olaya in December in SAR", ["R1"]),
        ("Net sales for R1 this month", ["R1"]),
        ("Show me Net Sales at Olaya this Month in Arabic", ["R1"]),
        ("Net sales in Riyadh this month", ["R1", "R2", "R3"]),
        ("Which Branch in Riyadh has the lowest Sales this month?", ["R1", "R2", "R3"]),
        ("Net sales in Saudi Arabia this month", list(w.NAMES)),
        ("Net sales in all branches except Khobar this month", list(w.NAMES)),
        ("كم مبيعات فرع العليا هذا الشهر؟", ["R1"]),
        ("كم مبيعات كل فرع هذا الشهر؟", list(w.NAMES)),
        ("كم مبيعات الفرع الرئيسي هذا الشهر؟", ["R1"]),
        ("كم مبيعات فروع الرياض هذا الشهر؟", ["R1", "R2", "R3"]),
        ("أي فرع المبيعات فيه أعلى هذا الشهر؟", list(w.NAMES)),
        ("كم مبيعات فروع السعودية هذا الشهر؟", list(w.NAMES)),
    ],
)
def test_the_users_own_places_are_not_taken_for_strange_ones(message, branches):
    given = branches if len(branches) == 1 else []
    answer, _ = ask(message, {**OLAYA, "branches": given}, "ar" if "؟" in message else "en")
    assert sorted(w.numbers(answer)) == sorted(sales(b, "this_month") for b in branches), answer


@pytest.mark.parametrize(
    "message, form",
    [
        ("Did the price of Arabica beans from Al Bunn Trading go up?", {"workflow": "supplier_prices"}),
        ("What is the change in Fresh Milk prices?", {"workflow": "supplier_prices"}),
        ("Is Fresh Milk about to run out at Olaya?", {"workflow": "inventory", "branches": ["R1"]}),
        ("How much Fresh Milk did we waste at Olaya?", {"workflow": "waste", "branches": ["R1"]}),
    ],
)
def test_an_items_name_is_not_taken_for_a_place(message, form):
    answer, out = ask(message, form)
    assert out["calls"] and w.numbers(answer), answer


def egypt(until=w.UNTIL):
    known = w.facts(until)
    for b, city in (("J1", "Cairo"), ("D1", "Alexandria")):
        known.branches[b] = replace(known.branches[b], country="EG", city=city)
    return known


@pytest.mark.parametrize(
    "message, lang, branches",
    [
        ("Net sales in Egypt this month", "en", ["J1", "D1"]),
        ("Net sales in KSA this month", "en", ["R1", "R2", "R3"]),
        ("كم مبيعات فروع مصر هذا الشهر؟", "ar", ["J1", "D1"]),
        ("كم مبيعات السعودية هذا الشهر؟", "ar", ["R1", "R2", "R3"]),
        ("Net sales this month in all branches except Egypt", "en", ["R1", "R2", "R3"]),
        ("Net sales in Cairo this month", "en", ["J1"]),
        ("كم مبيعات القاهرة هذا الشهر؟", "ar", ["J1"]),
    ],
)
def test_a_country_is_read_like_a_city(message, lang, branches, monkeypatch):
    monkeypatch.setattr(fixtures, "facts", egypt)
    answer, _ = ask(message, {**OLAYA, "branches": []}, lang)
    assert sorted(w.numbers(answer)) == sorted(sales(b, "this_month") for b in branches), answer


# ---------------------------------------------------------------- Q15: the screen the user is on
def on_screen(message: str, form: dict[str, Any], lang: str = "en", branches=None, **page: str) -> str:
    user = w.manager(lang, branches)
    req = w.request(message, user).model_copy(update={"page": PageContext(screen="branch_dashboard", **page)})
    return hybrid.chat(w.Form(form), req, w.WorldDotNet(user))["answer"]


@pytest.mark.parametrize(
    "message, lang",
    [
        ("What are net sales at this branch this month?", "en"),
        ("What are net sales here this month?", "en"),
        ("كم مبيعات هذا الفرع هذا الشهر؟", "ar"),
        ("مبيعات الفرع ده كام الشهر ده؟", "ar"),
        ("كم مبيعات هالفرع هالشهر؟", "ar"),
    ],
)
def test_this_branch_is_the_one_on_the_screen(message, lang):
    form = {**OLAYA, "branches": []}
    assert w.numbers(on_screen(message, form, lang, branch_id="J1")) == [sales("J1", "this_month")]


def test_the_screen_never_widens_what_the_user_may_see_and_yields_to_the_words():
    form = {**OLAYA, "branches": []}
    outside = on_screen("What are net sales at this branch this month?", form, branches=["R2", "R3"], branch_id="J1")
    assert sales("J1", "this_month") not in w.numbers(outside), outside
    named = on_screen("What are net sales at Olaya this month?", OLAYA, branch_id="J1")
    assert w.numbers(named) == [sales("R1", "this_month")]
    every = on_screen("Which branch has the highest net sales this month?", {**form, "workflow": "compare_branches"}, branch_id="J1")  # fmt: skip # noqa: E501
    assert {sales(b, "this_month") for b in w.NAMES} <= set(w.numbers(every)), every


def test_the_screens_period_counts_where_the_question_names_none():
    assert w.numbers(on_screen("What are net sales at Olaya?", OLAYA, period="last_month")) == [sales("R1", NOV)]
    said = on_screen("What are net sales at Olaya this month?", OLAYA, period="last_month")
    assert w.numbers(said) == [sales("R1", "this_month")]


# ---------------------------------------------------------------- Q16: a change either way
def test_the_biggest_change_is_a_rise_when_nothing_fell():
    form = {"workflow": "biggest_change_detail", "metric": "net_sales", "branches": ["R1", "R3"]}
    answer, _ = ask("Which branch's sales changed most this month?", form)
    assert "did not fall" not in answer and answer.startswith("Biggest rise in net sales this month: **Al Sul"), answer
    fell, _ = ask("Which branch's sales fell most this month?", form)
    assert "did not fall" in fell, fell


# ---------------------------------------------------------------- Q5: the currency of the data
MONEY_QUESTIONS = [
    ("What are net sales at Olaya this month?", "كم مبيعات العليا هذا الشهر؟", OLAYA),
    ("Did sales drop at Olaya?", "هل نزلت مبيعات العليا؟", OLAYA),
    ("Why did profit fall at Olaya?", "ليش نزل الربح في العليا؟", {"workflow": "profit_drivers", "branches": ["R1"]}),
    ("Waste cost at Olaya", "تكلفة الهدر في العليا", {"workflow": "waste", "branches": ["R1"]}),
    ("Labour cost at Olaya", "تكلفة العمالة في العليا", {"workflow": "labour", "branches": ["R1"]}),
    ("Supplier prices this month", "أسعار الموردين هذا الشهر", {"workflow": "supplier_prices"}),
]


@pytest.mark.parametrize(
    "currency, english, arabic", [("SAR", "SAR", "ريال"), ("AED", "AED", "درهم"), ("EGP", "EGP", "جنيه")]
)
@pytest.mark.parametrize("en, ar, form", MONEY_QUESTIONS)
def test_every_amount_is_in_the_currency_of_the_data(en, ar, form, currency, english, arabic):
    for message, lang, name in ((en, "en", english), (ar, "ar", arabic)):
        answer, _ = ask(message, form, lang, currency=currency)
        others = {"SAR", "AED", "EGP", "ريال", "درهم", "جنيه"} - {name}
        assert name in answer and not any(o in answer for o in others), answer
        amounts = re.findall(
            r"(?<![\w.+-])(?<!\()\d[\d,]*(?:\.\d+)?(?!\d|[.,]\d|%|-\d)(?: \S+)?", w._NAMES.sub("", answer)
        )
        bare = [a for a in amounts if float(re.sub(r"[^\d.]", "", a.split()[0]) or 0) > 400 and name not in a]
        assert bare == [], answer


def test_no_currency_is_made_up_when_the_data_names_none():
    for message, form in ((m, f) for m, _, f in MONEY_QUESTIONS):
        answer, _ = ask(message, form, currency=None)
        assert w.numbers(answer) and not re.search(r"\bSAR\b|\bAED\b|None", answer), answer


# ---------------------------------------------------------------- Q6: a measure the form lacks
def with_orders(endpoint: str, body: dict[str, Any]) -> dict[str, Any]:
    if "kpis" in endpoint:
        for row in body["branches"]:
            row |= {"orders": round(row["net_sales"] / 47), "aov": 47.25}
    return body


@pytest.mark.parametrize("flow", ["kpi", "compare_branches", "unsupported", "inventory"])
@pytest.mark.parametrize(
    "message, lang, field",
    [
        ("How many orders did we get at Olaya this month?", "en", "orders"),
        ("What is the average order value at Olaya this month?", "en", "aov"),
        ("AOV at Olaya this month", "en", "aov"),
        ("كم طلب جانا في العليا هالشهر؟", "ar", "orders"),
        ("عدد الطلبات في العليا هذا الشهر", "ar", "orders"),
        ("كم متوسط قيمة الطلب في العليا هذا الشهر؟", "ar", "aov"),
        ("متوسط الفاتورة في العليا كام الشهر ده؟", "ar", "aov"),
    ],
)
def test_orders_and_their_value_are_read_from_the_kpis_or_said_missing(message, lang, field, flow):
    form = {**OLAYA, "workflow": flow}
    truth = {"orders": round(sales("R1", "this_month") / 47), "aov": 47.25}[field]
    answer, _ = ask(message, form, lang, change=with_orders)
    assert w.numbers(answer) == [truth], answer
    assert (("ريال" if lang == "ar" else "SAR") in answer.split("\n")[0]) == (field == "aov"), answer
    without, _ = ask(message, form, lang)
    assert w.numbers(without) == [] and ("لا يوجد رقم" if lang == "ar" else "No ") in without, without


def test_orders_are_ranked_and_shown_next_to_sales():
    answer, _ = ask("Which branch had the most orders this month?", {"workflow": "compare_branches", "metric": "net_sales"}, change=with_orders)  # fmt: skip # noqa: E501
    assert "Highest orders this month: **Olaya (R1)**" in answer, answer
    answer, _ = ask("Sales and orders at Olaya this month", OLAYA, change=with_orders)
    assert set(w.numbers(answer)) == {sales("R1", "this_month"), round(sales("R1", "this_month") / 47)}, answer


@pytest.mark.parametrize("flow", ["kpi", "compare_branches", "unsupported"])
@pytest.mark.parametrize(
    "message, lang",
    [
        ("What are our peak hours?", "en"),
        ("What are our best selling products this month?", "en"),
        ("Top 5 items by sales this month", "en"),
        ("Sales by channel this month", "en"),
        ("How much did we sell through delivery this month?", "en"),
        ("Show me daily sales for last week", "en"),
        ("How many customers came this month?", "en"),
        ("وش أكثر الأصناف مبيعًا هالشهر؟", "ar"),
        ("إيه أكتر المنتجات مبيعًا الشهر ده؟", "ar"),
        ("متى وقت الذروة عندنا؟", "ar"),
        ("كم مبيعات التوصيل هذا الشهر؟", "ar"),
        ("المبيعات لكل يوم الأسبوع الماضي", "ar"),
    ],
)
def test_a_split_the_assistant_has_not_is_said_and_never_replaced(message, lang, flow):
    answer, out = ask(message, {"workflow": flow, "metric": "net_sales"}, lang)
    assert out["calls"] == [] and w.numbers(answer) == [], answer
    assert ("by product" in answer) if lang == "en" else ("حسب المنتج" in answer), answer


def test_products_in_a_question_about_waste_are_the_wasted_items():
    answer, _ = ask("Which products do we waste most at Olaya?", {"workflow": "waste", "branches": ["R1"]})
    assert "Butter croissant" in answer, answer


# ---------------------------------------------------------------- Q7, Q8: the documents our own engines publish
def published(endpoint: str, body: dict[str, Any]) -> dict[str, Any]:
    """C-048 has no branch_ids; C-042 has drivers, with their own dates, and no main driver."""
    if endpoint.endswith("supplier-prices"):
        for item in body["items"]:
            del item["branch_ids"]
    if endpoint.endswith("root-causes"):
        days = {"period": {"start": "2026-12-21", "end": "2026-12-27"},
                "baseline_period": {"start": "2026-11-23", "end": "2026-12-20"}}  # fmt: skip
        seen = [{"metric": "orders_per_day", "unit": "count", "value": 151.3, "baseline": 186.4, **days}]
        drivers = [
            {"driver": "data_gap", "rank": 2, "text_key": "root_cause.driver.data_gap", "share_pct": None,
             "params": {"count": 1, "dates": "2026-12-24"}, "evidence_strength": "high", "evidence": []},
            {"driver": "orders_change", "rank": 1, "text_key": "root_cause.driver.orders_change", "share_pct": 91.0,
             "params": {"now": 151.3, "before": 186.4, "pct": -18.8}, "evidence_strength": "high", "evidence": seen},
        ]  # fmt: skip
        ids = [i["branch_id"] for i in body["items"]]
        body["items"] = [
            {"alert_id": "a1", "alert_type": "sales_drop", "branch_id": b, "product_id": None, "label": "hypothesis",
             "drivers": drivers, "not_checked": []} for b in ids if b == "R2"
        ]  # fmt: skip
    return body


@pytest.mark.parametrize(
    "lang, message", [("en", "Supplier prices at Olaya this month"), ("ar", "أسعار الموردين في العليا هذا الشهر")]
)
def test_supplier_prices_without_their_branches_are_read(lang, message):
    answer, _ = ask(message, {"workflow": "supplier_prices", "branches": ["R1"]}, lang, change=published)
    assert {61.5, 53.9, 14.1} <= set(w.numbers(answer)), answer
    assert ("does not say which branches" in answer) if lang == "en" else ("لا تذكر الفروع" in answer), answer


@pytest.mark.parametrize("flow", ["kpi", "supplier_prices", "waste", "labour", "inventory", "food_cost",
                                  "profit_drivers", "compare_branches", "biggest_change_detail"])  # fmt: skip
@pytest.mark.parametrize("body", [{}, {"items": [], "branches": [], "ranking": []}, {"unexpected": 1}])
def test_an_answer_is_never_blank(flow, body):
    for lang in ("en", "ar"):
        answer, _ = ask("Tell me about it", {"workflow": flow}, lang, change=lambda *_: dict(body))
        assert answer.strip(), (flow, body)


@pytest.mark.parametrize("metric", ["net_sales", "operating_profit"])
def test_the_published_causes_are_told_with_their_own_dates(metric):
    form = {"workflow": "profit_drivers", "metric": metric, "branches": ["R2"]}
    what = "sales" if metric == "net_sales" else "profit"
    answer, _ = ask(f"Why did {what} fall at Al Malqa?", form, change=published)
    assert "names no main driver" not in answer, answer
    assert "orders: 151.3 a day against 186.4 before (-18.8%)" in answer, answer
    assert "2026-12-21 to 2026-12-27" in answer and "2026-11-23 to 2026-12-20" in answer, answer
    assert answer.index("151.3") < answer.index("2026-12-24"), answer  # by rank
    arabic, _ = ask("ليش نزلت المبيعات في الملقا؟", {**form, "metric": "net_sales"}, "ar", change=published)
    assert "151.3 يوميًا مقابل 186.4" in arabic and "2026-12-24" in arabic, arabic


def test_published_causes_in_a_question_about_several_branches():
    form = {"workflow": "profit_drivers", "metric": "net_sales"}
    answer, _ = ask("Why did sales fall this month?", form, change=published)
    line = next(x for x in answer.split("\n") if "Al Malqa" in x and "151.3" in x)
    assert "names no main driver" not in answer and "-19.1%" in line, answer


def test_no_cause_is_said_when_the_document_has_none():
    form = {"workflow": "profit_drivers", "metric": "net_sales", "branches": ["R1"]}
    answer, _ = ask("Why did sales change at Olaya?", form, change=published)
    assert "names no main driver" in answer, answer


# ---------------------------------------------------------------- Q10, Q11: stock
def test_nothing_at_risk_is_not_missing_data():
    form = {"workflow": "inventory", "branches": ["J1"]}
    answer, _ = ask("Is anything about to run out at Tahlia?", form)
    assert "Unknown" not in answer and "Nothing is about to run out at **Tahlia (J1)**" in answer, answer
    answer, _ = ask("في شي بيخلص في التحلية؟", form, "ar")
    assert "غير معروف" not in answer and "Tahlia (J1)" in answer, answer
    none, _ = ask("Is anything about to run out at Corniche?", {**form, "branches": ["D1"]})
    assert "Unknown: no data for stock levels" in none and "Nothing" not in none, none


def test_every_stock_status_has_words_and_over_stock_is_not_running_out(monkeypatch):
    rows = [("R1", "Butter 500g", 0.5, "over_stock"), ("R1", "Fresh milk 1L", 3.0, "stockout_risk"),
            ("R1", "Banana bread", None, "no_count"), ("R2", "Banana bread", None, "no_demand"),
            ("R2", "Fresh milk 1L", 4.0, "reorder_now")]  # fmt: skip
    monkeypatch.setattr(w, "STOCK", rows)
    arabic, _ = ask("وش الأصناف اللي بتخلص؟", {"workflow": "inventory"}, "ar")
    assert not re.search(r"stock|reorder|count|demand|over", arabic), arabic
    english, _ = ask("What is about to run out?", {"workflow": "inventory"})
    assert english.startswith("Closest to running out: Fresh milk 1L at **Olaya (R1)**, 3 days"), english
    assert "_" not in english, english
    monkeypatch.setattr(w, "STOCK", rows[:1])
    only, _ = ask("What is about to run out?", {"workflow": "inventory"})
    assert "Closest to running out" not in only and "Nothing is about to run out" in only, only


# ---------------------------------------------------------------- Q12, Q13
def test_no_change_has_no_sign():
    answer, _ = ask("Waste cost at Al Malqa this month", {"workflow": "waste", "branches": ["R2"]})
    assert "(0%)" in answer and "-0%" not in answer, answer


@pytest.mark.parametrize(
    "message, lang",
    [
        ("What are total net sales for all branches this month?", "en"),
        ("كم إجمالي المبيعات لكل الفروع هذا الشهر؟", "ar"),
    ],
)
def test_a_total_over_the_users_branches_is_summed_by_code(message, lang):
    """Owner's choice, 30 Dec 2026 ("the code sums"), replacing Q13's "the data has no total": the sum of each branch's
    own figure, over the user's branches; one branch asked about is its own figure, with no total line."""
    answer, _ = ask(message, {"workflow": "kpi", "metric": "net_sales"}, lang)
    assert round(sum(sales(b, "this_month") for b in w.NAMES)) in w.numbers(answer), answer
    one, _ = ask(message, OLAYA, lang)
    assert not re.search(r"Total|إجمالي", one) and w.numbers(one) == [sales("R1", "this_month")], one
