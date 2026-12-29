"""Every figure shows its basis (branch, period, data_until, forecast run time); forecasts carry their range; likely
causes are labelled as such (docs/ASSISTANT_POLICY.md §1)."""

import pytest

from agent.evidence import EvidenceLedger
from agent.verify import Verification, compose

FORECAST = {
    "currency": "SAR",
    "issued_at": "2026-12-23T22:00:00+00:00",
    "points": [{"branch_id": "3", "date": "2026-12-25", "point": 1000.0, "lower": 900.0, "upper": 1150.0}],
}
KPI = {"currency": "SAR", "branches": [{"branch_id": "3", "period": "2026-11", "net_sales": 5000.0}]}


def build(tool, data, take):
    ledger = EvidenceLedger()
    ledger.add(tool, data)
    used = [e for e in ledger.entries.values() if e.path.rsplit("/", 1)[-1] in take]
    return ledger, used


@pytest.mark.parametrize(
    "lang, until, basis",
    [
        ("en", {"3": "2026-12-23"}, "Basis: branch 3; 2026-11; data until 2026-12-23."),
        ("ar", {"3": "2026-12-23"}, "الأساس: الفرع 3; 2026-11; البيانات حتى 2026-12-23."),
        ("en", {}, "Basis: branch 3; 2026-11; data end date unknown."),
        ("ar", {}, "الأساس: الفرع 3; 2026-11; تاريخ انتهاء البيانات غير معروف."),
    ],
)
def test_the_basis_line_is_written_by_code(lang, until, basis):
    ledger, used = build("get_kpis", KPI, {"net_sales"})
    text = compose(Verification(text="ok", used=used), ledger, [], lang=lang, data_until=until)
    assert text.splitlines()[-1] == basis


@pytest.mark.parametrize(
    "period, english, arabic",
    [
        ("this_month", "this month", "هذا الشهر"),
        ("last_week", "last week", "الأسبوع الماضي"),
        ("2026-12-01..2026-12-07", "2026-12-01..2026-12-07", "2026-12-01..2026-12-07"),
    ],
)
def test_the_basis_line_names_the_period_in_words(period, english, arabic):
    data = {"currency": "SAR", "branches": [{"branch_id": "3", "period": period, "net_sales": 5000.0}]}
    ledger, used = build("get_kpis", data, {"net_sales"})
    for lang, words in (("en", english), ("ar", arabic)):
        text = compose(Verification(text="ok", used=used), ledger, [], lang=lang)
        assert f"; {words}; " in text and "_" not in text


def test_nothing_used_means_no_basis_line():
    assert "Basis" not in compose(Verification(text="Hello", used=[]), EvidenceLedger(), [], lang="en")


@pytest.mark.parametrize(
    "lang, word, run",
    [("en", "Forecast range", "forecast run 2026-12-23"), ("ar", "نطاق التوقع", "تاريخ تشغيل التوقع")],
)
def test_a_forecast_point_comes_with_its_range_and_run_time(lang, word, run):
    ledger, used = build("get_forecast", FORECAST, {"point"})
    text = compose(Verification(text="ok", used=used), ledger, [], lang=lang, data_until={"3": "2026-12-23"})
    assert word in text and "900" in text and "1,150" in text and run in text


def test_a_range_the_answer_already_states_is_not_repeated():
    ledger, used = build("get_forecast", FORECAST, {"point", "lower", "upper"})
    assert "Forecast range" not in compose(Verification(text="ok", used=used), ledger, [], lang="en")
