"""Result envelopes the AI service POSTs to .NET /ai/results/*.

Every result carries run_id, engine_version and input_snapshot_id so any number on a screen can be
traced back to the exact data and code that produced it.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from datetime import date, datetime, timezone
from typing import Annotated, Any, Final, Literal

from pydantic import AfterValidator, Field, WithJsonSchema

from contracts.common import Contract, Period

Day = date  # alias: ForecastPoint has a field named `date`, which hides the type inside that class


# ---------------------------------------------------------------- open enums (forecast contracts)
# A JSON Schema `enum` usually becomes a C# enum, and a strict deserializer then fails on a value added later.
# Fields that may gain values are exported as plain strings with `x-known-values`, so .NET maps them to
# `string`. On our side the value is still checked: we only ever send documented values.
def _one_of(values: tuple[str, ...], what: str) -> Callable[[str], str]:
    def check(v: str) -> str:
        if v not in values:
            raise ValueError(f"unknown {what} {v!r}; known values: {list(values)}")
        return v

    return check


def _open(values: tuple[str, ...], what: str) -> tuple[AfterValidator, WithJsonSchema]:
    return (
        AfterValidator(_one_of(values, what)),
        WithJsonSchema(
            {
                "type": "string",
                "x-known-values": list(values),
                "description": f"{what}. Open set: new values may be added within the same contract "
                "version; map to string and accept unknown values.",
            }
        ),
    )


QUALITY_STATUSES = ("ok", "warning", "stale", "excluded")
COMPLETENESS_BASES = ("source_data_until", "observed", "unknown")
CLASSIFICATION_BASES = ("inferred_from_amounts",)
SPLITS = ("selection", "holdout")
BRANCH_STATUSES = ("forecast", "short_history", "excluded")
TARGETS = ("net_sales", "orders", "aov")  # orders, aov: C-002 (one ForecastResult per target)
UNITS = ("money", "count")  # count: orders
MODEL_KINDS = ("baseline", "candidate", "experimental")
METHODS = ("last_week", "earlier_week", "declared_closed_weekday", "declared_closure", "recent_mean", "model")
SELECTION_DECISIONS = ("selected", "fallback_baseline", "seasonal_naive", "not_backtested", "live_fit_failed")
EVALUATION_STATUSES = ("not_backtested", "partially_backtested", "backtested")
CONTRACT_VERSIONS = ("forecast.v1",)
ACCURACY_CONTRACT_VERSIONS = ("forecast_accuracy.v1",)
DRIFT_METRICS = ("relative_mase", "interval_coverage")
HORIZON_BUCKETS = ("all", "1-7", "8-14")
RUN_STATUSES = ("completed", "skipped", "failed")
# C-015: what is known about a forecast day's trading, so a number on a doubtful day is never read as a normal one.
# declared_closed: a closure .NET declared (weekly or dated), point 0. suspected_closure: a weekday empty in most recent
# weeks that nobody declared closed; the number is the model's, NOT a reliable demand figure (decision 5 pending).
# expected_open: declared opening hours, no closure. schedule_unknown: no declared hours, so nothing is known.
DAY_STATUSES = ("declared_closed", "suspected_closure", "expected_open", "schedule_unknown")

QualityStatus = Annotated[str, *_open(QUALITY_STATUSES, "quality status")]
CompletenessBasis = Annotated[str, *_open(COMPLETENESS_BASES, "completeness basis")]
ClassificationBasis = Annotated[str, *_open(CLASSIFICATION_BASES, "classification basis")]
Split = Annotated[str, *_open(SPLITS, "backtest split")]
BranchStatus = Annotated[str, *_open(BRANCH_STATUSES, "branch status")]
DayStatus = Annotated[str, *_open(DAY_STATUSES, "forecast day status")]
Target = Annotated[str, *_open(TARGETS, "forecast target")]
Unit = Annotated[str, *_open(UNITS, "unit")]
Method = Annotated[str, *_open(METHODS, "forecast method")]
ModelKind = Annotated[str, *_open(MODEL_KINDS, "model kind")]
SelectionDecision = Annotated[str, *_open(SELECTION_DECISIONS, "selection decision")]
EvaluationStatus = Annotated[str, *_open(EVALUATION_STATUSES, "evaluation status")]
ContractVersion = Annotated[str, *_open(CONTRACT_VERSIONS, "contract version")]
RunStatus = Annotated[str, *_open(RUN_STATUSES, "run status")]
AccuracyContractVersion = Annotated[str, *_open(ACCURACY_CONTRACT_VERSIONS, "accuracy contract version")]
DriftMetric = Annotated[str, *_open(DRIFT_METRICS, "drift metric")]
HorizonBucket = Annotated[str, *_open(HORIZON_BUCKETS, "horizon bucket")]


class EngineRun(Contract):
    run_id: str
    tenant_id: str
    engine_name: str
    engine_version: str
    input_snapshot_id: str
    period: Period | None = None
    status: RunStatus = "completed"
    warnings: list[str] = []
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class MetricRow(Contract):
    """One metric value for one branch and one period grain."""

    branch_id: str
    grain: Literal["day", "month"]
    period_key: str  # "2023-06-01" for day, "2023-06" for month
    metric: str
    value: float
    unit: Literal["money", "count", "pct", "ratio"]


class MetricsResult(Contract):
    run: EngineRun
    metric_version: str
    rows: list[MetricRow]


class ForecastDayCounts(Contract):
    """How a branch's days were classified, from its first sale to the training cutoff."""

    normal: int = 0  # sales recorded: used for training and scoring
    zero_sales: int = 0  # genuine zero: declared open and the source confirms the day complete (used)
    missing: int = 0  # no sales and no confirmation (not used)
    closed: int = 0  # DECLARED closure only (date or weekly closed day)
    partial: int = 0  # after the source's data_until, or a short trading day (declared hours)
    zero_net_activity: int = 0  # lines exist, net total exactly 0 (inferred from amounts, not used)
    negative_net_sales: int = 0  # lines exist, net total below 0 (inferred from amounts, not used)
    outlier: int = 0  # far from the same weekday's recent level (robust z): not used for training (step 2b)
    pre_shift: int = 0  # before a lasting level shift (e.g. a reopening): not used for training (step 2b)
    promotion: int = 0  # unusually high discount share, when the source carries discounts (step 2b)


