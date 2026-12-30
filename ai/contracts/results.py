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
# C-027: the Hijri events of a forecast day (Ramadan, its last ten nights, the two Eids and their eves; Arafah is the
# Eid al-Adha eve), from the calendar as known when the run was issued, in Hijri-calendar countries only, for any year.
# confirmed: the country's authority announced the month start (a moon sighting); expected: Umm al-Qura, not announced.
CALENDAR_EVENTS = ("ramadan", "last_10_nights", "eid_al_fitr_eve", "eid_al_fitr", "eid_al_adha_eve", "eid_al_adha")
CALENDAR_STATUSES = ("expected", "confirmed")

QualityStatus = Annotated[str, *_open(QUALITY_STATUSES, "quality status")]
CompletenessBasis = Annotated[str, *_open(COMPLETENESS_BASES, "completeness basis")]
ClassificationBasis = Annotated[str, *_open(CLASSIFICATION_BASES, "classification basis")]
Split = Annotated[str, *_open(SPLITS, "backtest split")]
BranchStatus = Annotated[str, *_open(BRANCH_STATUSES, "branch status")]
DayStatus = Annotated[str, *_open(DAY_STATUSES, "forecast day status")]
CalendarEvent = Annotated[str, *_open(CALENDAR_EVENTS, "Hijri calendar event of a forecast day")]
CalendarStatus = Annotated[str, *_open(CALENDAR_STATUSES, "whether the day's Hijri date is announced")]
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


SOURCE_MISSING_REASONS = ("not_run", "skipped", "failed", "not_delivered", "other_snapshot", "other_period")
COMPLETENESS = ("complete", "partial")
SourceMissingReason = Annotated[str, *_open(SOURCE_MISSING_REASONS, "missing source reason")]
Completeness = Annotated[str, *_open(COMPLETENESS, "completeness")]


class SourceMissing(Contract):
    """An input document this result could not use (its engine did not run, was skipped or failed, or its result was
    not delivered to .NET). The lines that would come from it are absent, and that absence is not good news."""

    kind: str
    reason: SourceMissingReason


class InputRef(Contract):
    """One result this one was built from (C-055): which, from which run and snapshot, as of which day."""

    engine: str
    kind: str | None = None  # the result kind it published (None: in-process only)
    run_id: str
    input_snapshot_id: str
    engine_version: str
    data_as_of: date | None = None
    period: Period | None = None


class RunCoverage(Contract):
    """C-055: how complete the inputs were. `partial`: a declared input was not available (see `inputs_missing`).
    Built without a status it reads `partial`: complete must be said, never assumed (the stamp always says it)."""

    status: Completeness = "partial"
    branches: list[str] = []  # the branches of the snapshot this run covered
    inputs_missing: list[SourceMissing] = []


class EngineRun(Contract):
    """The envelope of every published result (C-055). Fields beyond the first block are stamped by the orchestrator
    for every engine, so none can forget them.

    `period` is the DATA window the run analysed (the snapshot's), not the window a line describes: lines carry their
    own windows. `data_as_of` is the snapshot's last business day. `result_version` orders results of one scope (see
    `ORDERING_RULE`): .NET refuses a result older than the stored one."""

    run_id: str
    tenant_id: str
    engine_name: str
    engine_version: str
    input_snapshot_id: str
    period: Period | None = None
    status: RunStatus = "completed"
    warnings: list[str] = []
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    data_as_of: date | None = None
    contract_version: str | None = None
    result_version: int | None = None  # microseconds since the epoch of created_at: strictly increases per scope
    input_result_ids: list[str] = []  # "<kind or engine>:<run_id>" of every result consumed
    inputs: list[InputRef] = []
    coverage: RunCoverage | None = None


ORDERING_RULE = (
    "A result replaces the stored result of the same (tenant_id, kind, target) only if (run.data_as_of, "
    "run.result_version) is greater than or equal to the stored one; otherwise .NET refuses it (409 older_result)."
)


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
    possibly_closed_weekdays: list[int] = []  # usually empty but NOT declared: reported, nothing assumed closed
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
    calendar_events: list[CalendarEvent] = []  # C-027; [] on a day without one, or outside Hijri countries
    calendar_status: CalendarStatus | None = None  # C-027; set only when calendar_events is not empty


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


