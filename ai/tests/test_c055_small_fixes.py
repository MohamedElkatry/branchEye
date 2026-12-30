"""C-055 small fixes: the alert lines default to "not evaluated"; the frozen-fingerprint projection drops the empty
envelope fields only inside a `run` block; the envelope stamp docstring says what it keeps and what it sets."""

from connect import envelope
from engines.weekly_summary.engine import WeeklySummaryEngine
from eval.agent_eval import _without_new_empty_fields


def test_alert_lines_without_a_status_never_say_all_clear() -> None:
    lines = WeeklySummaryEngine()._alert_lines([], {}, "SAR")
    assert [x.kind for x in lines] == ["alerts_unknown"]  # not "no_alerts": nothing says the alerts were checked


def test_empty_envelope_fields_are_dropped_only_inside_a_run_block() -> None:
    data = {"run": {"coverage": None, "inputs": [], "run_id": "r"}, "coverage": None, "rows": [{"inputs": []}]}
    assert _without_new_empty_fields(data) == {"run": {"run_id": "r"}, "coverage": None, "rows": [{"inputs": []}]}


def test_empty_calendar_fields_are_still_dropped_anywhere() -> None:
    assert _without_new_empty_fields({"rows": [{"day_status": None, "date": "d"}]}) == {"rows": [{"date": "d"}]}


def test_stamp_docstring_names_what_it_keeps_and_what_it_sets() -> None:
    doc = envelope.stamp.__doc__ or ""
    assert "keeps" in doc and "overwrites" in doc
