"""Graphify PR #3: a forecast screen branch row without a status is never `available`."""

from contracts.results import ForecastAccuracyCard, ForecastScreenScope


def test_forecast_screen_scope_without_a_status_is_not_available() -> None:
    card = ForecastAccuracyCard(status="off", message_key="forecast.accuracy.off")
    row = ForecastScreenScope(scope="branch", branch_id="8", branches_included=[], accuracy=card)
    assert row.status == "not_forecast"