# C-054 (proposed): an alert's life. The AI states it; .NET never resolves an alert because it is absent from a run.
ALERT_STATES = ("new", "active", "monitoring_unavailable", "resolved", "reopened")
MONITORING_STATUSES = ("ok", "monitoring_unavailable", "insufficient_data")
AlertState = Annotated[str, *_open(ALERT_STATES, "alert state")]
MonitoringStatus = Annotated[str, *_open(MONITORING_STATUSES, "alert monitoring status")]


class AlertTransition(Contract):
    state: AlertState
    on: date  # the snapshot's last business day of the run that made the change
    run_id: str
    reason: str | None = None  # e.g. monitoring_restored, no_longer_found, stale_data, source_not_run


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
    # C-054: lifecycle. `monitoring_unavailable`: the alert is still open but this run could not check it (the
    # branch's data is too short or too old, or its source engine did not run): its numbers are those of the last run
    # that could, `resolved_at` stays null, and it is re-evaluated when data returns.
    state: AlertState = "new"
    monitoring_status: MonitoringStatus = "ok"
    monitoring_reason: str | None = None
    first_seen: date | None = None
    last_seen: date | None = None  # the last business day on which the condition was observed
    resolved_at: date | None = None  # set only when an evaluated run no longer found the condition
    state_history: list[AlertTransition] = []


class AlertsSummary(Contract):
    """Counts for the Overview and the bell."""

    total: int = Field(ge=0)
    notify: int = Field(ge=0)
    by_severity: dict[str, int] = {}
    by_type: dict[str, int] = {}
    by_branch: dict[str, int] = {}
    monitoring_unavailable: int = Field(default=0, ge=0)  # open alerts this run could not check (C-054)

    @classmethod
    def of(cls, items: list[dict[str, Any]]) -> AlertsSummary:
        """The counts of these alerts (as dicts: the engine's, or a stored document's trimmed to some branches)."""

        def count(field: str) -> dict[str, int]:
            return dict(Counter(str(a[field]) for a in items))

        n = sum(bool(a["notify"]) for a in items)
        return cls(total=len(items), notify=n, by_severity=count("severity"), by_type=count("type"),
                   by_branch=count("branch_id"),
                   monitoring_unavailable=sum(a.get("state") == "monitoring_unavailable" for a in items))  # fmt: skip


# C-052 (proposed): what this run checked, per branch. No alert is evidence only where its type was evaluated.
BRANCH_ALERT_STATUSES = ("no_alerts", "alerts_found", "partial", "not_evaluated", "insufficient_data")
NOT_EVALUATED_REASONS = ("source_not_run", "not_scored", "insufficient_data", "stale_data", "cost_unknown")
BranchAlertStatus = Annotated[str, *_open(BRANCH_ALERT_STATUSES, "branch alert status")]
NotEvaluatedReason = Annotated[str, *_open(NOT_EVALUATED_REASONS, "not evaluated reason")]


class TypeNotEvaluated(Contract):
    type: AlertType
    reason: NotEvaluatedReason  # source_not_run: its engine did not complete; not_scored: live accuracy did not run;
    # insufficient_data / stale_data: too few or too old days for the branch, or none like them to compare with (the
    # weeks after Ramadan); cost_unknown: a day's cost is unknown


class BranchAlertCoverage(Contract):
    """What was checked for one branch. `no_alerts` only when EVERY applicable type was evaluated and none fired:
    an empty list is never an all-clear on its own. `partial`: some types were not evaluated (see
    `types_not_evaluated`). `not_evaluated`: none was (an engine did not run); `insufficient_data`: none was because
    the branch's data is too short or too old (a POS outage). Types the tenant switched off, and waste where the POS
    does not track it, are not applicable and appear in neither list."""

    branch_id: str
    status: BranchAlertStatus
    types_evaluated: list[AlertType] = []
    types_not_evaluated: list[TypeNotEvaluated] = []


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
    # C-052: types whose source did not complete this run, with the reason, and the per-branch truth (the type-level
    # list above says only that the source ran; a branch can still be unchecked inside an evaluated type)
    types_not_evaluated: list[TypeNotEvaluated] = []
    branch_coverage: list[BranchAlertCoverage] = []
    # C-054: alerts resolved by an evaluated run (kept 30 days so a return is `reopened`), and where the lifecycle
    # came from: `previous_result` (the last published alerts result was read) or `none` (it could not be: every
    # alert is `new` and nothing can be inferred from absence)
    resolved_items: list[Alert] = []
    lifecycle_basis: Literal["previous_result", "none"] = "none"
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


SCREEN_BRANCH_STATUSES = ("available", "short_history", "excluded", "not_forecast")
ScreenBranchStatus = Annotated[str, *_open(SCREEN_BRANCH_STATUSES, "forecast screen branch status")]


