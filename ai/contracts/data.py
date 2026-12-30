"""Canonical data contracts: what the AI service expects from the .NET /ai/data/* endpoints.

Agree these with the .NET team first. The mock server (mock_dotnet/) serves the CSV dataset in exactly
these shapes, so the AI side can be built before the real endpoints exist.
"""

from __future__ import annotations

from datetime import date, datetime, time
from typing import Literal

from pydantic import Field

from contracts.common import BranchId, Contract


# ---------------------------------------------------------------- core (every POS client has these)
class Branch(Contract):
    branch_id: BranchId
    name: str
    source_id: str | None = None  # the POS that records this branch's sales (see DataSource)
    country: str | None = None  # ISO 3166-1 alpha-2, e.g. "SA", "AE", "EG"
    city: str | None = None
    area: str | None = None
    timezone: str = "UTC"  # business_date and time are local to this timezone
    currency: str = "USD"  # local currency, for display only: money fields arrive in
    # Capabilities.reporting_currency
    opens: time | None = None
    closes: time | None = None
    seats: int | None = None
    monthly_rent: float | None = None


class Product(Contract):
    product_id: str
    name: str
    category: str
    subcategory: str | None = None
    list_price: float
    unit_cost: float | None = None  # used when the client has no BOM/recipe module
    size: str | None = None
    active: bool = True
    master_product_id: str | None = None  # the same product across POS systems ("latte" in Foodics and
    # Square). Empty = the product is its own master.


class SalesLine(Contract):
    line_id: str
    order_id: str
    branch_id: BranchId
    business_date: date
    time: time
    product_id: str
    qty: float
    unit_price: float
    discount: float = 0.0
    net_amount: float


class Order(Contract):
    order_id: str
    branch_id: BranchId
    business_date: date
    time: time
    lines: int
    items: float
    total: float
    channel: str | None = None
    delivery_platform: str | None = None
    payment_method: str | None = None


class Expense(Contract):
    month: str = Field(pattern=r"^\d{4}-\d{2}$")
    branch_id: BranchId
    account_code: str
    account_name: str
    amount: float


class LabourHour(Contract):
    business_date: date
    branch_id: BranchId
    hour: int = Field(ge=0, le=23)
    staff_on_shift: int
    labour_hours: float
    orders_in_hour: int | None = None


# ---------------------------------------------------------------- inventory module
class Item(Contract):
    """An inventory item: an ingredient for F&B, a SKU for retail, a consumable for a salon."""

    item_id: str
    name: str
    category: str
    unit: str
    base_unit_cost: float
    supplier_id: str | None = None
    shelf_life_days: int | None = None
    master_item_id: str | None = None  # the same item across systems; empty = its own master


class Supplier(Contract):
    supplier_id: str
    name: str
    supplies: str | None = None
    delivery_schedule: str | None = None
    lead_time_days: int = 0
    payment_terms: str | None = None


class ItemPrice(Contract):
    item_id: str
    supplier_id: str
    effective_from: date
    unit_cost: float
    note: str | None = None


class Purchase(Contract):
    po_number: str
    order_date: date
    delivery_date: date
    branch_id: BranchId
    supplier_id: str
    item_id: str
    qty: float
    unit: str
    unit_cost: float
    line_total: float
    order_type: str | None = None


class StockCount(Contract):
    count_date: date
    branch_id: BranchId
    item_id: str
    book_qty: float
    counted_qty: float
    unit: str
    variance_qty: float


class WasteRecord(Contract):
    waste_date: date
    branch_id: BranchId
    item_id: str
    qty: float
    unit: str
    reason: str
    cost: float


# ---------------------------------------------------------------- recipe / BOM module (F&B, makers)
class BomLine(Contract):
    product_id: str
    item_id: str
    qty_per_unit: float
    unit: str


# ---------------------------------------------------------------- capabilities
Capability = Literal[
    "sales",
    "orders",
    "expenses",
    "labour_hours",  # core
    "inventory",
    "suppliers",
    "purchases",
    "waste",  # inventory module
    "bom",  # recipe / BOM module
    "budgets",
    "returns",
    "batches",
    "appointments",  # future modules
    "erp_sales",  # C-049: the ERP's daily sales per branch, for the POS vs ERP comparison
    "alert_thresholds",  # C-040: the tenant's alert thresholds (a setting, not a POS source)
]


