"""Results of the five engines that were planned and are now built, all OFF by default (C-067 to C-071, proposed):
patterns, inventory, recipe_bom, labour, recommendations. Same envelope as every result (`run`, C-055); every status is
an open set (`x-known-values`), so a later value is not a break. Numbers are AI working numbers, never official metrics
(.NET owns those); an unknown value is null, never zero (rule 6).

What each one needs from .NET is in `docs/dotnet/DOTNET_INTEGRATION.md` ("Data the planned engines need") and in the
C-067 to C-071 entries of CONTRACTS_CHANGELOG.md."""

from __future__ import annotations

from typing import Annotated, Any, Final

from pydantic import Field

from contracts.common import Contract, Period
from contracts.results import Day, EngineRun, ScreenScope, _open

# ---------------------------------------------------------------- C-067: patterns
PATTERNS_CONTRACT_VERSION: Final = "patterns.v1"
PATTERNS_STATUSES = ("available", "not_enough_data")
DAY_PARTS = ("morning", "midday", "afternoon", "evening", "late")  # hours <11, 11-14, 15-17, 18-21, 22-5
PatternsContractVersion = Annotated[str, *_open((PATTERNS_CONTRACT_VERSION,), "patterns contract version")]
PatternsStatus = Annotated[str, *_open(PATTERNS_STATUSES, "patterns status")]
DayPart = Annotated[str, *_open(DAY_PARTS, "day part")]


class WeekdayPattern(Contract):
    dow: int = Field(ge=0, le=6)  # Monday = 0
    days: int = Field(ge=0)  # trading days of that weekday in the window
    net_sales_per_day: float
    orders_per_day: float
    index_pct: float  # net sales per day as % of the average trading day (100 = average)


class DayPartShare(Contract):
    part: DayPart
    share_pct: float  # % of the window's net sales sold in those hours


class MixShare(Contract):
    key: str  # a channel name, or a product id
    share_pct: float  # % of the window's net sales (channels: of orders' totals)


class OccasionPattern(Contract):
    """How the branch's own past days of an occasion sold against its normal days of the same weekday, for any year
    (the calendar tables; no date in code). A reading of the past, not a forecast."""

    occasion: str  # ramadan | last_10_nights | eid_al_fitr | eid_al_adha (open set)
    days: int  # past days of the occasion that had final sales
    vs_normal_pct: float  # average of (net sales / the normal level of that weekday), minus 100


class PatternsScope(Contract):
    scope: ScreenScope
    branch_id: str | None = None
    status: PatternsStatus
    period: Period
    trading_days: int = Field(ge=0)
    strongest_dow: int | None = Field(default=None, ge=0, le=6)
    weakest_dow: int | None = Field(default=None, ge=0, le=6)
    weekdays: list[WeekdayPattern] = []
    day_parts: list[DayPartShare] = []
    channels: list[MixShare] = []  # [] when .NET sent no channel
    top_products: list[MixShare] = []  # the three best sellers by net sales
    top_products_share_pct: float | None = None  # their combined share: how concentrated the menu is
    occasions: list[OccasionPattern] = []


class PatternsResult(Contract):
    """POST /ai/results/patterns (C-067). Weekday, day-part, channel and product-mix patterns per branch and for the
    network over the last `window_days` final days. Replace the previous document."""

    contract_version: PatternsContractVersion = PATTERNS_CONTRACT_VERSION
    run: EngineRun
    window_days: int
    scopes: list[PatternsScope]
    metric_source: str = "ai_working"
    data_origin: str = "unknown"


# ---------------------------------------------------------------- C-068: inventory
INVENTORY_CONTRACT_VERSION: Final = "inventory.v1"
STOCK_STATUSES = ("ok", "reorder_now", "stockout_risk", "over_stock", "no_demand", "no_count")
InventoryContractVersion = Annotated[str, *_open((INVENTORY_CONTRACT_VERSION,), "inventory contract version")]
StockStatus = Annotated[str, *_open(STOCK_STATUSES, "stock status")]


class StockPosition(Contract):
    """One item at one branch. `reorder_now`: on hand plus on order is at or below the reorder point; `stockout_risk`:
    it will not cover the lead time; `over_stock`: more than the shelf life can sell; `no_count`: no stock count, or
    its use since the count is unknown (nothing is invented; `text_key` says why); `no_demand`: in a recipe but not used
    in the window. Days of sales missing since the count are in `params.missing_days`."""

    branch_id: str
    item_id: str
    name: str | None = None
    unit: str | None = None
    status: StockStatus
    on_hand: float | None = None  # the last count, less usage since it
    on_order: float | None = 0.0  # ordered, not yet delivered on the snapshot's last day; None = unknown (no purchases
    # table, params.on_order_unknown). safety_stock None with params.safety_stock_unknown: no usage history (P2-6)
    daily_demand: float | None = None
    days_of_cover: float | None = None  # on hand / daily demand
    lead_time_days: int | None = None
    safety_stock: float | None = None
    reorder_point: float | None = None
    suggested_qty: float | None = None  # 0 when nothing is needed; capped by the shelf life
    shelf_life_days: int | None = None
    demand_basis: str = "recent_usage"  # recent_usage | forecast (the recipe_bom item demand)
    text_key: str
    params: dict[str, Any] = {}


class InventoryResult(Contract):
    """POST /ai/results/inventory (C-068). A suggestion list: nothing is ordered by the AI (a purchase request is a
    draft a person confirms in .NET)."""

    contract_version: InventoryContractVersion = INVENTORY_CONTRACT_VERSION
    run: EngineRun
    window_days: int
    items: list[StockPosition]
    counts_by_status: dict[str, int] = {}
    data_origin: str = "unknown"