class ForecastScreenScope(Contract):
    scope: ScreenScope
    branch_id: str | None = None  # null for the network
    # C-056: EVERY branch has a row. available: forecast served; short_history: a new branch, forecast served from
    # a short history (read the accuracy card: collecting); excluded: the forecast left it out (`status_reasons`,
    # no days);
    # not_forecast: the branch is in the snapshot but the forecast has no result for it
    status: ScreenBranchStatus = "not_forecast"  # omitted = no forecast known: `available` must be said, never assumed
    status_reasons: list[str] = []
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
EVIDENCE_STRENGTHS = ("low", "medium", "high")
EVIDENCE_UNITS = ("money", "count", "pct", "ratio")
ROOT_CAUSE_CONTRACT_VERSION: Final = "root_causes.v1"

RootCauseContractVersion = Annotated[str, *_open(ROOT_CAUSE_CONTRACT_VERSIONS, "root cause contract version")]
DriverKind = Annotated[str, *_open(DRIVERS, "root cause driver")]
Confidence = Annotated[str, *_open(CONFIDENCES, "confidence")]
EvidenceStrength = Annotated[str, *_open(EVIDENCE_STRENGTHS, "evidence strength")]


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
    # C-057 (replaces `confidence`): how directly the numbers shown account for the change. NOT a probability and
    # not calibrated. Defined in code (engines/root_cause/engine.py `evidence_strength`): with a share, high when the
    # driver accounts for 60% or more of the change, medium from 30%, else low; a driver with no numbers is always low;
    # drivers without a share carry a fixed strength set where they are built (a data gap is observed: high; a
    # before/after comparison: medium; a channel shift: low). Show it as "evidence strength", never as likelihood.
    evidence_strength: EvidenceStrength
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
    baseline_value: float | None = None  # the measure's level the plan starts from (C-064); null: none was measured
    baseline_period: Period | None = None  # the days that level is from (C-064)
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


MENU_COST_BASES = ("recipe", "current_master_cost", "mixed")
MenuCostBasis = Annotated[str, *_open(MENU_COST_BASES, "where a menu item's unit cost comes from")]
MENU_CLASS_REASONS = ("cost_unknown", "new_item", "low_cost_coverage")
MenuClassReason = Annotated[str, *_open(MENU_CLASS_REASONS, "why a menu item has no class")]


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
    menu_class: MenuClass | None = None  # null when the cost is unknown, the item is new, or the scope's costs are thin
    cost_basis: MenuCostBasis | None = (
        None  # recipe: dated ingredient prices; current_master_cost: today's cost, undated (C-066)
    )
    class_reason: MenuClassReason | None = None  # why there is no class (C-060); null when there is one
    days_sold: int = Field(default=0, ge=0)  # days of the window the item sold on (C-060)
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
    unclassified: int = Field(default=0, ge=0)  # unknown cost, new item, or thin cost coverage
    min_cost_coverage_pct: float | None = None  # classes need at least this cost coverage (C-060)
    min_days_sold: int | None = None  # an item needs at least this many selling days to get a class (C-060)
    master_cost_sales_pct: float | None = None  # % of costed sales costed at today's master cost, not a recipe (C-066)
    # true: the scope's cost coverage is below the minimum, so no item has a class (C-060)
    classes_withheld: bool = False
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
SUMMARY_LINE_KINDS = (
    "alerts", "top_alert", "top_cause", "actions", "forecast_week", "accuracy", "menu", "attention_branches",
    "no_alerts",
    # added for the strategic assessment (C-051), additive to weekly_summary.v1
    "reconciliation", "supplier_saving", "price_suggestions", "occasion", "peak_hour", "staffing",
    # C-052: the alerts were not (fully) checked, or an input is missing: never an all-clear
    "alerts_partial", "alerts_unknown", "inputs_missing",
)  # fmt: skip  # fmt: skip
WEEKLY_CONTRACT_VERSION: Final = "weekly_summary.v1"
WeeklyContractVersion = Annotated[str, *_open(WEEKLY_CONTRACT_VERSIONS, "weekly summary contract version")]
SummaryLineKind = Annotated[str, *_open(SUMMARY_LINE_KINDS, "summary line kind")]