class ForecastDataChecks(Contract):
    """What the Forecast engine found in one branch's daily history before forecasting it."""

    quality_status: QualityStatus = "ok"
    completeness_basis: CompletenessBasis = "unknown"
    first_date: date | None = None
    last_sale_date: date | None = None
    last_usable_date: date | None = None
    total_days: int = 0
    day_counts: ForecastDayCounts = ForecastDayCounts()
    missing_pct: float = 0.0
    classification_basis: ClassificationBasis = "inferred_from_amounts"  # for the two classes above
    negative_line_days: int = 0  # days with any line whose net_amount is below 0
    negative_line_amount: float = 0.0  # sum of those lines, sign kept (<= 0), reporting currency
    outlier_dates: list[date] = []  # reported; since step 2b outliers are also excluded from training (day_counts)
    declared_closed_weekdays: list[int] = []  # from .NET, 0 = Monday
    possibly_closed_weekdays: list[int] = []  # usually empty but NOT declared: reported, treated as missing
    partial_dates: list[date] = []


class ForecastHorizonScore(Contract):
    """Backtest error for one horizon. WAPE in %, MASE against seasonal naive on the training data."""

    split: Split
    horizon_days: int = Field(ge=1, le=28)
    n: int  # scored days (normal actuals only)
    wape: float | None = None
    mase: float | None = None


class ForecastBacktest(Contract):
    """Rolling-origin backtest of one method on one branch. `holdout` folds are never used to choose a model."""

    method: str
    folds_selection: int
    folds_holdout: int
    first_origin: date | None = None
    last_origin: date | None = None
    selection_wape: float | None = None
    selection_mase: float | None = None
    holdout_wape: float | None = None
    holdout_mase: float | None = None
    horizons: list[ForecastHorizonScore] = []
    model_kind: ModelKind | None = None  # baseline | candidate | experimental (experimental is never served)
    failed_folds: int = (
        0  # origins where this model failed (ModelError; not scored). Too little history is a skip, not counted
    )


class ForecastSelectionCandidate(Contract):
    """One model in a branch's selection report. Scores are MASE on folds shared by every eligible model."""

    method: str
    model_kind: ModelKind | None = None
    eligible: bool
    reason: str | None = None  # why not eligible / not stable
    selection_mase: float | None = None  # shared selection folds: the ranking score
    win_share: float | None = None  # share of shared selection folds at least as good as seasonal naive
    stable: bool = False
    rank: int | None = None  # 1 = chosen on the selection folds (stable, eligible models only)
    holdout_mase: float | None = None  # holdout folds shared with seasonal naive: reported, never ranked


