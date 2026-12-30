"""Graphify PR #3: the texts a manager reads never name our internal systems."""

from connect.i18n import MESSAGES


def test_no_user_text_mentions_dot_net() -> None:
    assert [(k, lang) for k, v in MESSAGES.items() for lang, t in v.items() if ".NET" in t] == []


def test_forecast_over_advice_reads_as_advice_to_the_manager() -> None:
    assert MESSAGES["action.forecast_over"]["en"].endswith("report closures and events.")
