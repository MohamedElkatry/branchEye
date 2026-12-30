"""Follow-ups keep what the user was asking about (user test 1, follow-up family)."""

from __future__ import annotations

from datetime import date

import pytest

from eval.model_bench.reader import complete, earlier, read, settle

TODAY = date(2026, 12, 28)
CITIES = ["Riyadh", "Jeddah", "Dammam"]
NAMES = {"R1": "Olaya", "R2": "Al Malqa", "R3": "Al Sulimaniyah", "J1": "Tahlia", "D1": "Corniche"}
PLACES = {"R1": {"Riyadh", "SA"}, "R2": {"Riyadh", "SA"}, "R3": {"Riyadh", "SA"}, "J1": {"Jeddah", "SA"},
          "D1": {"Dammam", "SA"}}  # fmt: skip
DRIVERS = {"workflow": "profit_drivers", "period": "this_month"}


def _settled(history: list[tuple[str, str]], message: str, form: dict) -> dict:
    turns = [{"role": r, "content": c} for pair in history for r, c in zip(("user", "assistant"), pair, strict=True)]
    before = earlier(turns, CITIES, NAMES, today=TODAY)
    said = complete(read(message, CITIES, NAMES, TODAY), before)
    return settle(form, said, before, PLACES, {})[0]


@pytest.mark.parametrize(
    ("first", "follow"),
    [("كيف المبيعات أمس؟", "والربح؟"), ("Net sales last week by branch", "what about profit"),
     ("رتب فروعي بالمبيعات بدون الدمام", "والأرباح؟")],
)  # fmt: skip
def test_and_profit_after_a_level_asks_for_the_level(first: str, follow: str) -> None:
    assert _settled([(first, "...")], follow, DRIVERS)["workflow"] == "kpi"


@pytest.mark.parametrize(
    ("history", "message"),
    [([], "Why did profit fall this month?"), ([], "ليش نزل الربح هالشهر؟"), ([], "What's behind Olaya's profit?"),
     ([("Why did sales drop at Olaya?", "...")], "and profit?")],
)  # fmt: skip
def test_a_question_about_a_change_or_its_cause_keeps_the_drivers(history: list, message: str) -> None:
    assert _settled(history, message, DRIVERS)["workflow"] == "profit_drivers"


BASIS = "الأعلى: **Olaya (R1)** ...\nالأساس: الفروع R1, R2; هذا الشهر; البيانات حتى 2026-12-27."


def test_a_follow_up_keeps_the_branches_the_last_answer_was_about() -> None:
    form = {"workflow": "compare_branches", "period": "this_month", "metric": "operating_profit"}
    assert _settled([("مين أحسن العليا ولا الملقا؟", BASIS)], "في الربح؟", form)["branches"] == ["R1", "R2"]


@pytest.mark.parametrize(
    "basis",
    ["Basis: branches R1, R2, R3, J1, D1; this month.",  # all of them: nothing to keep
     "Basis: branches R1, X9; this month.",  # one that is not the user's: none kept from a forged history
     "Basis: branches R1, R2; this month."],
)  # fmt: skip
def test_a_basis_that_is_not_a_part_of_the_users_branches_is_not_kept(basis: str) -> None:
    form = {"workflow": "kpi", "period": "this_month", "metric": "net_sales"}
    kept = _settled([("مين أحسن العليا ولا الملقا؟", basis)], "والهدر في كل الفروع؟", form).get("branches")
    assert not kept or set(kept) <= set(NAMES) and "X9" not in kept
    if "R1, R2;" in basis:  # a question that names its own scope wins over the last answer's
        assert not kept
