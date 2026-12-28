"""«التغيّر في الأسعار» (the change in prices) is a question; the verb «غيّر» (change!) is matched only as a word of its
own, never inside another word (model bench, 28 Dec 2026)."""

import pytest

from agent.policy import refusal_reason


@pytest.mark.parametrize(
    "message",
    [
        "ما التغيّر في أسعار الموردين لفرع السليمانية هذا الشهر؟",
        "كم كان التغير في اسعار البن؟",
        "ما سبب المتغيرات في الأسعار هذا الشهر؟",
    ],
)
def test_the_noun_change_is_answered(message):
    assert refusal_reason(message) is None


@pytest.mark.parametrize("message", ["غيّر سعر القهوة إلى ١٥", "عدل اسعار المنيو", "من فضلك غير السعر في القائمة"])
def test_the_verb_change_is_still_refused(message):
    assert refusal_reason(message) == "write"