class SummarySource(Contract):
    kind: str  # the result kind read, e.g. alerts
    run_id: str  # its run (the same run as the summary)
    # C-055: each input's own date, so a best-available summary shows what it is made of
    input_snapshot_id: str | None = None
    data_as_of: date | None = None
    engine_version: str | None = None
    contract_version: str | None = None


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
    # C-052: how far the alerts were checked for this scope (no_alerts, alerts_found, partial, not_evaluated,
    # insufficient_data); `no_alerts` appears only when every applicable alert type was evaluated
    alerts_status: str | None = None


class WeeklySummaryResult(Contract):
    """POST /ai/results/weekly-summaries (C-045). A short summary per branch and for the tenant, built ONLY from the
    result documents this run published (alerts, root causes, action plans, forecast screen, menu engineering): no
    number of its own. A result whose delivery failed is left out (`sources` lists what was used)."""

    contract_version: WeeklyContractVersion = WEEKLY_CONTRACT_VERSION
    run: EngineRun
    period: Period  # the week ending on the snapshot's last day
    sources: list[SummarySource]
    sources_missing: list[SourceMissing] = []  # C-052: inputs that were not available
    completeness: Completeness = "partial"  # complete only when no input is missing and every branch was checked
    scopes: list[SummaryScope]
    data_origin: str = "unknown"


# ---------------------------------------------------------------- C-046: Ramadan, Eid and Saudi occasion planning
OCCASION_PLAN_CONTRACT_VERSIONS = ("occasion_plans.v1",)
OCCASION_PLAN_CONTRACT_VERSION: Final = "occasion_plans.v1"
OCCASION_HINT_KINDS = ("staff_up", "staff_down", "peak_shift", "stock_up", "stock_down", "no_history")
OccasionPlanContractVersion = Annotated[str, *_open(OCCASION_PLAN_CONTRACT_VERSIONS, "occasion plan version")]
OccasionHintKind = Annotated[str, *_open(OCCASION_HINT_KINDS, "occasion hint kind")]


class OccasionForecast(Contract):
    """The served forecast over the occasion's days that fall inside the forecast window."""

    days: int = Field(ge=1)
    sales_change_pct: float | None = None  # daily average on those days vs the window's other open days
    orders_change_pct: float | None = None  # null when the orders target is not published


class OccasionLastTime(Contract):
    """What the previous time this occasion happened in the snapshot looked like (final days only)."""

    start: Day
    end: Day
    days_compared: int = Field(ge=1)
    baseline_days: int = Field(ge=1)  # the days before it, without any occasion day
    sales_change_pct: float | None = None
    orders_change_pct: float | None = None


class OccasionHint(Contract):
    kind: OccasionHintKind
    text_key: str  # occasion.hint.<kind>
    params: dict[str, Any] = {}


class OccasionPlan(Contract):
    branch_id: str
    occasion: str  # data/occasions.py key: ramadan, ramadan_last_10, eid_fitr, eid_adha, arafah, ...
    status: str  # expected (calendar estimate, a moon sighting can move it a day) or confirmed (announced)
    start: Day
    end: Day
    days_until: int  # negative while it is under way
    forecast: OccasionForecast | None = None  # only when the forecast window reaches the occasion
    last_time: OccasionLastTime | None = None  # null: it did not happen in the snapshot's final days
    busiest_hour_now: int | None = Field(default=None, ge=0, le=23)  # the baseline's busiest hour (orders)
    busiest_hour_last_time: int | None = Field(default=None, ge=0, le=23)  # on the occasion's days
    hints: list[OccasionHint] = []


class OccasionPlansResult(Contract):
    """POST /ai/results/occasion-plans (C-046). Planning notes per branch for the Saudi calendar's occasions (Ramadan,
    the last ten nights, Eid, Arafah, Founding and National Day, school holidays) coming within `lookahead_days`,
    for any year (the calendar tables, no date in code). Expected change = the served forecast where it reaches the
    occasion, and what happened last time; both are shown, neither is a promise. Replace the previous document."""

    contract_version: OccasionPlanContractVersion = OCCASION_PLAN_CONTRACT_VERSION
    run: EngineRun
    lookahead_days: int
    items: list[OccasionPlan]
    label: Literal["expected"] = "expected"
    data_origin: str = "unknown"


# ---------------------------------------------------------------- C-047: peak hours
PEAK_HOURS_CONTRACT_VERSIONS = ("peak_hours.v1",)
PEAK_HOURS_STATUSES = ("available", "not_enough_data")
STAFFING_STATUSES = ("suggested", "no_labour_data", "no_orders")
PEAK_HOURS_CONTRACT_VERSION: Final = "peak_hours.v1"
PeakHoursContractVersion = Annotated[str, *_open(PEAK_HOURS_CONTRACT_VERSIONS, "peak hours contract version")]
PeakHoursStatus = Annotated[str, *_open(PEAK_HOURS_STATUSES, "peak hours status")]
StaffingStatus = Annotated[str, *_open(STAFFING_STATUSES, "staffing status")]