class DataSource(Contract):
    """One system that feeds a tenant's data: a POS at some branches, an ERP for expenses, an inventory app...

    A tenant can have several (e.g. Foodics in Riyadh and Jeddah, Square in Dubai, Odoo for expenses).
    `capabilities` says what THIS source provides for ITS branches, so a branch whose POS has no waste
    tracking shows waste as unknown, never as zero.
    """

    source_id: str
    kind: Literal["pos", "erp", "inventory", "payroll", "file", "other"] = "pos"
    vendor: str | None = None  # e.g. "foodics", "square", "odoo", "csv"
    name: str | None = None
    branch_ids: list[BranchId]  # branches this source covers
    capabilities: list[Capability]
    last_synced_at: datetime | None = None
    data_until: date | None = None  # last complete business day available from this source


class Capabilities(Contract):
    """Returned by GET /ai/data/capabilities. Engines switch on only when their data exists.

    `available` is the union over all sources. Per-branch availability comes from `sources`; when
    `sources` is empty every branch has everything in `available`.
    """

    tenant_id: str
    industry: str = "general"  # e.g. "food_beverage", "retail", "pharmacy", "salon"
    currency: str = "USD"  # kept for compatibility; same as reporting_currency
    reporting_currency: str | None = None  # ALL money fields are in this currency (.NET converts)
    timezone: str = "UTC"  # the tenant's head-office timezone (branches have their own)
    available: list[Capability]
    sources: list[DataSource] = []
    labour_account_codes: list[str] = []  # expense accounts that count as labour cost
    vocabulary: dict[str, str] = {}  # e.g. {"product": "menu item"} for the agent's wording
    data_origin: str | None = None  # "production" | "demo" | "synthetic" (contract request); None = unknown


class ErpDailySales(Contract):
    """C-049 (proposed): GET /ai/data/erp-daily-sales, one row per branch and business day: the ERP ledger's net sales
    (the same definition as the POS's net sales: after discounts, before tax). Read only when capabilities list
    `erp_sales`; without it the POS vs ERP comparison does not run."""

    branch_id: BranchId
    business_date: date
    net_sales: float
    orders: int | None = None
    source: str | None = None  # the ERP's name, for the screen's label


class AlertThreshold(Contract):
    """C-040 (proposed): GET /ai/data/alert-thresholds, one row per alert type, tenant-wide (branch_id null) or for
    one branch (overrides the tenant row). Read only when capabilities list `alert_thresholds`; else the AI uses its
    documented defaults and every alert says `threshold_source: default`."""

    alert_type: str  # open set: sales_drop, sales_spike, product_decline, food_cost_pct_high, waste_pct_high
    branch_id: BranchId | None = None  # None = every branch of the tenant
    threshold: float  # in the alert's unit: % vs expected for sales and products (signed), % of net sales for costs
    enabled: bool = True  # False switches the alert type off (for the branch, or the tenant)
    updated_at: datetime | None = None


# Which endpoint serves which contract. Used by the client and the mock, so they never drift.
DATASETS: dict[str, type[Contract]] = {
    "branches": Branch,
    "products": Product,
    "sales-lines": SalesLine,
    "orders": Order,
    "expenses": Expense,
    "labour-hours": LabourHour,
    "items": Item,
    "suppliers": Supplier,
    "item-prices": ItemPrice,
    "purchases": Purchase,
    "stock-counts": StockCount,
    "waste": WasteRecord,
    "bom": BomLine,
    "erp-daily-sales": ErpDailySales,  # C-049, proposed
    "alert-thresholds": AlertThreshold,  # C-040, proposed
}


def money_currency(caps: Capabilities) -> str:
    """The currency every money field is in."""
    return caps.reporting_currency or caps.currency


def branch_capabilities(caps: Capabilities, branch_ids: list[str]) -> dict[str, set[str]]:
    """What data each branch actually has. Branches not covered by any source get the tenant-wide set."""
    if not caps.sources:
        return {b: set(caps.available) for b in branch_ids}
    out: dict[str, set[str]] = {b: set() for b in branch_ids}
    covered: set[str] = set()
    for s in caps.sources:
        for b in s.branch_ids:
            out.setdefault(b, set()).update(s.capabilities)
            covered.add(b)
    for b in branch_ids:
        if b not in covered:
            out[b] = set(caps.available)
    return out
