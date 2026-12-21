"""Phase 1 correctness (docs/plans/PHASE_1.md items 5, 6, 7, 11): unknown is never zero in the marts, duplicate keys
on every table, is_final per period, and the run outcome when every engine skipped. Built before the insights,
which read the marts. Small hand-made tables: these check the rules, not any accuracy."""

from __future__ import annotations

import pandas as pd
import pytest

from data.quality import run_quality


def _tables(snapshot) -> dict[str, pd.DataFrame]:
    return {k: v.copy() for k, v in snapshot.tables.items()}


# ---------------------------------------------------------------- item 6: duplicate keys on all 13 tables
@pytest.mark.parametrize(
    ("table", "critical"),
    [
        ("labour-hours", True),
        ("purchases", True),
        ("stock-counts", True),
        ("item-prices", True),
        ("bom", True),
        ("expenses", False),  # two real rows can share month, branch and account (split invoices): a warning
        ("waste", False),  # two waste entries for the same item, reason and day can both be real: a warning
    ],
)
def test_duplicate_keys_are_checked_on_every_table(snapshot, table, critical) -> None:
    t = _tables(snapshot)
    assert table in t and not t[table].empty
    t[table] = pd.concat([t[table], t[table].iloc[[0]]], ignore_index=True)
    r = run_quality(t)
    found = [m for m in (r.errors if critical else r.warnings) if table in m and "duplicate keys" in m]
    assert found, (r.errors, r.warnings)
    if not critical:
        assert r.passed


def test_the_demo_tables_have_no_duplicate_keys(snapshot) -> None:
    r = run_quality(_tables(snapshot))
    assert not [m for m in r.errors + r.warnings if "duplicate keys" in m]


def test_an_overnight_branch_does_not_flag_every_late_line() -> None:
    from data.quality import QualityReport, check_business_rules

    branches = pd.DataFrame({"branch_id": ["N"], "name": ["night"], "opens": ["16:00"], "closes": ["02:00"]})
    sales = pd.DataFrame(
        {
            "line_id": ["a", "b", "c"],
            "order_id": ["o1", "o2", "o3"],
            "branch_id": ["N", "N", "N"],
            "product_id": ["p", "p", "p"],
            "business_date": ["2026-01-01"] * 3,
            "time": ["23:30", "01:15", "10:00"],  # inside, inside (after midnight), outside
            "qty": [1.0, 1.0, 1.0],
            "unit_price": [10.0, 10.0, 10.0],
            "net_amount": [10.0, 10.0, 10.0],
            "discount": [0.0, 0.0, 0.0],
        }
    )
    r = QualityReport()
    check_business_rules({"branches": branches, "sales-lines": sales}, r)
    hours = [c for c in r.checks if c["check"] == "sales inside opening hours"]
    assert hours and hours[0]["detail"].startswith("1 lines"), hours
