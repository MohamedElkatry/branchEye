"""The final-run loader (eval/holdout_run.py) on SYNTHETIC files only: column names from the header, one date
convention inside the documented period, amounts that parse, and a run that refuses without a frozen key. The
approved holdout itself is never read here."""

from __future__ import annotations

import pandas as pd
import pytest

from eval import holdout as ho
from eval import holdout_run as hr


def test_columns_come_from_the_header_names_and_doubt_stops():
    cols = hr.map_columns(
        ["Date", "Time", "Outlet", "Receipt Number", "Product", "Quantity", "Net Sales", "Total Amount"]
    )
    assert cols == {"date": "Date", "outlet": "Outlet", "net": "Net Sales", "receipt": "Receipt Number"}
    assert hr.map_columns(["Datetime", "Net Sales"])["outlet"] is None  # one outlet: the whole business
    # the holdout's header line (column names only, no value)
    holdout_header = ["Outlet", "Date", "Time", "NetSales", "Tax", "TotalAmount", "ReceiptNumber", "Items",
                      "TotalItem", "PaymentMethod", "UseLoyaltyCard"]  # fmt: skip
    assert hr.map_columns(holdout_header) == {"date": "Date", "outlet": "Outlet", "net": "NetSales",
                                              "receipt": "ReceiptNumber"}  # fmt: skip
    with pytest.raises(hr.FormatDoubt, match="no column"):
        hr.map_columns(["When", "Amount"])


def test_only_one_date_convention_may_fit_the_documented_period():
    day_first = pd.Series(["25/03/2025 10:15", "02/01/2025 09:00", "30/09/2025 21:00"])
    assert hr.parse_dates(day_first).dt.month.tolist() == [3, 1, 9]
    iso = pd.Series(["2025-03-25 10:15:00", "2025-01-02 09:00:00"])
    assert hr.parse_dates(iso).dt.day.tolist() == [25, 2]
    with pytest.raises(hr.FormatDoubt, match="cannot tell"):
        hr.parse_dates(pd.Series(["03/04/2025", "05/06/2025"]))  # 3 Apr or 4 Mar: both inside the period
    with pytest.raises(hr.FormatDoubt, match="cannot tell"):
        hr.parse_dates(pd.Series(["2024-12-31"]))  # outside the documented period


def test_amounts_must_parse():
    assert hr.parse_amounts(pd.Series(["25000", "(30000)", "-5000"])).tolist() == [25000.0, -30000.0, -5000.0]
    for doubtful in (["Rp 30000"], ["n/a"] * 10):  # a currency sign or an unreadable value stops the run
        with pytest.raises(hr.FormatDoubt):
            hr.parse_amounts(pd.Series(doubtful))


def test_a_synthetic_file_loads_into_daily_outlet_totals(tmp_path):
    rows = [("2025-03-01 10:00:00", "A", "r1", "10000"), ("2025-03-01 11:00:00", "A", "r2", "5000"),
            ("2025-03-02 12:00:00", "B", "r3", "7000")]  # fmt: skip
    pd.DataFrame(rows, columns=["Date", "Outlet", "Receipt Number", "Net Sales"]).to_csv(tmp_path / "Transactions.csv",
                                                                                         index=False)  # fmt: skip
    bench = hr.load(tmp_path)
    d = bench.daily.set_index(["branch_id", "date"])
    assert d.loc[("id-A", pd.Timestamp("2025-03-01")), "net_sales"] == 15000.0
    assert d.loc[("id-A", pd.Timestamp("2025-03-01")), "orders"] == 2.0
    assert bench.split.test_start == pd.Timestamp("2025-03-01").date() + pd.Timedelta(days=56).to_pytimedelta()


def test_the_final_run_refuses_outside_its_frozen_conditions(tmp_path, monkeypatch):
    """Never the real external folder here: a test must not be able to use the holdout's single run."""
    import json

    from eval.benchmarks import common

    monkeypatch.setattr(common, "EXTERNAL", tmp_path)  # an empty folder, whatever BE_EXTERNAL_DIR says
    frozen = json.loads(ho.FREEZE.read_text())
    monkeypatch.setattr(ho, "freeze", lambda: {**frozen, "engine_key": None})
    with pytest.raises(ho.HoldoutRefused, match="no engine key"):
        hr.final_run()
    monkeypatch.setattr(ho, "freeze", lambda: frozen)  # the frozen key, but no files in this folder
    with pytest.raises(ho.HoldoutRefused, match="is not in|is not the frozen"):
        hr.final_run()  # and the test configuration (pooled model and bias off, conftest) has another key anyway
    assert not any(tmp_path.rglob("*"))  # nothing was written: the slot is untouched
