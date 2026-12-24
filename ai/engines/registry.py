"""All engines in one list. The orchestrator works out the run order from their dependencies."""

from __future__ import annotations

from connect.insight_builder import InsightBuilder
from engines.action_plans.engine import ActionPlanEngine
from engines.alerts.engine import AlertsEngine
from engines.anomaly.engine import AnomalyEngine
from engines.base import Engine
from engines.forecast.engine import ForecastEngine
from engines.forecast_screen.engine import ForecastScreenEngine
from engines.inventory.engine import InventoryEngine
from engines.labour.engine import LabourEngine
from engines.menu_engineering.engine import MenuEngineeringEngine
from engines.metrics.engine import MetricsEngine
from engines.patterns.engine import PatternsEngine
from engines.product_performance.engine import ProductPerformanceEngine
from engines.recipe_bom.engine import RecipeBomEngine
from engines.recommendations.engine import RecommendationsEngine
from engines.root_cause.engine import RootCauseEngine
from engines.supplier_prices.engine import SupplierPricesEngine
from engines.weekly_summary.engine import WeeklySummaryEngine


def all_engines() -> list[Engine]:
    return [
        MetricsEngine(),
        PatternsEngine(),
        ForecastEngine(),
        ForecastScreenEngine(),
        SupplierPricesEngine(),
        ProductPerformanceEngine(),
        MenuEngineeringEngine(),
        AnomalyEngine(),
        RootCauseEngine(),
        ActionPlanEngine(),
        InventoryEngine(),
        RecipeBomEngine(),
        LabourEngine(),
        AlertsEngine(),
        WeeklySummaryEngine(),
        InsightBuilder(),
        RecommendationsEngine(),
    ]