class ForecastSelection(Contract):
    """How the served model was chosen (F3). Ranking uses the selection folds only; the holdout is read once,
    as a gate: a model is served only if it beats seasonal naive there."""

    rule: str  # versioned rule id, e.g. "shared_fold_mase.v1"
    decision: SelectionDecision
    chosen: str  # best stable model on the selection folds
    served: str  # the model that produced this branch's points
    reference: str = "seasonal_naive"
    shared_selection_folds: int = 0
    shared_holdout_folds: int = 0
    chosen_holdout_mase: float | None = None
    reference_holdout_mase: float | None = None
    reason: str
    candidates: list[ForecastSelectionCandidate] = []


class ForecastHorizonQuantile(Contract):
    horizon_days: int
    n: int  # calibration scores for this horizon
    quantile: float | None = None  # relative half-width: interval = point * (1 -/+ quantile)


class ForecastIntervals(Contract):
    """How the branch's prediction intervals were calibrated and validated (F4). Points carry lower / upper
    only when `accepted`: holdout coverage within level +/- tolerance."""

    method: str  # versioned, e.g. "split_conformal_relative.v1"
    level: float = Field(gt=0, lt=1)  # nominal coverage, e.g. 0.8
    tolerance: float  # accepted band: level - tolerance .. level + tolerance
    accepted: bool
    reason: str
    calibration_folds: int = 0  # dedicated origins, never used for model selection
    quantiles: list[ForecastHorizonQuantile] = []
    holdout_points: int = 0  # untouched holdout days used to measure coverage
    holdout_coverage: float | None = None  # share of those actuals inside their interval


class ForecastBranch(Contract):
    """How one branch was forecast, or why it was not."""

    branch_id: str
    source_id: str | None = None  # the POS feeding this branch
    data_until: date | None = None  # that source's last complete business day, if it reports one
    observed_until: date | None = None  # last day the same source has sales for any branch
    status: BranchStatus
    model: str | None = None  # e.g. "seasonal_naive"; None when excluded
    model_version: str | None = None
    training_cutoff: date  # last day the model learned from (last usable / declared-closed
    # day); before the snapshot end when the branch's data lags
    training_data_hash: str | None = None  # sha256 of the (date, value, day class) history up to the cutoff
    checks: ForecastDataChecks
    reasons: list[str] = []
    backtests: list[ForecastBacktest] = []  # empty when the history is too short to backtest
    selection: ForecastSelection | None = None  # F3 report; None when excluded
    intervals: ForecastIntervals | None = None  # F4 report; None when excluded


class ForecastPoint(Contract):
    branch_id: str
    date: date
    horizon_days: int = Field(ge=1, le=28)  # 1 = the day after training_cutoff
    target: Target
    point: float
    method: Method
    source_date: Day | None = None  # the history day the value came from (traceability)
    source_value: float | None = None
    lower: float | None = None  # prediction interval, only when branch.intervals.accepted
    upper: float | None = None
    interval_level: float | None = Field(default=None, gt=0, lt=1)
    day_status: DayStatus | None = None  # C-015; None only from producers older than C-015


class ForecastSource(Contract):
    source_id: str
    vendor: str | None = None
    data_until: date | None = None


class ForecastProvenance(Contract):
    """Where the forecast's data came from."""

    tenant_id: str
    input_snapshot_id: str
    data_window: Period  # first .. last business day in the snapshot
    sources: list[ForecastSource] = []  # POS sources of the forecast branches
    config_hash: str | None = None  # sha256 of every rule / threshold used (F5)
    libraries: dict[str, str] = {}  # numeric library versions the models ran on
    calendar_version: str | None = None  # C-020: hash of the calendar tables the run used (data.calendar)


FORECAST_CONTRACT_VERSION: Final = "forecast.v1"


class ForecastResult(Contract):
    """POST /ai/results/forecasts. An internal forecast, never an official financial KPI.

    Compatibility (contract_version "forecast.v1"): new OPTIONAL fields and new enum values (e.g. a new
    `method` or day class) may be added within v1; clients must ignore unknown fields and accept unknown enum
    values. Removing or renaming a field, or changing a type or unit, needs "forecast.v2"."""

    contract_version: ContractVersion = FORECAST_CONTRACT_VERSION
    run: EngineRun
    provenance: ForecastProvenance
    forecast_version: str
    evaluation_status: EvaluationStatus
    target: Target
    unit: Unit = "money"
    currency: str  # ISO 4217 reporting currency of every money value (e.g. "SAR")
    horizon_days: int = Field(ge=1, le=28)
    branches: list[ForecastBranch]
    points: list[ForecastPoint]
    data_origin: str = "unknown"  # from capabilities: production | demo | synthetic | unknown
    production_validated: bool = False  # never claimed by the engine itself
    validation_label: str | None = None  # e.g. "DEMO DATA — NOT PRODUCTION VALIDATED": show it with the numbers
    output_hash: str | None = None  # sha256 of branches + points: reproducibility check


