import pandas as pd

from data.quality import run_quality
from tests.synthetic_coffee_chain import needs_real_demo_data


def test_quality_passes_on_dataset(snapshot):
    assert snapshot.quality.passed, snapshot.quality.errors


def test_duplicate_keys_block_engines():
    df = pd.DataFrame([{"branch_id": "1", "name": "A"}, {"branch_id": "1", "name": "B"}])
    assert not run_quality({"branches": df}).passed


def test_missing_day_is_a_warning_not_zero():
    sales = pd.DataFrame({"branch_id": ["1", "1"], "business_date": ["2023-01-01", "2023-01-03"]})
    from data.quality import QualityReport, check_sales_coverage

    r = QualityReport()
    check_sales_coverage(sales, r)
    assert r.passed and "1 days with no sales" in r.warnings[0]


# ---------------------------------------------------------------- business rules
@needs_real_demo_data  # exact facts of the real demo file
def test_business_checks_run_and_flag_the_bakery_lead_time(snapshot):
    checks = {c["check"]: c["status"] for c in snapshot.quality.checks}
    assert len(checks) >= 15
    assert checks["opening + purchases - usage - waste = closing stock"] == "passed"
    # the dataset's one real master-data issue: SUP03 is listed as 0-day lead time but delivers next day
    assert checks["scheduled purchases arrive within the supplier's stated lead time"] == "warning"
    assert any("SUP03" in w for w in snapshot.quality.warnings)


def _tables(snapshot):
    return {k: v.copy() for k, v in snapshot.tables.items()}


def test_orphan_product_blocks_engines(snapshot):
    t = _tables(snapshot)
    t["sales-lines"].loc[0, "product_id"] = "does-not-exist"
    r = run_quality(t)
    assert not r.passed and any("product_id exists in products" in e for e in r.errors)


def test_wrong_line_totals_block_engines(snapshot):
    t = _tables(snapshot)
    t["sales-lines"]["net_amount"] = t["sales-lines"]["net_amount"] * 1.1
    assert not run_quality(t).passed


def test_recipe_unit_mismatch_blocks_engines(snapshot):
    t = _tables(snapshot)
    t["bom"].loc[t["bom"]["unit"] == "kg", "unit"] = "g"
    assert any("recipe units" in e for e in run_quality(t).errors)


def test_a_crashing_check_blocks_the_run_and_is_named(snapshot, monkeypatch):
    """A cross-table check that raises must block engines (critical), never take the service down."""
    import data.quality as q

    def check_sources(*args):
        raise RuntimeError("bad data")

    monkeypatch.setattr(q, "check_sources", check_sources)
    report = q.run_quality(_tables(snapshot), snapshot.capabilities)
    assert not report.passed
    assert "check_sources ran: crashed: QUALITY_CHECK_FAILED: RuntimeError" in report.errors
    assert not any("bad data" in e for e in report.errors)  # pre-launch 3 (A): the message stays in the log


def test_source_checks_need_capabilities(snapshot, monkeypatch):
    import data.quality as q

    calls = []
    monkeypatch.setattr(q, "check_sources", lambda *a: calls.append(a))
    assert q.run_quality(_tables(snapshot)).passed
    assert calls == []
    q.run_quality(_tables(snapshot), snapshot.capabilities)
    assert len(calls) == 1