class HeatCell(Contract):
    dow: int = Field(ge=0, le=6)  # Monday = 0
    hour: int = Field(ge=0, le=23)
    orders_per_day: float  # average orders in that weekday-hour over the period's days
    intensity_pct: float  # % of the scope's busiest cell (the design's "orders intensity")


class HourBar(Contract):
    hour: int = Field(ge=0, le=23)
    orders_per_day: float
    previous_orders_per_day: float | None = None  # null when the previous period has no data


class StaffingSuggestion(Contract):
    """A suggestion only: from the busiest hour's orders and the branch's own productivity (75th percentile of orders
    per labour hour over the period). Nothing is rostered by the AI."""

    status: StaffingStatus
    peak_hour: int | None = Field(default=None, ge=0, le=23)
    orders_at_peak: float | None = None  # average per day
    orders_per_staff_hour: float | None = None  # the productivity target used
    staff_on_shift: float | None = None  # average at the peak hour
    staff_needed: int | None = None
    add_staff: int | None = Field(default=None, ge=0)  # 0: the staffing already covers it
    labour_days: int | None = Field(default=None, ge=0)  # trading days of the window with labour data (C-061)
    min_labour_days: int | None = None  # fewer labour days than this: no suggestion, `no_labour_data` (C-061)
    text_key: str  # peak.staffing.<add | ok | no_labour_data | no_orders>
    params: dict[str, Any] = {}


class PeakHoursScope(Contract):
    scope: ScreenScope
    branch_id: str | None = None
    status: PeakHoursStatus
    period: Period
    previous_period: Period | None = None  # null when fewer than 14 earlier trading days
    trading_days: int = Field(ge=0)
    busiest_hour: int | None = Field(default=None, ge=0, le=23)
    busiest_hour_share_pct: float | None = None  # % of the period's orders placed in that hour
    busiest_dow: int | None = Field(default=None, ge=0, le=6)
    busiest_dow_vs_avg_pct: float | None = None  # that weekday's orders per day vs the average day, %
    avg_orders_per_hour: float | None = None  # per trading hour (hours with orders)
    avg_orders_per_hour_vs_previous_pct: float | None = None
    heatmap: list[HeatCell] = []
    hours: list[HourBar] = []
    staffing: StaffingSuggestion | None = None


class PeakHoursResult(Contract):
    """POST /ai/results/peak-hours (C-047). Busy hours per branch and for the network over the last `window_days` final
    days against the `window_days` before, with a staffing suggestion where the POS-side labour hours exist. AI working
    numbers from the POS lines; prep time is not computed (no source): the design's prep figures stay empty."""

    contract_version: PeakHoursContractVersion = PEAK_HOURS_CONTRACT_VERSION
    run: EngineRun
    window_days: int
    scopes: list[PeakHoursScope]
    metric_source: str = "ai_working"
    data_origin: str = "unknown"


# ---------------------------------------------------------------- C-048: supplier price comparison
SUPPLIER_PRICE_CONTRACT_VERSIONS = ("supplier_prices.v1",)
SUPPLIER_PRICE_CONTRACT_VERSION: Final = "supplier_prices.v1"
SupplierPriceContractVersion = Annotated[str, *_open(SUPPLIER_PRICE_CONTRACT_VERSIONS, "supplier price version")]


class PricePoint(Contract):
    supplier_id: str
    effective_from: Day
    unit_cost: float


class SupplierOption(Contract):
    supplier_id: str
    name: str | None = None
    unit_cost: float  # the price in force on the snapshot's last day, per the item's unit
    effective_from: Day
    previous_unit_cost: float | None = None  # the supplier's own price before that one
    change_pct: float | None = None  # unit_cost vs previous_unit_cost
    gap: float | None = None  # money per unit above the lowest fresh price (0 for it); null for a stale price (C-058)
    gap_pct: float | None = None
    # C-058: the lowest FRESH price per the item's unit among comparable options, NOT a recommendation or "best
    # supplier": pack size, VAT, minimum order, lead time and payment terms are not compared (`not_compared`)
    is_cheapest: bool
    price_age_days: int | None = None  # the snapshot's last day minus effective_from
    stale: bool = False  # older than max_price_age_days: shown, never compared or used for a saving
    qty_bought: float | None = (
        None  # units bought from this supplier over the window (purchases), null: no purchase data
    )


