"""All engines in one list. The orchestrator works out the run order from their dependencies."""

from __future__ import annotations

from connect.insight_builder import InsightBuilder
from engines.anomaly.engine import AnomalyEngine
from engines.base import Engine
from engines.forecast.engine import ForecastEngine
from engines.forecast_shadow.engine import engines_when_enabled as shadow_engines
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
        SupplierPricesEngine(),
        ProductPerformanceEngine(),
        AnomalyEngine(),
        RootCauseEngine(),
        InventoryEngine(),
        RecipeBomEngine(),
        LabourEngine(),
        InsightBuilder(),
        RecommendationsEngine(),
        *shadow_engines(),  # Chronos-3 in shadow: only with BE_FORECAST_CHRONOS3_SHADOW=1, after every other engine
    ]