# ---------------------------------------------------------------- C-005: live accuracy of published forecasts
ACCURACY_CONTRACT_VERSION: Final = "forecast_accuracy.v1"


class ForecastAccuracyRow(Contract):
    """Scores of published forecasts against usable actuals for one slice. "all" in a key = every value of it."""

    branch_id: str  # a branch id, or "all"
    horizon_bucket: HorizonBucket  # "all", "1-7" or "8-14" days ahead
    segment: str  # "all", or the calendar segment of the day: normal, holiday_week, ramadan, eid (open set)
    n: int = Field(ge=0)  # scored days
    wape: float | None = None  # percent
    mase: float | None = None
    relative_mase: float | None = None  # served forecast vs seasonal naive on the same days; < 1 = better
    bias_pct: float | None = None  # percent; > 0 = over-forecast
    coverage: float | None = None  # share of days with an interval whose actual fell inside it
    interval_rows: int = Field(default=0, ge=0)


class ForecastDriftAlert(Contract):
    branch_id: str
    metric: DriftMetric
    observed: float
    expected: float
    i18n_key: str  # e.g. "forecast.drift.relative_mase"; the screen text comes from the i18n tables
    params: dict[str, float | int] = {}


class ForecastAccuracyResult(Contract):
    """POST /ai/results/forecast-accuracy (C-005). Live accuracy of the forecasts published before this run, read
    back through GET /ai/results/forecasts (C-006). Accuracy of the client's own data: shown with its label until
    there is enough of it."""

    contract_version: AccuracyContractVersion = ACCURACY_CONTRACT_VERSION
    run: EngineRun
    target: Target
    as_of: date  # the last day whose actuals were used
    published_runs: int = Field(ge=0)  # published forecast results read
    scored_days: int = Field(ge=0)  # branch-days scored over all of them
    summary: list[ForecastAccuracyRow] = []
    alerts: list[ForecastDriftAlert] = []
    data_origin: str = "unknown"
    production_validated: bool = False
    validation_label: str | None = None


# ---------------------------------------------------------------- C-040: alerts (Overview, Alerts list, details, bell)
ALERTS_CONTRACT_VERSIONS = ("alerts.v1",)
ALERT_TYPES = ("sales_drop", "sales_spike", "product_decline", "food_cost_pct_high", "waste_pct_high", "forecast_drift")
ALERT_SEVERITIES = ("medium", "high")
THRESHOLD_SOURCES = ("tenant", "default", "engine")  # engine: a rule of the engine, not a tenant setting
ALERT_CATEGORIES = ("sales", "products", "food_cost", "waste", "forecast")  # the screen's type filter
CALENDAR_CONTEXTS = ("ramadan", "holiday")  # the alert's period holds Ramadan days / an Eid or public holiday
# how an estimated impact was counted; no basis = no impact (it cannot be counted, e.g. forecast drift)
IMPACT_BASES = ("lost_sales_vs_expected", "extra_sales_vs_expected", "lost_sales_units_x_price", "cost_above_threshold")
ALERTS_CONTRACT_VERSION: Final = "alerts.v1"

AlertType = Annotated[str, *_open(ALERT_TYPES, "alert type")]
AlertSeverity = Annotated[str, *_open(ALERT_SEVERITIES, "alert severity")]
AlertCategory = Annotated[str, *_open(ALERT_CATEGORIES, "alert category")]
CalendarContext = Annotated[str, *_open(CALENDAR_CONTEXTS, "calendar context")]
ThresholdSource = Annotated[str, *_open(THRESHOLD_SOURCES, "threshold source")]
ImpactBasis = Annotated[str, *_open(IMPACT_BASES, "impact basis")]
AlertsContractVersion = Annotated[str, *_open(ALERTS_CONTRACT_VERSIONS, "alerts contract version")]


class AlertProvenance(Contract):
    """Where an alert came from: the engine that found it, the signals behind it and the data it used."""

    engine: str  # the engine whose finding it is (anomaly, product_performance, forecast, alerts)
    engine_version: str
    input_snapshot_id: str
    signal_ids: list[str] = []
    threshold_source: ThresholdSource
    metric_source: str = "ai_working"  # AI working numbers; official KPIs stay .NET's (METRIC_OWNERSHIP.md)
    basis: str | None = None  # e.g. forecast | same_weekday_median for sales alerts
    data_sources: list[str] = []  # names of the branch's sources the alert reads (Capabilities.sources)