class ItemPriceComparison(Contract):
    item_id: str
    name: str | None = None
    category: str | None = None
    unit: str | None = None
    comparable: bool  # false: one fresh price only, unit unknown or prices stale: nothing to compare
    not_comparable_reason: str | None = None  # single_supplier, stale_prices, unit_unknown (C-058)
    price_basis: str = "unit_price_only"  # C-058: lowest price per the item's unit; terms are not compared
    not_compared: list[str] = ["pack_size", "vat", "minimum_order", "lead_time", "payment_terms"]
    cheapest_supplier_id: str | None = None
    spread: float | None = None  # money per unit between the dearest and the cheapest option
    options: list[SupplierOption]
    history: list[PricePoint] = []  # every price change per supplier, oldest first, up to the snapshot's last day
    # the saving at the window's purchases if everything had been bought at the cheapest price: money, an estimate;
    # null when there is no purchase data for the item, or when nothing is found and part of it came from a supplier
    # without a fresh price (never a guess)
    estimated_saving: float | None = None


class SupplierPriceSummary(Contract):
    items: int = Field(ge=0)
    comparable_items: int = Field(ge=0)
    items_with_cheaper_option: int = Field(ge=0)
    estimated_saving: float | None = None  # sum over the items that have it; null if none has
    items_without_purchase_data: int = Field(ge=0)
    stale_prices: int = Field(default=0, ge=0)  # supplier prices older than max_price_age_days (C-058)


class SupplierPricesResult(Contract):
    """POST /ai/results/supplier-prices (C-048). The same item across suppliers (price in force on the snapshot's last
    day, the gap to the cheapest in money and %) and over time (every price change), with the estimated saving on the
    last `window_days` days of purchases where purchase data exists. Prices known on or before the last day only.
    Replace the previous document."""

    contract_version: SupplierPriceContractVersion = SUPPLIER_PRICE_CONTRACT_VERSION
    run: EngineRun
    currency: str
    window_days: int
    max_price_age_days: int = 90  # C-058: an older price is shown as stale and never compared
    summary: SupplierPriceSummary
    items: list[ItemPriceComparison]
    data_origin: str = "unknown"


# ---------------------------------------------------------------- C-049: POS vs ERP daily differences
RECON_CONTRACT_VERSIONS = ("reconciliation.v1",)
RECON_STATUSES = ("matched", "discrepancy", "pos_only", "erp_only", "pending")
RECON_HYPOTHESES = ("missing_pos_day", "missing_erp_day", "discounts", "systematic_ratio", "day_shift")
RECON_CONTRACT_VERSION: Final = "reconciliation.v1"
ReconContractVersion = Annotated[str, *_open(RECON_CONTRACT_VERSIONS, "reconciliation contract version")]
ReconStatus = Annotated[str, *_open(RECON_STATUSES, "reconciliation status")]
ReconHypothesisKind = Annotated[str, *_open(RECON_HYPOTHESES, "reconciliation hypothesis")]


class ReconHypothesis(Contract):
    """A probable cause of one day's difference: ALWAYS a hypothesis to verify, with the numbers behind it."""

    kind: ReconHypothesisKind
    rank: int = Field(ge=1)
    text_key: str  # reconciliation.hypothesis.<kind>
    params: dict[str, Any] = {}
    confidence: Confidence
    evidence: list[Evidence] = []
    label: Literal["hypothesis"] = "hypothesis"


class ReconDay(Contract):
    branch_id: str
    business_date: Day
    status: ReconStatus
    pos_net_sales: float | None = None  # null: the POS has no final day there (never zero)
    erp_net_sales: float | None = None
    difference: float | None = None  # ERP minus POS, money
    difference_pct: float | None = None  # of the POS figure
    hypotheses: list[ReconHypothesis] = []  # for a discrepancy or a one-sided day only


class ReconScope(Contract):
    scope: ScreenScope
    branch_id: str | None = None
    days_compared: int = Field(ge=0)
    pos_net_sales: float | None = None  # over the days both sides have
    erp_net_sales: float | None = None
    variance: float | None = None  # ERP minus POS
    variance_pct: float | None = None
    match_rate_pct: float | None = None  # matched days / days compared
    open_discrepancies: int = Field(ge=0)  # discrepancy and one-sided days (not the `pending` ones)
    pending_days: int = Field(default=0, ge=0)  # recent days the ERP may not have posted yet (C-062)
    oldest_open_days: int | None = None  # age in days of the oldest open one, at the snapshot's last day


