"""All engines in one list. The orchestrator works out the run order from their dependencies."""

from __future__ import annotations

from connect.insight_builder import InsightBuilder
from engines.alerts.engine import AlertsEngine
from engines.anomaly.engine import AnomalyEngine
from engines.base import Engine
from engines.forecast.engine import ForecastEngine
from engines.forecast_screen.engine import ForecastScreenEngine
from engines.inventory.engine import InventoryEngine
from engines.labour.engine import LabourEngine
from engines.metrics.engine import MetricsEngine
from engines.patterns.engine import PatternsEngine
from engines.product_performance.engine import ProductPerformanceEngine
from engines.recipe_bom.engine import RecipeBomEngine
from engines.recommendations.engine import RecommendationsEngine
from engines.root_cause.engine import RootCauseEngine
from engines.supplier_prices.engine import SupplierPricesEngine


def all_engines() -> list[Engine]:
    return [
        MetricsEngine(),
        PatternsEngine(),
        ForecastEngine(),
        ForecastScreenEngine(),
        SupplierPricesEngine(),
        ProductPerformanceEngine(),
        AnomalyEngine(),
        RootCauseEngine(),
        InventoryEngine(),
        RecipeBomEngine(),
        LabourEngine(),
        AlertsEngine(),
        InsightBuilder(),
        RecommendationsEngine(),
    ]