class Alert(Contract):
    alert_id: str  # deterministic: type, branch, product, metric (+ first day for sales events); upsert by id
    type: AlertType
    category: AlertCategory
    severity: AlertSeverity  # show high as "Critical", medium as "Warning" (label keys alert.severity.<code>)
    notify: bool  # show on the notification bell (severity high)
    branch_id: str
    product_id: str | None = None
    metric: str  # net_sales, qty, food_cost_pct, waste_pct, relative_mase, interval_coverage
    value: float  # compared with threshold, in `unit`
    threshold: float
    comparison: Literal["above", "below"]  # the alert fires when value is above / below threshold
    unit: Literal["pct", "ratio"]
    observed: float | None = None  # the underlying amount (money for sales, units for products), when there is one
    expected: float | None = None
    period: Period
    title_key: str  # short title, i18n key (connect/i18n.py)
    reason_key: str  # one-line reason, i18n key (connect/i18n.py); params fill it
    params: dict[str, Any] = {}
    impact_estimate: float | None = None  # money in AlertsResult.currency, ALWAYS an estimate; None = not countable
    impact_basis: ImpactBasis | None = None
    calendar_context: CalendarContext | None = None
    provenance: AlertProvenance


class AlertsSummary(Contract):
    """Counts for the Overview and the bell."""

    total: int = Field(ge=0)
    notify: int = Field(ge=0)
    by_severity: dict[str, int] = {}
    by_type: dict[str, int] = {}
    by_branch: dict[str, int] = {}

    @classmethod
    def of(cls, items: list[dict[str, Any]]) -> AlertsSummary:
        """The counts of these alerts (as dicts: the engine's, or a stored document's trimmed to some branches)."""

        def count(field: str) -> dict[str, int]:
            return dict(Counter(str(a[field]) for a in items))

        n = sum(bool(a["notify"]) for a in items)
        return cls(total=len(items), notify=n, by_severity=count("severity"), by_type=count("type"),
                   by_branch=count("branch_id"))  # fmt: skip


class AlertsResult(Contract):
    """POST /ai/results/alerts (C-040). The current alerts of the tenant: replace the previous run's list."""

    contract_version: AlertsContractVersion = ALERTS_CONTRACT_VERSION
    run: EngineRun
    currency: str  # of every impact_estimate
    as_of: date  # the last business day of the snapshot
    items: list[Alert]
    # alert types this run evaluated: replace the stored alerts of these types only (a failed source engine leaves
    # its types out, so their previous alerts stay)
    types_evaluated: list[AlertType] = []
    summary: AlertsSummary
    impact_label: str = "estimate"  # every impact_estimate is an estimate: show it labelled as one
    data_origin: str = "unknown"


# ---------------------------------------------------------------- C-041: the Forecast screen
FORECAST_SCREEN_CONTRACT_VERSIONS = ("forecast_screen.v1",)
ACCURACY_CARD_STATUSES = ("available", "collecting", "off")
ORDERS_STATUSES = ("available", "hidden")
SCREEN_SCOPES = ("branch", "network")
# what is known about a forecast day, for the screen's Occasion column (label keys forecast.tag.<code>). No Ramadan or
# Eid tag on purpose (launch scope, 24 Dec 2026): the forecast's own calendar handling is unchanged.
DAY_TAGS = (
    "peak", "quiet", "weekend", "payday", "declared_closed", "suspected_closure",
    # the calendar's occasions (data/occasions.py), from the calendar tables for any year
    "ramadan", "ramadan_last_10", "eid_fitr", "eid_adha", "arafah", "founding_day", "national_day", "school_holiday",
)  # fmt: skip
PLANNING_NOTE_KINDS = (
    "peak_day", "quiet_day", "week_up", "week_down", "declared_closure", "suspected_closure",
    "payday", "occasion",
)  # fmt: skip
FORECAST_SCREEN_CONTRACT_VERSION: Final = "forecast_screen.v1"

ForecastScreenContractVersion = Annotated[str, *_open(FORECAST_SCREEN_CONTRACT_VERSIONS, "forecast screen version")]
AccuracyCardStatus = Annotated[str, *_open(ACCURACY_CARD_STATUSES, "accuracy card status")]
OrdersStatus = Annotated[str, *_open(ORDERS_STATUSES, "orders status")]
ScreenScope = Annotated[str, *_open(SCREEN_SCOPES, "screen scope")]
DayTag = Annotated[str, *_open(DAY_TAGS, "forecast day tag")]
PlanningNoteKind = Annotated[str, *_open(PLANNING_NOTE_KINDS, "planning note kind")]


