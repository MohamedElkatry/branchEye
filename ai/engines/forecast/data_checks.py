"""Per-branch data checks the Forecast engine runs before it forecasts (or backtests) a series.

The snapshot quality gate (data/quality.py) already blocks broken data for every engine. These checks decide
whether ONE branch's daily history is fit to forecast, and classify every day so a model learns only from
days we can trust. Missing POS data is never read as a closure, and timestamps alone never mark a day partial.

Day with sales lines:
    partial          sales after the source's last complete day (data_until), or a short trading day with very
                     low sales, judged against DECLARED opening hours on a day the source confirms complete
    negative_net_sales  lines exist and the net total is below 0                      -> not used
    zero_net_activity   lines exist and the net total is exactly 0                     -> not used
    These two are INFERRED FROM AMOUNTS (classification_basis = inferred_from_amounts): the sales contract has
    no refund or void flags, so they say nothing about why (refunds, voids, discounts). Amounts are never changed.
    normal           everything else                                                  -> train + score
Day without sales lines:
    closed           a DECLARED closure: a closure date known at that point in time, or a declared weekly
                     closed day                                                       -> forecast 0, not scored
    zero_sales       a genuine zero: declared open (opening hours, not declared closed) and the source confirms
                     the day is complete (on or before data_until)                    -> train + score, value 0
    missing          anything else: no data and no confirmation                       -> not used
A weekday that is usually empty is only REPORTED as possibly closed; its days stay `missing` (or `zero_sales`).

Every rule looks only at the history it is given and at closures known by `as_of`, so the same function is
safe inside a backtest fold. Thresholds and reasons: docs/FORECAST_ENGINE.md.
"""

from __future__ import annotations

import hashlib
import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date
from typing import Literal

import numpy as np
import pandas as pd

from contracts import failures
from contracts.results import ForecastDataChecks, ForecastDayCounts
from engines.forecast.closures import BranchMeta, overnight

MIN_OBSERVED_DAYS = 14  # two of each weekday: the least a weekly-seasonal baseline needs
MIN_DAYS_FOR_MODELS = 56  # below this, only baselines are used (F2 onwards)
MAX_OPEN_DAYS_WITHOUT_SALES = 7  # confirmed open + complete days with nothing usable: closed or not syncing
# F7: a branch whose last known day is this many days (the forecast horizon, backtest.HORIZON_DAYS) or more before
# the cutoff would forecast only days that are already past: excluded. Shorter lags still forecast from their cutoff.
MAX_DAYS_BEHIND = 14
MISSING_WARN_PCT = 20.0
OUTLIER_Z = 5.0  # robust z-score against the same weekday
MIN_PER_WEEKDAY_FOR_OUTLIERS = 4
POSSIBLY_CLOSED_SHARE = 0.8  # a weekday empty in >= 80% of its recent weeks is reported as possibly closed
MIN_WEEKS_FOR_CLOSURE = 4
CLOSURE_LOOKBACK_WEEKS = 8
PARTIAL_SALES_SHARE = 0.5  # short trading day: sales under half of the recent same-weekday median ...
PARTIAL_HOURS_SHORT = 3  # ... and it opened 3+ hours late or stopped 3+ hours early (declared hours)
# step 2b cleaning, OFF by default (BE_FORECAST_CLEANING=1 turns it on): flags from canonical values, earlier days
# only. On the dev benchmarks it improved WAPE but worsened relative MASE on both datasets, so it failed the accuracy
# bar (docs/review/FORECAST_REVIEW_1.md, plan section 11.2)
CLEANING_PART_NAMES = frozenset({"outlier", "outlier_low", "shift", "promotion"})  # outlier_low: drops only


def cleaning_enabled(env: dict[str, str] | os._Environ[str]) -> bool:
    return env.get("BE_FORECAST_CLEANING", "0") == "1"


def parse_cleaning_parts(text: str) -> tuple[str, ...]:
    """Which cleaning parts run (dev experiments): comma-separated names, validated (a typo never runs nothing)."""
    parts = tuple(sorted({p.strip() for p in text.split(",") if p.strip()}))
    if unknown := set(parts) - CLEANING_PART_NAMES:
        raise ValueError(f"unknown cleaning parts {sorted(unknown)}; known: {sorted(CLEANING_PART_NAMES)}")
    return parts