class ReconciliationResult(Contract):
    """POST /ai/results/reconciliation (C-049). The POS (AI working numbers from the sales lines) against the ERP's
    daily sales (`erp-daily-sales`, a proposed .NET dataset) per branch and day over the last `window_days` days, with
    probable causes as hypotheses with evidence. A day is `matched` when the gap is within `tolerance_pct` of the POS
    figure (a documented default, `tolerance_source: default`). The AI resolves nothing: a person marks a
    discrepancy resolved in .NET. Replace the previous document."""

    contract_version: ReconContractVersion = RECON_CONTRACT_VERSION
    run: EngineRun
    currency: str
    window_days: int
    grace_days: int = Field(default=0, ge=0)  # the newest days that differ are `pending`, not discrepancies (C-062)
    tolerance_pct: float
    tolerance_source: Literal["default"] = "default"
    pos_source: str = "sales-lines"
    erp_source: str = "erp-daily-sales"
    scopes: list[ReconScope]
    days: list[ReconDay]
    data_origin: str = "unknown"


# ---------------------------------------------------------------- C-050: price elasticity and expected impact
ELASTICITY_CONTRACT_VERSIONS = ("price_elasticity.v1",)
ELASTICITY_STATUSES = ("estimated", "not_enough_data")
ELASTICITY_REASONS = ("few_days", "no_price_change", "unreliable_estimate", "no_sales", "multiple_testing")
ELASTICITY_CONTRACT_VERSION: Final = "price_elasticity.v1"
ElasticityContractVersion = Annotated[str, *_open(ELASTICITY_CONTRACT_VERSIONS, "price elasticity version")]
ElasticityStatus = Annotated[str, *_open(ELASTICITY_STATUSES, "elasticity status")]
ElasticityReason = Annotated[str, *_open(ELASTICITY_REASONS, "elasticity reason")]


IMPACT_CHECKS = ("sample", "price_change", "interval")
IMPACT_ASSUMPTIONS = (
    "price_effect_constant",  # the elasticity is the same at the suggested price
    "volume_of_last_period",  # units = the last `impact_days` days' volume
    "other_factors_unchanged",  # promotions, season, competitors and costs do not move
    "net_price_before_tax",  # prices are net of discounts and before tax
)
ImpactCheck = Annotated[str, *_open(IMPACT_CHECKS, "expected impact check")]
ImpactAssumption = Annotated[str, *_open(IMPACT_ASSUMPTIONS, "expected impact assumption")]


class ImpactConditions(Contract):
    """The validation an estimate must pass before an Expected Impact is published (C-053)."""

    min_days: int  # trading days with sales in the window
    min_price_spread_pct: float  # highest vs lowest price level held
    min_level_days: int  # each of at least two price levels held this many days (a real price change)
    max_interval_width: float  # the 95% range of the elasticity is no wider than this, and below zero


class ExpectedImpactInfo(Contract):
    """C-053: Expected Impact (money) is OFF by default (flag `BE_EXPECTED_IMPACT`). `off`: no suggestion and no
    money figure is published and screens must not show one. `on`: experimental, published only for estimates that pass
    `conditions`; `label` stays `experimental`."""

    status: Literal["off", "on"] = "off"
    label: Literal["experimental"] = "experimental"
    conditions: ImpactConditions | None = None


class PriceSuggestion(Contract):
    """Offered only where the estimate supports it: medium or high confidence AND the impact is positive at both ends of
    the elasticity's 95% range. A suggestion, never applied by the AI."""

    change_pct: float  # signed price move tested (the step in the direction that helps)
    suggested_price: float
    expected_impact: float  # money per `impact_days` days at the point estimate
    impact_low: float  # at the less favourable end of the range
    impact_high: float
    impact_basis: Literal["margin", "revenue"]  # margin when the unit cost is known, else revenue
    impact_days: int
    # C-053: what the money figure is. gross_profit = (price - unit cost) x units; revenue when the cost is unknown.
    measure: Literal["gross_profit", "revenue"] = "revenue"
    currency: str | None = None
    period: Period | None = None  # the days whose volume the figure is based on
    assumptions: list[ImpactAssumption] = []
    label: Literal["experimental"] = "experimental"