class ForecastAccuracyCard(Contract):
    """The screen's error card: the engine's live accuracy (C-005), never a backtest or demo figure. WAPE (percent)
    of the published 1-7 day-ahead forecasts scored against actuals. `available` only once `scored_days` reaches
    `min_scored_days`; `collecting` before that; `off` when live accuracy did not run (BE_FORECAST_ACCURACY)."""

    status: AccuracyCardStatus
    metric: str = "wape"  # the design's label says MAPE; the engine measures WAPE (label waits on Mohamed)
    value: float | None = None  # percent, only when available
    horizon_bucket: HorizonBucket = "1-7"
    scored_days: int = Field(default=0, ge=0)  # branch-days scored for this scope
    min_scored_days: int = Field(default=28, ge=1)
    read_days: int | None = None  # forecasts issued in the last N days are scored (C-006 issued_from)
    as_of: date | None = None  # the last day whose actuals were used
    message_key: str  # forecast.accuracy.<status>


class ForecastScreenDay(Contract):
    date: Day
    net_sales: float  # the forecast point (a branch) or the sum of the branches' points (the network)
    lower: float | None = None  # a branch's prediction interval, as published; never summed for the network
    upper: float | None = None
    interval_level: float | None = Field(default=None, gt=0, lt=1)
    orders: float | None = None  # null when the orders target is not published (orders_status hidden)
    day_status: DayStatus | None = None  # a branch's, as published (C-015)
    tags: list[DayTag] = []
    # 'expected' (the calendar estimate; a moon sighting can move it a day) or 'confirmed' (announced): set only on
    # a day with an occasion tag; for the network, confirmed only when every branch's day is
    occasion_status: str | None = None


class PlanningNote(Contract):
    """One planning note in plain words: the text is `text_key` filled with `params` (connect/i18n.py). Every number
    in params is a forecast point, a sum of them, or a comparison with the snapshot's actuals."""

    kind: PlanningNoteKind
    title_key: str  # forecast.note.title.<kind>
    text_key: str  # forecast.note.<kind>
    params: dict[str, Any] = {}
    dates: list[Day] = []


class ForecastScreenScope(Contract):
    scope: ScreenScope
    branch_id: str | None = None  # null for the network
    branches_included: list[str]
    branches_missing: list[str] = []  # forecast excluded: the network total leaves them out
    data_until: Day | None = None  # the last day the forecast learned from (the latest of the included branches)
    first_day: Day | None = None  # the screen's "tomorrow": the first forecast day
    first_day_net_sales: float | None = None
    first_day_orders: float | None = None
    vs_last_7_day_avg_pct: float | None = None  # first day vs the daily average of the last 7 final actual days
    next_7_net_sales: float | None = None
    # the next 7 days' sales per trading day (forecast days not declared or suspected closed) vs the last 7 final
    # trading days' average: a branch closed one weekday is compared like with like
    vs_prior_7_pct: float | None = None
    accuracy: ForecastAccuracyCard
    days: list[ForecastScreenDay] = []
    notes: list[PlanningNote] = []


class ForecastScreenResult(Contract):
    """POST /ai/results/forecast-screen (C-041). Built only from this run's served forecast (and the snapshot's
    actuals for the two comparisons): computes nothing new about the future. Replace the previous document."""

    contract_version: ForecastScreenContractVersion = FORECAST_SCREEN_CONTRACT_VERSION
    run: EngineRun
    forecast_run_id: str  # the forecasts result these numbers come from
    currency: str
    as_of: date  # the snapshot's last business day
    horizon_days: int = Field(ge=1, le=28)
    orders_status: OrdersStatus
    scopes: list[ForecastScreenScope]
    metric_source: str = "ai_working"  # the comparisons use AI working actuals, not the official KPIs
    data_origin: str = "unknown"
    production_validated: bool = False
    validation_label: str | None = None


# ---------------------------------------------------------------- C-042: root causes per alert (Alert details)
ROOT_CAUSE_CONTRACT_VERSIONS = ("root_causes.v1",)
DRIVERS = (
    "data_gap", "orders_change", "order_value_change", "product_contribution", "channel_shift", "price_change",
    "branch_trend", "substitution", "unit_cost_up", "unit_price_down", "mix_shift", "discounts_up", "waste_item",
    "waste_reason", "sales_down", "forecast_over", "forecast_under", "level_shift", "persistent_level",
    "calendar_season",
)  # fmt: skip
CONFIDENCES = ("low", "medium", "high")
EVIDENCE_UNITS = ("money", "count", "pct", "ratio")
ROOT_CAUSE_CONTRACT_VERSION: Final = "root_causes.v1"