CLEANING = cleaning_enabled(os.environ)
CLEANING_PARTS = parse_cleaning_parts(os.getenv("BE_FORECAST_CLEANING_PARTS", "outlier,shift,promotion"))
OUTLIER_TRAIN_Z = 3.5  # robust z against the same weekday's previous 8 normal days -> not used for training
OUTLIER_WEEKS = 8
OUTLIER_SPREAD_FLOOR = 0.05  # spread at least 5% of the level: small samples of ordinary noise are not outliers
SHIFT_RATIO = 0.35  # a lasting level change of more than 35% ...
SHIFT_AFTER_DAYS, SHIFT_BEFORE_DAYS = 28, 56  # ... median of 28 days after vs 56 days before ...
SHIFT_SHARP_DAYS = 14  # ... that also shows between the 14 days just before and after (abrupt, not growth)
SHIFT_MIN_FOLLOWING = 56  # ... with at least 56 days after it: models train from the shift on
PROMO_SHARE_FACTOR, PROMO_SHARE_MIN = 3.0, 0.10  # discount share 3x its usual level and at least 10 points over

DayClass = Literal[
    "normal",
    "zero_sales",
    "missing",
    "closed",
    "partial",
    "zero_net_activity",
    "negative_net_sales",
    "outlier",
    "pre_shift",
    "promotion",
]
DAY_CLASSES: tuple[DayClass, ...] = (
    "normal",
    "zero_sales",
    "missing",
    "closed",
    "partial",
    "zero_net_activity",
    "negative_net_sales",
    "outlier",
    "pre_shift",
    "promotion",
)
USABLE: tuple[DayClass, ...] = ("normal", "zero_sales")  # days a model may learn from and be scored on
Status = Literal["forecast", "short_history", "excluded"]


@dataclass
class BranchCheck:
    status: Status
    checks: ForecastDataChecks
    day_class: pd.Series  # date -> DayClass, first sale .. cutoff
    reasons: list[str] = field(default_factory=list)  # why excluded / short history
    warnings: list[str] = field(default_factory=list)  # forecast still made

    def usable(self, frame: pd.DataFrame) -> pd.Series:
        """date -> value of the days a model may learn from (normal days and genuine zeros)."""
        return usable_values(frame, self.day_class)


def usable_values(frame: pd.DataFrame, day_class: pd.Series) -> pd.Series:
    """date -> value of the USABLE days in `day_class`. A genuine zero has no lines (value NaN), so it is 0."""
    values = frame["value"].reindex(day_class.index).fillna(0.0)
    return values[day_class.isin(USABLE)]


