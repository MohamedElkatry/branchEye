"""A user's own branch id that is a code (R2, BR-12) is a name, not a measure: the answer may say which of the user's
branches a result did not cover (model bench, 28 Dec 2026: "R2 and R3 are not covered" was removed when only R1 came
back). Numbers next to it are still checked."""

import pytest

from agent.evidence import EvidenceLedger
from agent.verify import verify

SCOPE = ["R1", "R2", "R3", "BR-12"]


def _partial(text: str, lang: str = "en"):
    ledger = EvidenceLedger()
    ledger.add("get_supplier_prices", {"currency": "SAR", "items": [{"branch_id": "R1", "unit_cost": 61.5}]})
    return verify(text, ledger, lang=lang, question="supplier prices?", args=[], branch_ids=SCOPE)


@pytest.mark.parametrize(
    "text, lang",
    [
        ("The result covers R1 only; R2 and R3 are not covered.", "en"),
        ("Branch BR-12 is missing from this result.", "en"),
        ("الفروع R2 وR3 غير مغطاة في هذه البيانات.", "ar"),
    ],
)
def test_the_users_own_branch_codes_are_kept(text: str, lang: str) -> None:
    v = _partial(text, lang)
    assert v.segments_removed == 0 and "R" in v.text


def test_a_number_beside_a_branch_code_is_still_checked() -> None:
    v = _partial("R2 sold 99,999 SAR this month.")
    assert v.segments_removed == 1


def test_a_code_outside_the_users_scope_is_not_a_name() -> None:
    v = _partial("R9 is missing.")
    assert v.segments_removed == 1


def test_a_branch_id_that_starts_with_a_digit_is_not_made_a_name() -> None:
    ledger = EvidenceLedger()
    ledger.add("get_kpis", {"currency": "SAR", "branches": [{"branch_id": "7", "net_sales": 100.0}]})
    v = verify("Sales were 5K.", ledger, lang="en", question="sales?", args=[], branch_ids=["5K"])
    assert v.segments_removed == 1  # "5K" reads as an amount: the scope alone never vouches for it