RootCauseContractVersion = Annotated[str, *_open(ROOT_CAUSE_CONTRACT_VERSIONS, "root cause contract version")]
DriverKind = Annotated[str, *_open(DRIVERS, "root cause driver")]
Confidence = Annotated[str, *_open(CONFIDENCES, "confidence")]


class Evidence(Contract):
    """One number behind a driver: its value in the alert's period and the same measure in the comparison period."""

    metric: str  # e.g. orders_per_day, aov, net_sales, unit_cost, waste_cost, discount_share
    unit: Literal["money", "count", "pct", "ratio"]
    value: float | None = None  # in `period`
    baseline: float | None = None  # in `baseline_period`
    period: Period
    baseline_period: Period | None = None
    source: str  # the dataset the number comes from: sales-lines, orders, waste, products, forecast-accuracy
    product_id: str | None = None
    item_id: str | None = None


class Driver(Contract):
    """A possible cause, ALWAYS a hypothesis to verify (never a proven cause). `share_pct`: the part of the change it
    accounts for, when the change splits additively (sales = orders x order value on a log scale; cost % = mix +
    rate), else null."""

    driver: DriverKind
    rank: int = Field(ge=1)
    text_key: str  # root_cause.driver.<driver>, filled with params (connect/i18n.py)
    params: dict[str, Any] = {}
    share_pct: float | None = None
    confidence: Confidence
    evidence: list[Evidence] = []


class AlertRootCause(Contract):
    alert_id: str  # the alert (C-040) these drivers are for
    alert_type: AlertType
    branch_id: str
    product_id: str | None = None
    label: Literal["hypothesis"] = "hypothesis"  # the screen's "Hypothesis to Verify"
    drivers: list[Driver] = []  # most likely first; empty when nothing in the data stands out
    not_checked: list[str] = []  # what could not be checked from the data (e.g. stock_outs, supplier_prices)


class RootCausesResult(Contract):
    """POST /ai/results/root-causes (C-042). Possible causes of the run's alerts, from the snapshot only (never after
    its last day): replace the previous document. Every driver is a hypothesis to verify."""

    contract_version: RootCauseContractVersion = ROOT_CAUSE_CONTRACT_VERSION
    run: EngineRun
    alerts_run_id: str  # the alerts result these causes explain
    currency: str
    items: list[AlertRootCause]
    label: Literal["hypothesis"] = "hypothesis"
    metric_source: str = "ai_working"
    data_origin: str = "unknown"


# ---------------------------------------------------------------- C-043: action plans per alert (drafts)
ACTION_PLAN_CONTRACT_VERSIONS = ("action_plans.v1",)
ACTION_PLAN_CONTRACT_VERSION: Final = "action_plans.v1"
ActionPlanContractVersion = Annotated[str, *_open(ACTION_PLAN_CONTRACT_VERSIONS, "action plan contract version")]


class ActionCheck(Contract):
    """How to tell the action worked: `metric` `comparison` `target` over `window_days` days from `check_after`. No
    target (null comparison) = review the metric again then; .NET (or the next run) compares, the AI never claims it."""

    metric: str
    comparison: Literal["above", "below"] | None = None
    target: float | None = None
    unit: Literal["money", "count", "pct", "ratio"]
    product_id: str | None = None
    item_id: str | None = None
    window_days: int = Field(ge=1)
    check_after: date
    text_key: str  # action.check.<target | review | alert>


class PlanAction(Contract):
    action_id: str  # deterministic per alert and action: keep a manager's checked state across runs
    rank: int = Field(ge=1)
    text_key: str  # action.<driver>[_keep] or action.alert.<type>
    params: dict[str, Any] = {}
    driver: DriverKind | None = None  # the root-cause driver it answers; null for the alert's own action
    check: ActionCheck
    status: Literal["draft"] = "draft"  # never executed by the AI


class AlertActionPlan(Contract):
    alert_id: str
    alert_type: AlertType
    branch_id: str
    product_id: str | None = None
    label: Literal["draft"] = "draft"
    actions: list[PlanAction]


