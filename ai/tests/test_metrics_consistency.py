"""Phase 1 gate: the Metrics engine must reproduce consistency_check.csv for all 18 branch-months."""

import pandas as pd
import pytest

from connect.orchestrator import Orchestrator
from engines.metrics.engine import MetricsEngine
from scripts.run_metrics import CHECK


@pytest.fixture(scope="module")
def monthly(snapshot):
    report = Orchestrator([MetricsEngine()]).run(snapshot)
    assert report.status["metrics"] == "completed", report.warnings
    m = report.outputs["metrics"].data["month"].copy()
    m.index = m.index.set_names(["store_id", "month"])
    return m


@pytest.fixture(scope="module")
def ref():
    return pd.read_csv(CHECK, dtype={"store_id": str}).set_index(["store_id", "month"])


@pytest.mark.parametrize(
    "ref_col,our_col,tol",
    [
        ("revenue", "net_sales", 0.01),
        ("cogs_recipe", "cogs", 0.01),
        ("waste", "waste_cost", 0.01),
        ("opex", "opex", 0.01),
        ("labour", "labour_cost", 0.01),
        ("profit", "operating_profit", 0.51),  # reference is rounded to whole dollars
        ("margin_pct", "operating_margin_pct", 0.051),  # reference is rounded to 0.1
        ("labour_pct", "labour_pct", 0.051),
    ],
)
def test_matches_reference(monthly, ref, ref_col, our_col, tol):
    assert len(ref) == 18
    diff = (monthly[our_col].reindex(ref.index) - ref[ref_col]).abs()
    assert diff.max() <= tol, diff.sort_values().tail(3)


def test_cost_of_sales_pct_matches_food_cost(monthly, ref):
    diff = (monthly["cost_of_sales_pct"].reindex(ref.index) - ref["food_cost_pct"]).abs()
    assert diff.max() <= 0.051


def test_no_bom_falls_back_to_product_cost(snapshot):
    """Industry-agnostic: a client without the BOM module still gets COGS from product.unit_cost."""
    import copy

    snap = copy.copy(snapshot)
    snap.capabilities = snapshot.capabilities.model_copy(
        update={"available": [c for c in snapshot.capabilities.available if c != "bom"]}
    )
    report = Orchestrator([MetricsEngine()]).run(snap)
    m = report.outputs["metrics"].data["month"]
    assert (m["cogs"] > 0).all()
