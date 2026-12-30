"""Graphify PR #3: a small number written as a word with no unit is checked against the evidence unless it is plain
language ("one of them", "the two branches", "three ideas")."""

import pytest

from tests.test_evidence import _two_branches


@pytest.mark.parametrize("text", ["Sales were five.", "Net sales reached seven last month.", "المبيعات كانت خمسه."])
def test_an_unsupported_small_number_word_is_removed(text: str) -> None:
    lang = "ar" if "المبيعات" in text else "en"
    v = _two_branches(text, lang)
    assert v.segments_removed == 1


@pytest.mark.parametrize(
    "text",
    [
        "Two of your branches did well, and one of them led.",
        "Here are three ideas for the weekend.",
        "The two branches did well.",
        "Try one more thing.",
        "It was the best one.",
    ],
)
def test_plain_language_is_kept(text: str) -> None:
    v = _two_branches(text, "en")
    assert v.segments_removed == 0 and v.text
