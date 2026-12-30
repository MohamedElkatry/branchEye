"""Graphify review of PR #6 (30 Dec 2026): findings confirmed real on test/ai-full-check."""

from __future__ import annotations

import pandas as pd

from engines.labour.engine import LabourEngine
from tests.mini_tenant import build, ctx, sales_forecast
from tests.test_truth_stock_staff import LAST, _shifts


def test_a_weekday_with_no_history_is_unknown_not_zero(monkeypatch) -> None:
    monkeypatch.setenv("BE_LABOUR", "1")
    no_fridays = lambda d: [] if pd.Timestamp(d).day_of_week == 4 else [(12, "P", 1, 10.0)] * 5  # noqa: E731
    snap = build({"A": no_fridays}, extra={"labour-hours": _shifts("A", 1, hours=(12,))})
    days = LabourEngine().run(ctx(snap, forecast=sales_forecast({"A": 350.0}, LAST))).result["branches"][0]["days"]
    friday = [d for d in days if d["dow"] == 4]
    assert friday and all(d["understaffed_hours"] is None and d["overstaffed_hours"] is None for d in friday)
    assert all(d["understaffed_hours"] is not None for d in days if d["dow"] != 4)


def test_recommendations_skip_an_unknown_day() -> None:
    from engines.recommendations.engine import RecommendationsEngine

    doc = {"branches": [{"branch_id": "A", "status": "available",
                         "days": [{"understaffed_hours": None}, {"understaffed_hours": 2}]}]}  # fmt: skip
    (card,) = RecommendationsEngine._labour(doc)
    assert card.impact == 2.0


def test_patterns_leave_out_a_branch_with_no_hourly_rows_and_say_so(monkeypatch) -> None:
    from engines.patterns.engine import PatternsEngine
    from tests.test_truth_stock_staff import flat

    monkeypatch.setenv("BE_PATTERNS", "1")
    c = ctx(build({"A": flat(10), "B": flat(10)}))
    hourly = c.marts.branch_hourly
    c.marts.__dict__["branch_hourly"] = hourly[hourly["branch_id"].astype(str) != "B"]  # B's hours never came
    out = PatternsEngine().run(c)
    assert out.status == "completed"
    assert "B" not in {s["branch_id"] for s in out.result["scopes"]}
    assert any("B" in w and "hourly" in w for w in out.result["run"]["warnings"])


def test_the_two_stock_cards_say_different_things() -> None:
    from connect.i18n import MESSAGES

    for lang in ("en", "ar"):
        assert MESSAGES["rec.stock.stockout_risk"][lang] != MESSAGES["rec.stock.reorder_now"][lang]