# ---------------------------------------------------------------- C-069: recipe_bom
RECIPE_BOM_CONTRACT_VERSION: Final = "recipe_bom.v1"
ITEM_RISK_STATUSES = ("ok", "waste_risk", "no_shelf_life")
RecipeBomContractVersion = Annotated[str, *_open((RECIPE_BOM_CONTRACT_VERSION,), "recipe bom contract version")]
ItemRiskStatus = Annotated[str, *_open(ITEM_RISK_STATUSES, "item risk status")]


class ItemDemand(Contract):
    """Expected use of one ingredient over the forecast horizon, from the net-sales forecast and the branch's own
    usage per unit of sales over the window (`basis`: sales_intensity). An estimate, not a promise."""

    branch_id: str
    item_id: str
    unit: str | None = None
    horizon_days: int
    expected_qty: float
    per_day: float
    recent_per_day: float  # the same item's average use per day over the window, for comparison
    unit_cost: float | None = None
    expected_cost: float | None = None  # null when the price is unknown
    basis: str = "sales_intensity"
    status: ItemRiskStatus = "ok"
    waste_risk_qty: float | None = None  # supply on hand and received that the shelf life will not let it sell
    text_key: str = "recipe_bom.item"
    params: dict[str, Any] = {}


class RecipeBomResult(Contract):
    """POST /ai/results/item-demand (C-069). Item (ingredient) demand per branch from the forecast, and a waste risk for
    short shelf-life items. The inventory engine reads it in process."""

    contract_version: RecipeBomContractVersion = RECIPE_BOM_CONTRACT_VERSION
    run: EngineRun
    horizon_days: int
    items: list[ItemDemand]
    products_without_recipe_pct: float | None = None  # % of window net sales from products with no BOM line (unknown)
    data_origin: str = "unknown"


# ---------------------------------------------------------------- C-070: labour
LABOUR_CONTRACT_VERSION: Final = "labour.v1"
LABOUR_STATUSES = ("available", "no_labour_data", "no_forecast")
LabourContractVersion = Annotated[str, *_open((LABOUR_CONTRACT_VERSION,), "labour contract version")]
LabourStatus = Annotated[str, *_open(LABOUR_STATUSES, "labour status")]


class StaffHour(Contract):
    hour: int = Field(ge=0, le=23)
    expected_orders: float
    staff_needed: int
    staff_typical: float | None = None  # the branch's usual staff at that weekday-hour; null when none was recorded
    gap: float | None = None  # typical - needed: below 0 = understaffed, above 0 = overstaffed


class StaffDay(Contract):
    date: Day
    dow: int = Field(ge=0, le=6)
    expected_orders: float
    understaffed_hours: int | None = 0  # None: no history for this weekday, so the hours cannot be judged
    overstaffed_hours: int | None = 0
    peak_hour: int | None = Field(default=None, ge=0, le=23)
    hours: list[StaffHour] = []


class LabourBranch(Contract):
    branch_id: str
    status: LabourStatus
    orders_per_staff_hour: float | None = None  # the branch's productivity target (75th percentile)
    labour_days: int = 0
    # orders_forecast: the forecast's orders target; sales_over_aov: net-sales forecast / recent order value
    orders_basis: str | None = None
    days: list[StaffDay] = []


class LabourResult(Contract):
    """POST /ai/results/labour (C-070). Staff needed per hour for the forecast days against the usual staffing.
    A suggestion, never a roster. Needs the labour-hours table (`labour_hours` capability) and the orders forecast."""

    contract_version: LabourContractVersion = LABOUR_CONTRACT_VERSION
    run: EngineRun
    horizon_days: int
    branches: list[LabourBranch]
    data_origin: str = "unknown"


# ---------------------------------------------------------------- C-071: recommendations
RECOMMENDATIONS_CONTRACT_VERSION: Final = "recommendations.v1"
RecommendationsContractVersion = Annotated[
    str, *_open((RECOMMENDATIONS_CONTRACT_VERSION,), "recommendations contract version")
]


class Recommendation(Contract):
    """One ranked action card. The numbers are copied from the engine result it came from (`source`), never made up or
    retyped; `impact` is that result's own estimate and is null when it has none."""

    recommendation_id: str
    rank: int = Field(ge=1)
    kind: str  # staffing | stock | menu | alert | forecast (open set)
    branch_id: str | None = None
    source: str  # the engine that produced the number
    source_ref: str | None = None  # the alert id, item id, product id ... it came from
    impact: float | None = None
    impact_unit: str | None = None  # money | count | pct
    confidence: float = Field(ge=0, le=1)
    score: float  # size of the impact (a loss is negative) x confidence, the ranking key; 0 when it is unknown
    title_key: str
    text_key: str
    params: dict[str, Any] = {}
    assumptions: list[str] = []
    label: str = "suggested"  # a draft; nothing is done by the AI


class RecommendationsResult(Contract):
    """POST /ai/results/recommendations (C-071). Ranked action cards built from the other engines' results of this run
    (alerts, inventory, labour, menu engineering), deduplicated by (kind, branch, source_ref)."""

    contract_version: RecommendationsContractVersion = RECOMMENDATIONS_CONTRACT_VERSION
    run: EngineRun
    items: list[Recommendation]
    sources_used: list[str] = []
    sources_missing: list[str] = []
    data_origin: str = "unknown"