def branch_frame(
    branch_daily: pd.DataFrame,
    sales: pd.DataFrame | None,
    branch_id: str,
    target: str = "net_sales",
    meta: BranchMeta | None = None,
) -> pd.DataFrame:
    """date -> value, lines, positive_amount, negative_amount, first_hour, last_hour for one branch.

    Days without sales lines have value NaN and lines 0. positive_amount / negative_amount are the sums of the
    lines with a positive / negative net_amount, unchanged (negative_amount keeps its sign); they are not
    labelled refunds because the contract has no refund flag. All dates and hours are the branch's local values
    as the contract delivers them; nothing is converted. For a branch open past midnight, sales before its
    opening hour belong to the previous evening, so their hour counts as 24+ (01:00 -> 25)."""
    rows = branch_daily[branch_daily["branch_id"].astype(str) == str(branch_id)]
    s = rows.set_index(pd.to_datetime(rows["business_date"]))[target].astype(float).sort_index()
    s = s[~s.index.duplicated(keep="last")]
    cols = ["value", "lines", "positive_amount", "negative_amount", "first_hour", "last_hour"]
    if s.empty:
        return pd.DataFrame({c: pd.Series(dtype=float) for c in cols})
    frame = pd.DataFrame({"value": s}).reindex(pd.date_range(s.index.min(), s.index.max(), freq="D"))
    frame["lines"] = (~frame["value"].isna()).astype(float)  # without line detail: a sales day has lines
    frame["positive_amount"] = frame["value"].clip(lower=0)
    frame["negative_amount"] = frame["value"].clip(upper=0)
    frame["first_hour"] = np.nan
    frame["last_hour"] = np.nan
    if sales is not None and not sales.empty:
        b = sales[sales["branch_id"].astype(str) == str(branch_id)]
        day = pd.to_datetime(b["business_date"])
        amount = b["net_amount"].astype(float)
        frame["lines"] = amount.groupby(day).size().reindex(frame.index).fillna(0.0)
        frame["positive_amount"] = amount.clip(lower=0).groupby(day).sum().reindex(frame.index).fillna(0.0)
        frame["negative_amount"] = amount.clip(upper=0).groupby(day).sum().reindex(frame.index).fillna(0.0)
        if "hour" in b.columns:
            hour = b["hour"].astype(float)
            if overnight(meta):
                assert meta is not None and meta.opens_hour is not None
                hour = hour.where(hour >= meta.opens_hour, hour + 24)
            hours = hour.groupby(day).agg(["min", "max"])
            first = hours["min"]
            if meta is not None and meta.opens_hour is not None:  # F12: a sale before the declared opening (a test
                trading = hour[hour >= meta.opens_hour]  # sale, a prep order) does not hide a late start
                first = trading.groupby(day[trading.index]).min().reindex(first.index).fillna(first)
            frame["first_hour"] = first.reindex(frame.index)
            frame["last_hour"] = hours["max"].reindex(frame.index)
        if "discount" in b.columns:  # the source carries discounts: per-day total, for the promotion flag
            frame["discount"] = b["discount"].astype(float).groupby(day).sum().reindex(frame.index).fillna(0.0)
            return frame[[*cols, "discount"]]
    return frame[cols]


def outlier_dates(series: pd.Series, z: float = OUTLIER_Z) -> list[date]:
    """Days far from the median of the same weekday (median / MAD). Weekdays with too few days are skipped."""
    s = series.dropna()
    found: list[date] = []
    for _, g in s.groupby(s.index.day_of_week):
        if len(g) < MIN_PER_WEEKDAY_FOR_OUTLIERS:
            continue
        med = g.median()
        # floor the spread at 1% of the level, so a weekday with identical values still flags a huge day
        mad = max(float(np.median(np.abs(g - med))) * 1.4826, 0.01 * abs(float(med)))
        if mad <= 0:
            continue
        found.extend(d.date() for d in g.index[np.abs(g - med) / mad > z])
    return sorted(found)


def possibly_closed_weekdays(day_class: pd.Series, declared: frozenset[int] = frozenset()) -> list[int]:
    """Weekdays (0 = Monday) with no sales in most of their recent weeks, confirmed by the source or not. REPORTED only:
    a weekday is never treated as closed unless .NET declares it, because an empty POS day can also be a sync gap."""
    empty = day_class.isin(("missing", "zero_sales"))
    out = []
    for wd, g in empty.groupby(day_class.index.day_of_week):
        recent = g.iloc[-CLOSURE_LOOKBACK_WEEKS:]
        if wd not in declared and len(recent) >= MIN_WEEKS_FOR_CLOSURE and recent.mean() >= POSSIBLY_CLOSED_SHARE:
            out.append(int(wd))
    return out