class ActionPlansResult(Contract):
    """POST /ai/results/action-plans (C-043). Draft actions per current alert, each with how to check it worked:
    replace the previous document. Nothing is executed, sent or ordered."""

    contract_version: ActionPlanContractVersion = ACTION_PLAN_CONTRACT_VERSION
    run: EngineRun
    alerts_run_id: str
    root_causes_run_id: str | None = None
    items: list[AlertActionPlan]
    label: Literal["draft"] = "draft"
    data_origin: str = "unknown"


# ---------------------------------------------------------------- C-044: menu engineering
MENU_CONTRACT_VERSIONS = ("menu_engineering.v1",)
MENU_CLASSES = ("star", "plowhorse", "puzzle", "dog")  # "plowhorse": the design also says "Workhorse" (Mohamed)
MENU_CONTRACT_VERSION: Final = "menu_engineering.v1"
MenuContractVersion = Annotated[str, *_open(MENU_CONTRACT_VERSIONS, "menu engineering contract version")]
MenuClass = Annotated[str, *_open(MENU_CLASSES, "menu class")]


class MenuItem(Contract):
    product_id: str  # the network scope: the master product id
    name: str | None = None
    category: str | None = None
    units: float
    net_sales: float
    net_price: float | None = None  # net sales per unit
    unit_cost: float | None = None  # null: cost unknown (never zero)
    unit_margin: float | None = None  # contribution margin per unit
    margin_pct: float | None = None
    popularity_share: float | None = None  # % of the scope's units
    menu_class: MenuClass | None = None  # null when the cost is unknown
    cost_known: bool


class MenuScope(Contract):
    scope: ScreenScope
    branch_id: str | None = None
    period: Period
    active_items: int = Field(ge=0)
    plate_cost_pct: float | None = None  # cost / net sales of the items with a known cost
    cost_coverage_pct: float | None = None  # share of net sales those items make
    average_unit_margin: float | None = None  # the margin bar of the classes
    popularity_threshold_pct: float | None = None  # the popularity bar of the classes, % of units
    highest_margin_item: str | None = None
    highest_margin_pct: float | None = None
    by_class: dict[str, int] = {}
    underperforming: int = Field(default=0, ge=0)  # dogs
    unclassified: int = Field(default=0, ge=0)  # unknown cost
    items: list[MenuItem] = []


class MenuEngineeringResult(Contract):
    """POST /ai/results/menu-engineering (C-044). Menu classes (Kasavana & Smith) per branch and for the network over
    the last `window_days` final days: replace the previous document. AI working numbers from the POS lines."""

    contract_version: MenuContractVersion = MENU_CONTRACT_VERSION
    run: EngineRun
    currency: str
    window_days: int = Field(ge=1)
    popularity_factor: float
    scopes: list[MenuScope]
    class_name_note: str = "plowhorse: the design also says Workhorse; the name waits on Mohamed"
    metric_source: str = "ai_working"
    data_origin: str = "unknown"


# ---------------------------------------------------------------- C-045: weekly summary
WEEKLY_CONTRACT_VERSIONS = ("weekly_summary.v1",)
SUMMARY_LINE_KINDS = ("alerts", "top_alert", "top_cause", "actions", "forecast_week", "accuracy", "menu",
                      "attention_branches", "no_alerts")  # fmt: skip
WEEKLY_CONTRACT_VERSION: Final = "weekly_summary.v1"
WeeklyContractVersion = Annotated[str, *_open(WEEKLY_CONTRACT_VERSIONS, "weekly summary contract version")]
SummaryLineKind = Annotated[str, *_open(SUMMARY_LINE_KINDS, "summary line kind")]


class SummarySource(Contract):
    kind: str  # the result kind read, e.g. alerts
    run_id: str  # its run (the same run as the summary)


class SummaryLine(Contract):
    kind: SummaryLineKind
    text_key: str  # summary.<kind>, filled with params (connect/i18n.py)
    params: dict[str, Any] = {}
    refs: list[str] = []  # alert ids (or branch ids for attention_branches) the line is about
    source_kind: str  # the result the numbers come from


class SummaryScope(Contract):
    scope: ScreenScope
    branch_id: str | None = None
    lines: list[SummaryLine] = []


class WeeklySummaryResult(Contract):
    """POST /ai/results/weekly-summaries (C-045). A short summary per branch and for the tenant, built ONLY from the
    result documents this run published (alerts, root causes, action plans, forecast screen, menu engineering): no
    number of its own. A result whose delivery failed is left out (`sources` lists what was used)."""

    contract_version: WeeklyContractVersion = WEEKLY_CONTRACT_VERSION
    run: EngineRun
    period: Period  # the week ending on the snapshot's last day
    sources: list[SummarySource]
    scopes: list[SummaryScope]
    data_origin: str = "unknown"