class ElasticityItem(Contract):
    branch_id: str
    product_id: str
    name: str | None = None
    status: ElasticityStatus
    reason: ElasticityReason | None = None  # why there is no estimate
    elasticity: float | None = None  # % change in units per 1% change in the net price (log-log, weekday-adjusted)
    ci_low: float | None = None
    ci_high: float | None = None
    q_value: float | None = None  # false-discovery-rate adjusted p-value across every product tested (C-065)
    confidence: Confidence | None = None
    days_used: int = Field(ge=0)
    price_min: float | None = None
    price_max: float | None = None
    current_price: float | None = None  # net price per unit over the last 28 days
    unit_cost: float | None = None
    suggestion: PriceSuggestion | None = None
    impact_checks_failed: list[ImpactCheck] = []  # C-053: why an estimate has no suggestion (flag on only)
    label: Literal["estimate"] = "estimate"


class ElasticitySummary(Contract):
    items: int = Field(ge=0)
    tests_run: int = Field(default=0, ge=0)  # products with an estimate to test (C-065)
    fdr_q: float | None = None  # an estimate is kept only when its q-value is at most this (C-065)
    estimated: int = Field(ge=0)
    suggestions: int = Field(ge=0)
    # sums of the suggestions' point impacts per impact_days, never mixed across bases: margin (the unit cost is
    # known) and revenue (it is not); null if there is none of that basis
    expected_impact: float | None = None
    expected_impact_revenue_only: float | None = None
    impact_days: int


class PriceElasticityResult(Contract):
    """POST /ai/results/price-elasticity (C-050). Per branch and product: the price elasticity of units sold estimated
    from the product's own price history (net price per unit, `window_days` days, weekday-adjusted log-log), with a 95%
    range and a confidence level, and the Expected Impact (money) of a small price move where the estimate supports it.
    Otherwise `not_enough_data` with the reason, never a placeholder. Estimates, not promises. Replace the previous
    document."""

    contract_version: ElasticityContractVersion = ELASTICITY_CONTRACT_VERSION
    run: EngineRun
    currency: str
    window_days: int
    step_pct: float
    summary: ElasticitySummary
    expected_impact: ExpectedImpactInfo = ExpectedImpactInfo()  # C-053
    items: list[ElasticityItem]
    metric_source: str = "ai_working"
    data_origin: str = "unknown"


# ---------------------------------------------------------------- C-051: AI strategic assessment per branch
ASSESSMENT_CONTRACT_VERSIONS = ("strategic_assessment.v1",)
ASSESSMENT_HEADLINES = ("attention_needed", "steady", "limited_information", "partial")
ASSESSMENT_SECTIONS = ("attention", "opportunities", "outlook")
ASSESSMENT_CONTRACT_VERSION: Final = "strategic_assessment.v1"
AssessmentContractVersion = Annotated[str, *_open(ASSESSMENT_CONTRACT_VERSIONS, "assessment contract version")]
AssessmentHeadline = Annotated[str, *_open(ASSESSMENT_HEADLINES, "assessment headline")]
AssessmentSectionKind = Annotated[str, *_open(ASSESSMENT_SECTIONS, "assessment section")]


class AssessmentSection(Contract):
    kind: AssessmentSectionKind
    lines: list[SummaryLine] = []


class AssessmentScope(Contract):
    scope: ScreenScope
    branch_id: str | None = None
    # attention_needed: a critical alert or an open POS vs ERP difference; limited_information: only alerts were
    # available; else steady
    # partial (C-052): nothing critical was found but a key input (alerts for this scope, forecast screen, menu
    # engineering, POS vs ERP) is missing: no overall conclusion, `inputs_missing` says what
    headline: AssessmentHeadline
    sections: list[AssessmentSection]
    alerts_status: str | None = None
    inputs_missing: list[str] = []


class StrategicAssessmentResult(Contract):
    """POST /ai/results/strategic-assessments (C-051). A short assessment per branch and for the tenant, built ONLY from
    the result documents this run published (alerts, forecast screen, menu engineering, peak hours, supplier prices,
    reconciliation, price elasticity, occasion plans): no number of its own, each line names its source. A result whose
    delivery failed is left out (`sources` lists what was used). Replace the previous document."""

    contract_version: AssessmentContractVersion = ASSESSMENT_CONTRACT_VERSION
    run: EngineRun
    period: Period
    sources: list[SummarySource]
    sources_missing: list[SourceMissing] = []  # C-052
    completeness: Completeness = "partial"
    scopes: list[AssessmentScope]
    data_origin: str = "unknown"
