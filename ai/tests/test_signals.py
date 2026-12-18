"""Signal ids are deterministic (no duplicates on re-runs) and insight rules only join related signals."""

from datetime import date

from connect.insight_builder import rule_cost_rise_from_price_change
from connect.orchestrator import Orchestrator
from connect.signal_store import SignalStore
from contracts.common import Period, Scope
from contracts.signals import Signal
from engines.registry import all_engines


def sig(type_, branch=None, start="2023-03-01", end="2023-03-31", snapshot="s1", **kw):
    return Signal(
        type=type_,
        engine="test",
        engine_version="0",
        tenant_id="t",
        input_snapshot_id=snapshot,
        scope=Scope(branch_id=branch, **kw.pop("scope", {})),
        period=Period(start=date.fromisoformat(start), end=date.fromisoformat(end)),
        **kw,
    )


def test_same_signal_gets_same_id():
    assert sig("waste_spike", "8").signal_id == sig("waste_spike", "8").signal_id
    assert sig("waste_spike", "8").signal_id != sig("waste_spike", "3").signal_id


def test_rerun_replaces_instead_of_duplicating():
    store = SignalStore()
    store.add([sig("waste_spike", "8", observed=100.0)])
    store.add([sig("waste_spike", "8", observed=120.0, snapshot="s2")])  # next night, new data
    rows = store.query("t")
    assert len(rows) == 1 and rows[0].observed == 120.0 and rows[0].input_snapshot_id == "s2"


def price(item, start, branch=None, up=True):
    return sig(
        "item_price_change", branch, start, start, observed=1.08 if up else 0.95, expected=1.0, scope={"item_id": item}
    )


def rise(branch="3", drivers=None):
    return sig(
        "cost_of_sales_spike",
        branch,
        observed=7300.0,
        expected=6900.0,
        details={"driver_items": drivers} if drivers is not None else {},
    )


def test_cost_rise_links_only_driver_items_in_time_and_branch():
    signals = [
        rise(drivers=["ML01"]),
        price("ML01", "2023-03-01"),  # milk: the real cause
        price("BN03", "2023-02-15"),  # Jamaica beans: not a driver
        price("ML01", "2022-10-01"),  # too old (> 90 days before)
        price("ML01", "2023-03-01", branch="8"),  # another branch's price
        price("BN04", "2023-03-01", up=False),
    ]  # a price DROP never explains a rise
    (insight,) = rule_cost_rise_from_price_change(signals)
    assert insight.params["items"] == ["ML01"] and len(insight.signal_ids) == 2
    assert insight.confidence == 1.0


def test_cost_rise_without_drivers_is_low_confidence():
    (insight,) = rule_cost_rise_from_price_change([rise(), price("ML01", "2023-03-01")])
    assert insight.confidence == 0.5


def test_cost_rise_with_no_price_drivers_blames_no_price():
    # root cause found the rise came from waste, not prices: a bakery price rise in the window must not be linked
    assert rule_cost_rise_from_price_change([rise(drivers=[]), price("ML01", "2023-03-01")]) == []


def test_recipe_bom_runs_after_supplier_prices():
    order = Orchestrator(all_engines()).plan()
    assert order.index("supplier_prices") < order.index("recipe_bom")


def test_signal_id_digest_never_changes():
    """Signal ids are stored by .NET; the digest (SHA-1, not a security use) must stay byte-for-byte the same."""
    from contracts.signals import _digest

    assert _digest({"kind": "waste_spike", "branch_id": "8", "period": "2023-06-01"}) == "2cf3662d6cfe664e"