def classify_days(
    frame: pd.DataFrame, cutoff: date, meta: BranchMeta | None = None, as_of: date | None = None
) -> pd.Series:
    """date -> DayClass for every day from the first sale to `cutoff`.

    Uses only data up to `cutoff` and closures known by `as_of` (None = everything in `meta`). The partial-day
    rule compares a day only with EARLIER days, so classification never looks ahead."""
    meta = meta or BranchMeta()
    end = pd.Timestamp(cutoff)
    f = frame[frame.index <= end]
    if f.empty:
        return pd.Series(dtype=object)
    f = f.reindex(pd.date_range(f.index.min(), end, freq="D"))  # silent days up to the cutoff
    f["lines"] = f["lines"].fillna(0.0)
    v = f["value"]
    days = pd.Series(f.index, index=f.index)
    weekday = pd.Series(f.index.day_of_week, index=f.index)
    has_lines = f["lines"] > 0
    closed_dates = {pd.Timestamp(d) for d in meta.closed_dates(as_of)}
    declared_closed = weekday.isin(list(meta.closed_weekdays)) | days.isin(list(closed_dates))
    complete = (days <= pd.Timestamp(meta.data_until)) if meta.data_until else pd.Series(False, index=f.index)

    cls = pd.Series("normal", index=f.index, dtype=object)
    # days without lines: declared closed, a genuine zero, or missing
    cls[~has_lines] = "missing"
    cls[~has_lines & meta.has_declared_hours & ~declared_closed & complete] = "zero_sales"
    cls[~has_lines & declared_closed] = "closed"
    # days with lines
    cls[has_lines & (v == 0)] = "zero_net_activity"
    cls[has_lines & (v < 0)] = "negative_net_sales"
    if meta.data_until is not None:
        cls[has_lines & ~complete] = "partial"  # the source has not finished this day

    # a short trading day with very low sales: only with declared hours, on a day the source confirms complete
    if meta.has_declared_hours and meta.data_until is not None:
        assert meta.opens_hour is not None and meta.closes_hour is not None
        opens, closes = meta.opens_hour, meta.closes_hour + (24 if overnight(meta) else 0)
        usable = v.where(cls == "normal")
        prior = usable.groupby(weekday).transform(lambda x: x.shift(1).rolling(4, min_periods=2).median())
        short = ((f["first_hour"] - opens) >= PARTIAL_HOURS_SHORT) | ((closes - f["last_hour"]) >= PARTIAL_HOURS_SHORT)
        low = v < PARTIAL_SALES_SHARE * prior
        cls[(cls == "normal") & complete & short & low] = "partial"
    return _clean(f, cls, weekday) if CLEANING else cls


