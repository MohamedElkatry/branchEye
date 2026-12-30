"""Export the .NET <-> AI contracts from the Pydantic models, so the hand-off docs never drift from the code.

    python -m scripts.export_contracts

Writes:
  docs/dotnet/contracts.schema.json   JSON Schema of every contract (.NET can generate C# DTOs from it)
  docs/dotnet/DATA_CONTRACTS.md       field-by-field reference tables
Re-run after any change in contracts/ and send both files to the .NET team.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from contracts.common import SCHEMA_VERSION, Period, Scope
from contracts.data import DATASETS, Capabilities, DataSource
from contracts.results import (
    Alert,
    AlertProvenance,
    AlertsResult,
    AlertsSummary,
    ActionCheck,
    ActionPlansResult,
    AlertActionPlan,
    AlertRootCause,
    Driver,
    EngineRun,
    Evidence,
    ForecastAccuracyCard,
    ForecastScreenDay,
    ForecastScreenResult,
    ForecastScreenScope,
    MenuEngineeringResult,
    MenuItem,
    MenuScope,
    PlanAction,
    OccasionPlansResult,
    OccasionPlan,
    OccasionForecast,
    OccasionLastTime,
    OccasionHint,
    PeakHoursResult,
    PeakHoursScope,
    HeatCell,
    HourBar,
    StaffingSuggestion,
    SupplierPricesResult,
    SupplierPriceSummary,
    ItemPriceComparison,
    SupplierOption,
    PricePoint,
    ReconciliationResult,
    ReconScope,
    ReconDay,
    ReconHypothesis,
    PriceElasticityResult,
    ElasticitySummary,
    ElasticityItem,
    PriceSuggestion,
    StrategicAssessmentResult,
    AssessmentScope,
    AssessmentSection,
    SummaryLine,
    SummaryScope,
    SummarySource,
    WeeklySummaryResult,
    PlanningNote,
    RootCausesResult,
    ForecastAccuracyResult,
    ForecastAccuracyRow,
    ForecastBacktest,
    ForecastBranch,
    ForecastDataChecks,
    ForecastDayCounts,
    ForecastDriftAlert,
    ForecastHorizonQuantile,
    ForecastHorizonScore,
    ForecastIntervals,
    ForecastPoint,
    ForecastProvenance,
    ForecastResult,
    ForecastSelection,
    ForecastSelectionCandidate,
    ForecastSource,
    MetricRow,
    MetricsResult,
)
from contracts.planned_results import (
    PatternsResult,
    PatternsScope,
    WeekdayPattern,
    DayPartShare,
    MixShare,
    OccasionPattern,
    InventoryResult,
    StockPosition,
    RecipeBomResult,
    ItemDemand,
    LabourResult,
    LabourBranch,
    StaffDay,
    StaffHour,
    RecommendationsResult,
    Recommendation,
)
from contracts.signals import Insight, InsightsResult, Signal
from contracts.tools import (
    ChatProgress,
    ChatRequest,
    ChatResponse,
    ChatResponseDetails,
    EvidenceItem,
    PageContext,
    ProposedAction,
    ToolCall,
    ToolResult,
    UserContext,
)
from data.snapshot import DATASET_CAPABILITY

OUT = Path(__file__).resolve().parent.parent / "docs" / "dotnet"

EXTRA: dict[str, type[BaseModel]] = {
    "Capabilities": Capabilities,
    "DataSource": DataSource,
    "Period": Period,
    "Scope": Scope,
    "EngineRun": EngineRun,
    "MetricRow": MetricRow,
    "MetricsResult": MetricsResult,
    "ForecastResult": ForecastResult,
    "ForecastBranch": ForecastBranch,
    "ForecastDataChecks": ForecastDataChecks,
    "ForecastPoint": ForecastPoint,
    "ForecastProvenance": ForecastProvenance,
    "ForecastSource": ForecastSource,
    "ForecastDayCounts": ForecastDayCounts,
    "ForecastBacktest": ForecastBacktest,
    "ForecastHorizonScore": ForecastHorizonScore,
    "ForecastAccuracyResult": ForecastAccuracyResult,
    "ForecastAccuracyRow": ForecastAccuracyRow,
    "ForecastDriftAlert": ForecastDriftAlert,
    "AlertsResult": AlertsResult,
    "Alert": Alert,
    "AlertProvenance": AlertProvenance,
    "AlertsSummary": AlertsSummary,
    "ForecastScreenResult": ForecastScreenResult,
    "ForecastScreenScope": ForecastScreenScope,
    "ForecastScreenDay": ForecastScreenDay,
    "ForecastAccuracyCard": ForecastAccuracyCard,
    "PlanningNote": PlanningNote,
    "RootCausesResult": RootCausesResult,
    "AlertRootCause": AlertRootCause,
    "Driver": Driver,
    "ActionPlansResult": ActionPlansResult,
    "AlertActionPlan": AlertActionPlan,
    "PlanAction": PlanAction,
    "OccasionPlansResult": OccasionPlansResult,
    "OccasionPlan": OccasionPlan,
    "OccasionForecast": OccasionForecast,
    "OccasionLastTime": OccasionLastTime,
    "OccasionHint": OccasionHint,
    "PeakHoursResult": PeakHoursResult,
    "PeakHoursScope": PeakHoursScope,
    "HeatCell": HeatCell,
    "HourBar": HourBar,
    "StaffingSuggestion": StaffingSuggestion,
    "SupplierPricesResult": SupplierPricesResult,
    "SupplierPriceSummary": SupplierPriceSummary,
    "ItemPriceComparison": ItemPriceComparison,
    "SupplierOption": SupplierOption,
    "PricePoint": PricePoint,
    "PatternsResult": PatternsResult,
    "PatternsScope": PatternsScope,
    "WeekdayPattern": WeekdayPattern,
    "DayPartShare": DayPartShare,
    "MixShare": MixShare,
    "OccasionPattern": OccasionPattern,
    "InventoryResult": InventoryResult,
    "StockPosition": StockPosition,
    "RecipeBomResult": RecipeBomResult,
    "ItemDemand": ItemDemand,
    "LabourResult": LabourResult,
    "LabourBranch": LabourBranch,
    "StaffDay": StaffDay,
    "StaffHour": StaffHour,
    "RecommendationsResult": RecommendationsResult,
    "Recommendation": Recommendation,
    "ReconciliationResult": ReconciliationResult,
    "ReconScope": ReconScope,
    "ReconDay": ReconDay,
    "ReconHypothesis": ReconHypothesis,
    "PriceElasticityResult": PriceElasticityResult,
    "ElasticitySummary": ElasticitySummary,
    "ElasticityItem": ElasticityItem,
    "PriceSuggestion": PriceSuggestion,
    "StrategicAssessmentResult": StrategicAssessmentResult,
    "AssessmentScope": AssessmentScope,
    "AssessmentSection": AssessmentSection,
    "WeeklySummaryResult": WeeklySummaryResult,
    "SummaryScope": SummaryScope,
    "SummaryLine": SummaryLine,
    "SummarySource": SummarySource,
    "MenuEngineeringResult": MenuEngineeringResult,
    "MenuScope": MenuScope,
    "MenuItem": MenuItem,
    "ActionCheck": ActionCheck,
    "Evidence": Evidence,
    "Signal": Signal,
    "Insight": Insight,
    "InsightsResult": InsightsResult,
    "UserContext": UserContext,
    "PageContext": PageContext,
    "ChatRequest": ChatRequest,
    "ChatResponse": ChatResponse,
    "ChatResponseDetails": ChatResponseDetails,  # proposed: C-031
    "EvidenceItem": EvidenceItem,
    "ProposedAction": ProposedAction,
    "ChatProgress": ChatProgress,  # proposed: C-036
    "ToolCall": ToolCall,
    "ToolResult": ToolResult,
}


def _type(info: dict[str, Any]) -> str:
    if "anyOf" in info:
        return " \\| ".join(_type(x) for x in info["anyOf"])
    if "$ref" in info:
        return info["$ref"].split("/")[-1]
    if "x-known-values" in info:  # open set: a string, new values may be added (see contracts/results.py)
        return "string, open set: " + " \\| ".join(f"`{v}`" for v in info["x-known-values"])
    if "enum" in info:
        return " \\| ".join(f"`{v}`" for v in info["enum"])
    t = str(info.get("type", "any"))
    if t == "array":
        return f"list[{_type(info.get('items', {}))}]"
    fmt = str(info.get("format", ""))
    plain = {
        "string": "string",
        "number": "decimal",
        "integer": "int",
        "boolean": "bool",
        "object": "object",
        "null": "null",
    }.get(t, t)
    return {"date": "date (YYYY-MM-DD)", "time": "time (HH:MM:SS)", "date-time": "datetime (ISO 8601, UTC)"}.get(
        fmt, plain
    )


def table(model: type[BaseModel]) -> list[str]:
    schema = model.model_json_schema()
    required = set(schema.get("required", []))
    rows = ["| Field | Type | Required | Notes |", "|---|---|---|---|"]
    for name, info in schema["properties"].items():
        note = []
        if "pattern" in info:
            note.append(f"pattern `{info['pattern']}`")
        if "minimum" in info or "maximum" in info:
            note.append(f"range {info.get('minimum', '')}..{info.get('maximum', '')}")
        if "default" in info and name not in required:
            note.append(f"default `{json.dumps(info['default'])}`")
        rows.append(f"| `{name}` | {_type(info)} | {'yes' if name in required else 'no'} | {'; '.join(note)} |")
    return rows


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    defs: dict[str, Any] = {}
    for name, model in {**{f"dataset:{k}": v for k, v in DATASETS.items()}, **EXTRA}.items():
        defs[name] = model.model_json_schema()
    (OUT / "contracts.schema.json").write_text(
        json.dumps({"schema_version": SCHEMA_VERSION, "contracts": defs}, indent=2, default=str)
    )

    md = [
        f"# Branch Eye: data contracts reference (schema {SCHEMA_VERSION})",
        "",
        "Generated by `python -m scripts.export_contracts` from `contracts/*.py`. **Do not edit by hand.**",
        "Machine-readable version: `contracts.schema.json`.",
        "",
        "Rules for every dataset: IDs are **strings**; dates `YYYY-MM-DD` in the branch's local business day; "
        "times `HH:MM:SS` local; money is a decimal in the tenant currency (no symbols); "
        "**unknown fields are rejected** (`extra=forbid`) so any change must be agreed first.",
        "",
        "## 1. Data endpoints `GET /ai/data/{dataset}`",
        "",
        "| Dataset (URL name) | Contract | Needs capability |",
        "|---|---|---|",
    ]
    md += [f"| `{k}` | {v.__name__} | `{DATASET_CAPABILITY[k]}` |" for k, v in DATASETS.items()]
    for k, v in DATASETS.items():
        doc = (v.__doc__ or "").strip().splitlines()[0] if v.__doc__ and "Contract" not in v.__doc__[:20] else ""
        md += ["", f"### `{k}` → {v.__name__}", *([doc, ""] if doc else [""]), *table(v)]
    md += [
        "",
        "## 2. Capabilities `GET /ai/data/capabilities`",
        "",
        *table(Capabilities),
        "",
        "### DataSource (one per POS / ERP / app feeding the tenant)",
        "",
        *table(DataSource),
    ]
    md += [
        "",
        "## 3. Results the AI service posts `POST /ai/results/{kind}`",
        "",
        "Every result carries an `EngineRun` so any number can be traced to its data and code.",
        "",
    ]
    results: tuple[type[BaseModel], ...] = (
        EngineRun,
        MetricsResult,
        MetricRow,
        ForecastResult,
        ForecastProvenance,
        ForecastSource,
        ForecastBranch,
        ForecastDataChecks,
        ForecastDayCounts,
        ForecastBacktest,
        ForecastHorizonScore,
        ForecastSelection,
        ForecastSelectionCandidate,
        ForecastIntervals,
        ForecastHorizonQuantile,
        ForecastPoint,
        Insight,
        Signal,
        Period,
        Scope,
    )
    for m in results:
        md += [f"### {m.__name__}", "", *table(m), ""]
    md += ["## 4. Assistant", ""]
    assistant: tuple[type[BaseModel], ...] = (ChatRequest, UserContext, PageContext, ChatResponse, ToolCall, ToolResult)
    for m in assistant:
        md += [f"### {m.__name__}", "", *table(m), ""]
    md += ["### Proposed, not agreed and off (CONTRACTS_CHANGELOG.md C-031, C-036)", ""]
    proposed: tuple[type[BaseModel], ...] = (ChatResponseDetails, EvidenceItem, ProposedAction, ChatProgress)
    for m in proposed:
        md += [f"#### {m.__name__}", "", *table(m), ""]
    (OUT / "DATA_CONTRACTS.md").write_text("\n".join(md) + "\n")
    print("wrote", OUT / "contracts.schema.json", "and", OUT / "DATA_CONTRACTS.md")


if __name__ == "__main__":
    main()