def _clean(f: pd.DataFrame, cls: pd.Series, weekday: pd.Series) -> pd.Series:
    """Step 2b: flag promotion days, outliers and the days before a lasting level shift, from canonical values.
    Promotion and outlier flags compare a day with EARLIER days only. The level shift is judged on every day up to
    the cutoff (point in time with respect to the cutoff, not the day): a past day becomes pre_shift once enough
    days after a shift have arrived. Flagged days are not used for training or the engine's own scoring, but count
    as data present (gap rules, training cutoff) and are reported."""
    cls = cls.copy()
    v = f["value"]
    if "discount" in f.columns and "promotion" in CLEANING_PARTS:  # only when the source carries discounts
        share = f["discount"] / f["positive_amount"].where(f["positive_amount"] > 0)
        usual = share.where(cls == "normal").shift(1).rolling(SHIFT_BEFORE_DAYS, min_periods=14).median()
        promo = (share > PROMO_SHARE_FACTOR * usual) & (share > usual + PROMO_SHARE_MIN)
        cls[(cls == "normal") & promo] = "promotion"
    # a lasting level shift first, so the weeks after a reopening are judged against the new level, not the old one
    level = v.where(cls == "normal")
    after = level[::-1].rolling(SHIFT_AFTER_DAYS, min_periods=SHIFT_AFTER_DAYS // 2).median()[::-1]
    before = level.shift(1).rolling(SHIFT_BEFORE_DAYS, min_periods=SHIFT_BEFORE_DAYS // 2).median()
    latest = level.iloc[-SHIFT_AFTER_DAYS:].median()  # the shift must still hold at the end
    ratio = np.log(after / before)
    # abrupt: the change also shows between the SHIFT_SHARP_DAYS just before and just after (steady growth doesn't)
    near_after = level[::-1].rolling(SHIFT_SHARP_DAYS, min_periods=SHIFT_SHARP_DAYS // 2).median()[::-1]
    near_before = level.shift(1).rolling(SHIFT_SHARP_DAYS, min_periods=SHIFT_SHARP_DAYS // 2).median()
    sharp = np.log(near_after / near_before)
    lasting = (
        (ratio > np.log1p(SHIFT_RATIO)) & (sharp > np.log1p(SHIFT_RATIO)) & (latest > (1 + SHIFT_RATIO) * before)
    ) | ((ratio < np.log1p(-SHIFT_RATIO)) & (sharp < np.log1p(-SHIFT_RATIO)) & (latest < (1 - SHIFT_RATIO) * before))
    room = level.index <= level.index[-1] - pd.Timedelta(days=SHIFT_MIN_FOLLOWING - 1)
    candidates = lasting & room
    if candidates.any() and "shift" in CLEANING_PARTS:
        run_id = (candidates != candidates.shift()).cumsum()
        last_run = candidates[candidates & (run_id == run_id[candidates].iloc[-1])].index
        shift = ratio[last_run].abs().idxmax()  # the sharpest change within the latest run
        cls[(cls.index < shift) & cls.isin(["normal", "promotion"])] = "pre_shift"

    normal = v.where(cls == "normal")
    med = normal.groupby(weekday).transform(
        lambda x: x.shift(1).rolling(OUTLIER_WEEKS, min_periods=MIN_PER_WEEKDAY_FOR_OUTLIERS).median()
    )
    mad = (
        (normal - med)
        .abs()
        .groupby(weekday)
        .transform(lambda x: x.shift(1).rolling(OUTLIER_WEEKS, min_periods=MIN_PER_WEEKDAY_FOR_OUTLIERS).median())
    )
    spread = np.maximum(1.4826 * mad, OUTLIER_SPREAD_FLOOR * med.abs())
    far = (v - med).abs() / spread > OUTLIER_TRAIN_Z
    if "outlier" in CLEANING_PARTS:
        cls[(cls == "normal") & far] = "outlier"
    elif "outlier_low" in CLEANING_PARTS:  # drops only (near-closures, sync gaps): high spikes are real demand
        cls[(cls == "normal") & far & (v < med)] = "outlier"
    return cls


def open_days_without_sales(day_class: pd.Series, meta: BranchMeta, cutoff: date) -> int:
    """Days after the last USABLE day that are open (declared hours, not declared closed) and complete (on or
    before data_until, else the source's last observed day). A genuine zero (`zero_sales`) is a usable
    observation, not an absence of data, so it resets the count: only days with nothing usable (missing,
    zero-net, negative-net, partial) build a gap. Whether the completeness is CONFIRMED is
    meta.completeness_confirmed: only then may the caller exclude the branch."""
    usable = day_class.index[day_class.isin((*USABLE, *FLAGGED))]  # a flagged day still has sales
    complete_until = meta.complete_until
    if not len(usable) or not meta.has_declared_hours or complete_until is None:
        return 0
    after = day_class.index[(day_class.index > usable.max()) & (day_class.index <= pd.Timestamp(cutoff))]
    return sum(1 for d in after if d.date() <= complete_until and not meta.is_declared_closed(d.date()))


def check_branch(
    frame: pd.DataFrame, cutoff: date, meta: BranchMeta | None = None, as_of: date | None = None
) -> BranchCheck:
    """Decide whether a branch can be forecast from its history up to `cutoff` (the shared training cutoff)."""
    meta = meta or BranchMeta()
    cls = classify_days(frame, cutoff, meta, as_of)
    values = frame["value"].reindex(cls.index)
    counts = ForecastDayCounts(**{c: int((cls == c).sum()) for c in DAY_CLASSES})
    total = len(cls)
    sold = values[frame["lines"].reindex(cls.index).fillna(0) > 0]
    usable_days = cls.index[cls.isin(USABLE)]
    negative = frame["negative_amount"].reindex(cls.index).fillna(0.0)
    possibly_closed = possibly_closed_weekdays(cls, meta.closed_weekdays) if total else []
    checks = ForecastDataChecks(
        first_date=cls.index.min().date() if total else None,
        last_sale_date=sold.index.max().date() if not sold.empty else None,
        last_usable_date=usable_days.max().date() if len(usable_days) else None,
        total_days=total,
        day_counts=counts,
        missing_pct=round(counts.missing / total * 100, 2) if total else 0.0,
        negative_line_days=int((negative < 0).sum()),
        negative_line_amount=round(float(negative.sum()), 2),
        outlier_dates=outlier_dates(values[cls.isin(["normal", "outlier"])]),
        declared_closed_weekdays=sorted(meta.closed_weekdays),
        possibly_closed_weekdays=possibly_closed,
        partial_dates=[d.date() for d in cls.index[cls == "partial"]],
        completeness_basis=meta.completeness_basis,
    )
    reasons: list[str] = []
    warnings: list[str] = []
    usable_n = counts.normal + counts.zero_sales
    if usable_n < MIN_OBSERVED_DAYS:
        reasons.append(f"only {usable_n} usable days; need at least {MIN_OBSERVED_DAYS}")
    # F7, in OPEN days from the last day with KNOWN SALES (usable, or set aside by the cleaning: a lasting drop is still
    # trading; a declared closed day is known but says nothing about trading), against the source's own confirmed
    # date when there is one, else against the tenant's present (meta.tenant_until), never the snapshot's last day
    # alone: one future-dated line moves that (reviews of 22 and 23 Dec 2026)
    trading = cls.index[cls.isin(TRADING)]
    last_learn = trading.max().date() if len(trading) else None
    present = meta.tenant_until or cutoff
    behind_unconfirmed = 0
    if last_learn is not None and meta.data_until is not None:
        reference = min(cutoff, meta.data_until)
        if (behind := open_days_after(last_learn, reference, meta, as_of)) >= MAX_DAYS_BEHIND:
            reasons.append(
                f"the last day with known sales ({last_learn}) is {behind} open days before the source's confirmed "
                f"{reference}: no sales since"
            )
        elif meta.tenant_until is not None and (lag := (meta.tenant_until - meta.data_until).days) >= MAX_DAYS_BEHIND:
            reasons.append(
                f"the source confirms data only until {meta.data_until}, {lag} days behind the tenant's other "
                f"branches ({meta.tenant_until}): every forecast day would already be past"
            )
    elif last_learn is not None and (behind := open_days_after(last_learn, present, meta, as_of)) >= MAX_DAYS_BEHIND:
        behind_unconfirmed = behind  # unconfirmed: a warning and `stale`, like the gap rule below, never an exclusion
    gap = open_days_without_sales(cls, meta, cutoff)
    stale = gap > MAX_OPEN_DAYS_WITHOUT_SALES
    if stale and meta.completeness_confirmed:
        reasons.append(f"no usable sales on the last {gap} confirmed open days")
    if reasons:
        checks.quality_status = "excluded"
        return BranchCheck("excluded", checks, cls, reasons)

    if checks.missing_pct > MISSING_WARN_PCT:
        warnings.append(f"{checks.missing_pct}% of days have no sales and no confirmation")
    if possibly_closed:
        warnings.append(
            f"weekdays {possibly_closed} are usually empty: possibly closed, but not declared, so "
            "their forecast is not a reliable demand figure"
        )
    if counts.zero_net_activity or counts.negative_net_sales:
        warnings.append(
            f"{counts.zero_net_activity} zero-net and {counts.negative_net_sales} negative-net days "
            "(inferred from amounts, not used)"
        )
    if counts.partial:
        warnings.append(f"{counts.partial} partial days (not used)")
    if checks.outlier_dates:
        warnings.append(
            f"{len(checks.outlier_dates)} unusual days "
            + ("(cleaning on: flagged ones left out of training)" if CLEANING else "(kept, not removed)")
        )
    if flagged := int(cls.isin(FLAGGED).sum()):
        warnings.append(f"{flagged} days left out of training by the cleaning (outlier, pre-shift, promotion)")
    if meta.completeness_basis == "unknown":
        warnings.append("source completeness unknown: zero-sales days cannot be confirmed")
    if behind_unconfirmed:
        warnings.append(
            f"possibly stopped: the last day with known sales ({last_learn}) is {behind_unconfirmed} open days before "
            f"the tenant's latest day ({present}), but the source does not confirm completeness, so it is not excluded"
        )
    if stale:  # only the source's own data_until can confirm this branch's data is complete
        warnings.append(
            f"possibly stale: no usable sales on the last {gap} open days, but the source has not "
            "confirmed this branch's data is complete (no data_until), so it is not excluded"
        )
    checks.quality_status = "stale" if stale or behind_unconfirmed else "warning" if warnings else "ok"
    if usable_n < MIN_DAYS_FOR_MODELS:
        return BranchCheck(
            "short_history",
            checks,
            cls,
            [f"{usable_n} usable days; models need {MIN_DAYS_FOR_MODELS}, baseline only"],
            warnings,
        )
    return BranchCheck("forecast", checks, cls, [], warnings)


FLAGGED: tuple[DayClass, ...] = ("outlier", "pre_shift", "promotion")  # step 2b: data present, not trained on
KNOWN: tuple[DayClass, ...] = (*USABLE, "closed", *FLAGGED)  # days whose sales are known (or declared 0)
TRADING: tuple[DayClass, ...] = (*USABLE, *FLAGGED)  # F7: known sales, evidence the branch still trades


def tenant_until(last_sold: Mapping[str, date], metas: Mapping[str, BranchMeta], cap: date) -> date | None:
    """F7's reference for "behind": the tenant's present, the latest last-sold day over its branches, each capped at
    its own source's data_until (a later line is not confirmed) and at `cap` (the day after the snapshot was taken: a
    line dated later is a wrong device clock). One stray future-dated line therefore puts no branch behind, while a
    branch or a source that fell behind the others still shows (code review, 23 Dec 2026). None without a sold day."""
    days = []
    for branch_id, day in last_sold.items():
        meta = metas.get(branch_id)
        if meta is not None and meta.data_until is not None:
            day = min(day, meta.data_until)
        days.append(min(day, cap))
    return max(days) if days else None


def open_days_after(day: date, until: date, meta: BranchMeta, as_of: date | None = None) -> int:
    """Days after `day` up to `until` that are not declared closed: a declared closure never makes a branch look
    stopped, and a declared closed weekday never makes it look recent."""
    if until <= day:
        return 0
    span = pd.date_range(pd.Timestamp(day) + pd.Timedelta(days=1), pd.Timestamp(until), freq="D")
    return sum(1 for d in span if not meta.is_declared_closed(d.date(), as_of))


CHECK_FAILED = "forecast failed: DATA_CHECK_FAILED"  # starts with engine.FAILED: counted as a failed branch


def safe_check_branch(
    frame: pd.DataFrame, cutoff: date, meta: BranchMeta | None = None, branch_id: str = ""
) -> BranchCheck:
    """check_branch, where an unexpected error in one branch's own check excludes that branch with the reason, and
    the run goes on with the others (launch audit A1: the check ran before safe_forecast_branch's isolation, and
    again inside its handler, so one malformed branch failed the tenant). Serial and parallel alike. The reason is
    the code and the exception type only; the message and traceback go to the log (contracts/failures.py)."""
    try:
        return check_branch(frame, cutoff, meta)
    except Exception as exc:  # noqa: BLE001 (reported on the branch; every branch failing still fails the engine)
        text = failures.describe("DATA_CHECK_FAILED", exc, f"branch_id={branch_id}")
        return BranchCheck(
            status="excluded",
            checks=ForecastDataChecks(quality_status="excluded"),
            day_class=pd.Series(dtype=object),
            reasons=[f"forecast failed: {text}"],
        )


def trained_cutoff(day_class: pd.Series, fallback: date) -> date:
    """The last day a model learns from: the last usable or declared-closed day. Days after it (not arrived yet,
    partial, unusable) are forecast, never filled in from earlier weeks. `fallback` when no day is known."""
    known = day_class.index[day_class.isin(KNOWN)]
    return known.max().date() if len(known) else fallback


def history_hash(frame: pd.DataFrame, day_class: pd.Series, cutoff: date | None = None) -> str:
    """sha256 of the exact (date, value, day class) history a model was trained on: every day up to `cutoff`
    (default: all of `day_class`). Days after the cutoff are not training data, so they are not hashed."""
    if cutoff is not None:
        day_class = day_class[day_class.index <= pd.Timestamp(cutoff)]
    values = frame["value"].reindex(day_class.index)
    text = "\n".join(
        f"{d.date().isoformat()},{'' if pd.isna(v) else round(float(v), 4)},{c}"
        for (d, v), c in zip(values.items(), day_class.to_numpy(), strict=True)
    )
    return hashlib.sha256(text.encode()).hexdigest()
