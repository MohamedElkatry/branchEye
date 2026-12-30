"""Data quality gate. Engines only run on a snapshot whose critical checks pass.

Two levels:
  - errors   (critical) block every engine: broken contracts, duplicate keys, orphan products/branches,
             line totals that don't add up, recipe units that don't match item units.
  - warnings are reported to .NET and users, engines still run: missing days, prices that differ from the
             price list, inventory that does not balance, suppliers slower than their stated lead time...
Every check is also recorded in QualityReport.checks (name, status, detail) for the run report.
The rules were found and proven in notebooks/01_data_engineering.ipynb.
"""

from __future__ import annotations

import types
import typing
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime, time

import pandas as pd
from pydantic import ValidationError

from contracts import failures
from contracts.data import DATASETS, Capabilities, money_currency
from data.marts import inventory_balance, is_urgent, theoretical_usage

KEYS = {
    "branches": ["branch_id"],
    "products": ["product_id"],
    "sales-lines": ["line_id"],
    "orders": ["order_id"],
    "items": ["item_id"],
    "suppliers": ["supplier_id"],
    # natural keys (Phase 1 item 6): one row per key, or totals are counted twice
    "labour-hours": ["business_date", "branch_id", "hour"],
    "stock-counts": ["count_date", "branch_id", "item_id"],
    "item-prices": ["item_id", "supplier_id", "effective_from"],
    "erp-daily-sales": ["branch_id", "business_date"],
}
# Tables where two real rows can share the natural key (split invoices; two waste entries for the same item, reason
# and day; a PO delivering one item on two dates; a recipe listing an item twice): a duplicate is a warning, since
# the rows are summed, not a block.
WARN_KEYS = {
    "expenses": ["month", "branch_id", "account_code"],
    "waste": ["waste_date", "branch_id", "item_id", "reason"],
    "purchases": ["po_number", "item_id"],
    "bom": ["product_id", "item_id"],
    "alert-thresholds": ["alert_type", "branch_id"],  # C-040: the last row wins
}
SETTINGS = frozenset({"alert-thresholds"})  # tenant settings, checked but never blocking (C-040)


def setting_flag(v: object) -> bool | None:
    """A setting's on/off value as sent: a bool, 0/1, or text ("false" is off, not a truthy string); None if empty."""
    if v is None or _is_missing(v):
        return None
    return v.strip().lower() in ("true", "1", "yes") if isinstance(v, str) else bool(v)


def normalize_setting(name: str, df: pd.DataFrame) -> pd.DataFrame:
    """A setting table in its contract's columns and types (C-040). A value of the wrong type becomes empty, which
    the consumer leaves out with a warning, so the table can neither crash the gate nor stop the snapshot being
    saved (Parquet refuses a column of mixed types)."""
    model = DATASETS[name]
    out = df.reindex(columns=list(model.model_fields)).astype(object)
    for col, info in model.model_fields.items():
        kind = typing.get_args(info.annotation) or (info.annotation,)
        if float in kind:
            out[col] = pd.to_numeric(out[col], errors="coerce").astype(float)
        elif bool in kind:  # a list, not .map: map turns None into NaN next to other values
            out[col] = pd.Series([setting_flag(v) for v in out[col]], index=out.index, dtype=object)
        elif datetime in kind:
            out[col] = pd.to_datetime(out[col], errors="coerce", utc=True, format="mixed")
        else:
            texts = [None if v is None or _is_missing(v) else str(v) for v in out[col]]
            out[col] = pd.Series(texts, index=out.index, dtype=object)
    return out


def _is_missing(v) -> bool:
    try:
        return bool(pd.isna(v))
    except (TypeError, ValueError):
        return False


@dataclass
class QualityReport:
    errors: list[str] = field(default_factory=list)  # critical: block engines
    warnings: list[str] = field(default_factory=list)  # shown to users, engines still run
    checks: list[dict] = field(default_factory=list)  # every business check: name, status, detail

    @property
    def passed(self) -> bool:
        return not self.errors

    def record(self, name: str, ok: bool, detail: str = "", critical: bool = False) -> None:
        status = "passed" if ok else ("error" if critical else "warning")
        if ok and detail.startswith("!"):  # "!..." = text that only makes sense when the check fails
            detail = ""
        detail = detail.lstrip("!")
        self.checks.append({"check": name, "status": status, "detail": detail})
        if not ok:
            (self.errors if critical else self.warnings).append(f"{name}: {detail}" if detail else name)


def _base_type(annotation) -> type | None:
    """`float | None` -> float; `str` -> str; Literal/list/dict -> None (not type-checked here)."""
    if isinstance(annotation, types.UnionType) or typing.get_origin(annotation) is typing.Union:
        args = [a for a in typing.get_args(annotation) if a is not type(None)]
        return _base_type(args[0]) if len(args) == 1 else None
    return annotation if annotation in (int, float, str, bool, date, datetime, time) else None


_TIME = r"^\d{2}:\d{2}(:\d{2}(\.\d+)?)?$"


def parse_dates(s: pd.Series) -> pd.Series:
    """Dates without a zone; a value that is not a date becomes NaT, and values in different zones never raise."""
    return pd.to_datetime(s, errors="coerce", format="mixed", utc=True).dt.tz_localize(None)


def check_types(name: str, df: pd.DataFrame, report: QualityReport) -> None:
    """Vectorised type check of EVERY row (the per-row Pydantic check below only samples).

    A bad value deep in the file must be reported as a data error, never crash a later step.
    """
    model = DATASETS[name]
    for col, info in model.model_fields.items():
        if col not in df.columns:
            continue
        s = df[col]
        present = s.notna()
        if info.is_required() and (~present).any():
            report.errors.append(f"{name}.{col}: {int((~present).sum())} rows are empty but the field is required")
        kind = _base_type(info.annotation)
        if kind in (int, float):
            ok = pd.to_numeric(s.where(present), errors="coerce").notna() | ~present
            if not pd.api.types.is_numeric_dtype(s):  # "2.0" reads as a number, but adding text joins it
                text = s[ok & s.map(lambda v: isinstance(v, str))]
                if len(text):
                    report.errors.append(
                        f"{name}.{col}: {len(text)} rows are text, not {kind.__name__} (e.g. {text.iloc[0]!r})"
                    )
        elif kind in (date, datetime):
            ok = parse_dates(s.where(present)).notna() | ~present
            if kind is date:  # a day has no time of its own: 21:00Z is that day in one country and the next in another
                ok &= ~s.astype(str).str.contains(r"\d[T ](?!00:00)\d{2}:\d{2}")
        elif kind is time:
            ok = s.where(present).astype(str).str.match(_TIME) | ~present
        else:
            continue
        bad = s[~ok]
        if len(bad):
            report.errors.append(
                f"{name}.{col}: {len(bad)} rows are not {kind.__name__} "
                f"(e.g. {', '.join(map(repr, bad.astype(str).unique()[:3]))})"
            )


def check_table(name: str, df: pd.DataFrame, report: QualityReport, sample: int = 200) -> None:
    model = DATASETS[name]
    if unknown := [str(c) for c in df.columns if c not in model.model_fields]:  # a misnamed optional column looks so
        report.warnings.append(f"{name}: columns {unknown} are not in the contract: not used")
    required = [f for f, info in model.model_fields.items() if info.is_required()]
    missing = [c for c in required if c not in df.columns]
    if missing:
        report.errors.append(f"{name}: missing columns {missing}")
        return
    check_types(name, df, report)
    for rec in df.head(sample).to_dict(orient="records"):
        try:
            clean = {k: (None if _is_missing(v) else v) for k, v in rec.items() if k in model.model_fields}
            model.model_validate(clean)
        except ValidationError as e:
            report.errors.append(f"{name}: row fails contract: {e.errors()[0]['msg']} ({e.errors()[0]['loc']})")
            break
    if (key := KEYS.get(name)) and (dups := int(df.duplicated(subset=key).sum())):
        hint = (
            "IDs must be unique across the whole tenant; with several POS systems, prefix them with the source "
            "(e.g. 'foodics:1001')"
            if len(key) == 1
            else "one row per key, or its totals are counted twice"
        )
        report.errors.append(f"{name}: {dups} duplicate keys on {key}. {hint}")
    key = [c for c in WARN_KEYS.get(name, []) if c in df.columns]  # an optional key column may be left out
    if key and (dups := int(df.duplicated(subset=key).sum())):
        report.warnings.append(f"{name}: {dups} duplicate keys on {key}: summed as separate rows; check they are real")


def check_sales_coverage(sales: pd.DataFrame, report: QualityReport) -> None:
    """A missing day is NOT zero sales. Flag it so forecasts and anomalies don't treat it as a crash."""
    if sales.empty:
        report.errors.append("sales-lines: empty")
        return
    if not {"branch_id", "business_date"} <= set(sales.columns):
        return  # check_table named the missing column
    d = parse_dates(sales["business_date"])  # bad dates: see check_types
    for branch, days in d.dropna().groupby(sales["branch_id"][d.notna()]):
        full = pd.date_range(days.min(), days.max(), freq="D")
        gap = full.difference(pd.DatetimeIndex(days.unique()))
        if len(gap):
            report.warnings.append(
                f"branch {branch}: {len(gap)} days with no sales between {days.min().date()} and {days.max().date()}"
            )


# ---------------------------------------------------------------- business rules (cross-table)
MONEY_TOL = 0.011  # one cent, plus float noise
SHARE_OK = 0.95  # a rule that holds for >= 95% of rows is a pass


def _orphans(child: pd.Series, parent: pd.Series) -> int:
    return int((~child.astype(str).isin(set(parent.astype(str)))).sum())


def _price_asof(df: pd.DataFrame, date_col: str, prices: pd.DataFrame) -> pd.Series:
    """Price-list unit cost in force on each row's date (NaN when the item has no price yet)."""
    left = df.assign(_d=pd.to_datetime(df[date_col]), _row=range(len(df))).sort_values("_d")
    right = (
        prices.assign(_d=pd.to_datetime(prices["effective_from"]))[["item_id", "_d", "unit_cost"]]
        .rename(columns={"unit_cost": "_list"})
        .sort_values("_d")
    )
    out = pd.merge_asof(left, right, on="_d", by="item_id", direction="backward")
    return out.sort_values("_row")["_list"].reset_index(drop=True)


def _share(mask: pd.Series) -> float:
    return float(mask.mean()) if len(mask) else 1.0


def check_business_rules(t: dict[str, pd.DataFrame], report: QualityReport) -> None:
    sales, products, branches = t.get("sales-lines"), t.get("products"), t.get("branches")
    orders, items, bom, prices = t.get("orders"), t.get("items"), t.get("bom"), t.get("item-prices")
    purchases, waste, counts = t.get("purchases"), t.get("waste"), t.get("stock-counts")
    suppliers, labour = t.get("suppliers"), t.get("labour-hours")
    if sales is None or sales.empty:
        return

    # -- critical: every number downstream depends on these
    if products is not None:
        n = _orphans(sales["product_id"], products["product_id"])
        report.record("sales-lines.product_id exists in products", n == 0, f"{n} orphan lines", critical=True)
    if branches is not None:
        n = _orphans(sales["branch_id"], branches["branch_id"])
        report.record("sales-lines.branch_id exists in branches", n == 0, f"{n} orphan lines", critical=True)
    discount = sales["discount"].fillna(0) if "discount" in sales.columns else 0.0
    gap = (sales["qty"] * sales["unit_price"] - discount - sales["net_amount"]).abs()
    bad = int((gap > MONEY_TOL).sum())
    report.record(
        "net_amount = qty x unit_price - discount",
        bad == 0,
        f"{bad} lines, max gap {gap.max():.2f}",
        critical=bad > 0.005 * len(sales),
    )
    if bom is not None and items is not None and not bom.empty:
        n = _orphans(bom["item_id"], items["item_id"])
        report.record("bom.item_id exists in items", n == 0, f"{n} orphan recipe lines", critical=True)
        u = bom.merge(items[["item_id", "unit"]], on="item_id", suffixes=("", "_item"))
        n = int((u["unit"] != u["unit_item"]).sum())
        report.record("recipe units = item units", n == 0, f"{n} recipe lines in another unit", critical=True)

    # -- warnings: engines still run, but users and the .NET team should know
    if orders is not None and not orders.empty:
        agg = sales.groupby(sales["order_id"].astype(str))["net_amount"].sum()
        tot = orders.assign(order_id=orders["order_id"].astype(str)).set_index("order_id")["total"]
        diff = (tot - agg.reindex(tot.index)).abs()
        n = int((diff > MONEY_TOL).sum())
        report.record("order total = sum of its lines", n == 0, f"{n} orders differ")
        n = _orphans(sales["order_id"], orders["order_id"])
        report.record("sales-lines.order_id exists in orders", n == 0, f"{n} orphan lines")
    if branches is not None and {"opens", "closes"} <= set(branches.columns) and "time" in sales.columns:
        hours = branches[["branch_id", "opens", "closes"]].dropna()
        hours = hours.assign(opens=hours["opens"].astype(str).str[:5], closes=hours["closes"].astype(str).str[:5])
        h = sales[["branch_id", "time"]].merge(hours, on="branch_id")  # hours as text once per branch, not per line
        if not h.empty:
            hhmm = h["time"].astype(str).str[:5]
            opens, closes = h["opens"], h["closes"]
            # a branch open past midnight (closes before it opens) is open from `opens` OR up to `closes`
            overnight = closes < opens
            outside = (~overnight & ((hhmm < opens) | (hhmm > closes))) | (overnight & (hhmm < opens) & (hhmm > closes))
            n = int(outside.sum())
            report.record("sales inside opening hours", n == 0, f"{n} lines outside opening hours")
    negatives = {
        name: int((df[col] < 0).sum())
        for name, df, col in [
            ("sales qty", sales, "qty"),
            ("purchases qty", purchases, "qty"),
            ("waste qty", waste, "qty"),
        ]
        if df is not None and not df.empty
    }
    report.record(
        "no negative quantities", not any(negatives.values()), ", ".join(f"{k}: {v}" for k, v in negatives.items() if v)
    )

    if purchases is not None and not purchases.empty:
        lead = (pd.to_datetime(purchases["delivery_date"]) - pd.to_datetime(purchases["order_date"])).dt.days
        n = int((lead < 0).sum())
        report.record("purchase delivery_date >= order_date", n == 0, f"{n} lines delivered before ordering")
        if suppliers is not None and "lead_time_days" in suppliers.columns:
            # only suppliers with a stated lead time: nothing to compare for the others
            sched = (
                purchases.assign(lead=lead)[~is_urgent(purchases)]
                .merge(suppliers[["supplier_id", "lead_time_days"]].dropna(), on="supplier_id")
                .dropna(subset=["lead"])
            )
            on_time = (sched["lead"] == sched["lead_time_days"]).groupby(sched["supplier_id"]).mean()
            slow = {
                s: f"{v:.0%} on time, stated "
                f"{int(sched.loc[sched.supplier_id == s, 'lead_time_days'].iloc[0])}d, usually "
                f"{int(sched.loc[sched.supplier_id == s, 'lead'].mode().iloc[0])}d"
                for s, v in on_time.items()
                if v < SHARE_OK
            }
            report.record(
                "scheduled purchases arrive within the supplier's stated lead time",
                not slow,
                "; ".join(f"{s} {d}" for s, d in slow.items()),
            )
        if prices is not None and not prices.empty:
            listed = _price_asof(purchases.reset_index(drop=True), "order_date", prices)
            share = _share((purchases["unit_cost"].reset_index(drop=True) - listed).abs() < 0.006)
            report.record("purchase unit_cost = price list on order date", share >= SHARE_OK, f"{share:.1%} match")
    if waste is not None and prices is not None and not waste.empty and not prices.empty:
        listed = _price_asof(waste.reset_index(drop=True), "waste_date", prices)
        share = _share(
            (waste["qty"].reset_index(drop=True) * listed - waste["cost"].reset_index(drop=True)).abs() <= MONEY_TOL
        )
        report.record("waste cost = qty x price on waste date", share >= SHARE_OK, f"{share:.1%} match")

    if counts is not None and not counts.empty:
        d = (counts["counted_qty"] - counts["book_qty"] - counts["variance_qty"]).abs()
        n = int((d > 0.001).sum())
        report.record("stock count variance = counted - book", n == 0, f"{n} counts")
        if bom is not None and not bom.empty and counts["count_date"].nunique() > 1:
            s = sales.assign(business_date=pd.to_datetime(sales["business_date"]))
            bal = inventory_balance(counts, purchases, theoretical_usage(s, bom), waste)
            share = _share(bal["gap_pct_of_flow"] < 1.0)
            worst = bal.nlargest(3, "gap_pct_of_flow")
            report.record(
                "opening + purchases - usage - waste = closing stock",
                share >= SHARE_OK,
                f"{share:.1%} of {len(bal)} branch-item pairs balance; worst: "
                + ", ".join(f"{r.branch_id}/{r.item_id} {r.gap_pct_of_flow:.1f}%" for r in worst.itertuples()),
            )

    if labour is not None and orders is not None and "orders_in_hour" in labour.columns and not labour.empty:
        o = orders.assign(
            business_date=pd.to_datetime(orders["business_date"]).dt.normalize(),
            hour=pd.to_numeric(orders["time"].astype(str).str[:2]),
        )
        counted = o.groupby(["business_date", "branch_id", "hour"]).size()
        lab = (
            labour.assign(business_date=pd.to_datetime(labour["business_date"]).dt.normalize())
            .set_index(["business_date", "branch_id", "hour"])["orders_in_hour"]
            .dropna()
        )  # an hour .NET states no count for has nothing to compare
        share = _share(lab == counted.reindex(lab.index).fillna(0))
        report.record(
            "labour orders_in_hour = orders counted from POS", share >= SHARE_OK, f"{share:.1%} of hours match"
        )


# ---------------------------------------------------------------- several POS systems per tenant
FRESHNESS_LAG_DAYS = 1  # a branch whose data stops earlier than this behind the others is flagged


def check_sources(t: dict[str, pd.DataFrame], caps: Capabilities, report: QualityReport) -> None:
    """Checks that matter when one tenant has several POS / ERP systems in different places."""
    branches, sales = t.get("branches"), t.get("sales-lines")
    if branches is None or branches.empty:
        return
    branch_ids = set(branches["branch_id"].astype(str))

    if caps.sources:
        source_ids = {s.source_id for s in caps.sources}
        covered = {b for s in caps.sources for b in s.branch_ids}
        uncovered = sorted(branch_ids - covered)
        report.record(
            "every branch is covered by a data source", not uncovered, f"!branches without a source: {uncovered}"
        )
        if "source_id" in branches.columns:
            bad = branches[branches["source_id"].notna() & ~branches["source_id"].isin(source_ids)]
            report.record(
                "branch.source_id is a known source",
                bad.empty,
                f"!unknown sources: {sorted(bad['source_id'].unique())}",
            )
            pos_of = {b: s.source_id for s in caps.sources if s.kind == "pos" for b in s.branch_ids}
            wrong = [
                b
                for b, s in zip(branches["branch_id"], branches["source_id"], strict=True)
                if pd.notna(s) and b in pos_of and pos_of[b] != s
            ]
            report.record(
                "branch.source_id matches the POS source that lists the branch",
                not wrong,
                f"!mismatch for branches {wrong}",
            )
        extra = sorted({c for s in caps.sources for c in s.capabilities} - set(caps.available))
        report.record(
            "source capabilities are part of the tenant's capabilities",
            not extra,
            f"!missing from capabilities.available: {extra}",
        )

    if "currency" in branches.columns:
        currencies = sorted(branches["currency"].dropna().unique())
        multi = len(currencies) > 1
        report.record(
            "one reporting currency for all money fields",
            not multi or caps.reporting_currency is not None,
            f"!branches use {currencies} but capabilities.reporting_currency is not set: .NET must "
            f"convert all money to one currency",
            critical=multi and caps.reporting_currency is None,
        )
        if multi and caps.reporting_currency:
            report.checks.append(
                {
                    "check": "multi-currency tenant",
                    "status": "passed",
                    "detail": f"branches in {currencies}, money reported in {money_currency(caps)}",
                }
            )

    if sales is not None and not sales.empty:
        last = pd.to_datetime(sales["business_date"]).groupby(sales["branch_id"].astype(str)).max()
        newest = last.max()
        lagging = last[(newest - last).dt.days > FRESHNESS_LAG_DAYS]
        src = {b: s.source_id for s in caps.sources for b in s.branch_ids if s.kind == "pos"}
        report.record(
            "every branch has data up to the same day",
            lagging.empty,
            "; ".join(
                f"branch {b} ends {d.date()} ({(newest - d).days} days behind"
                f"{', source ' + src[b] if b in src else ''})"
                for b, d in lagging.items()
            ),
        )


def run_quality(tables: dict[str, pd.DataFrame], capabilities: Capabilities | None = None) -> QualityReport:
    report = QualityReport()
    for name, df in tables.items():
        if name in SETTINGS:  # a tenant setting never blocks the engines: its bad rows fall back to defaults
            sub = QualityReport()
            check_table(name, df, sub)
            report.warnings += [f"{m} (a setting: not blocking)" for m in sub.errors + sub.warnings]
            continue
        check_table(name, df, report)
    if "sales-lines" in tables:
        check_sales_coverage(tables["sales-lines"], report)
    if report.passed:  # contract-level failures make cross-table checks meaningless
        checks: list[tuple[str, Callable[[], None]]] = [
            ("check_business_rules", lambda: check_business_rules(tables, report))
        ]
        if capabilities is not None:
            caps = capabilities
            checks.append(("check_sources", lambda: check_sources(tables, caps, report)))
        for name, check in checks:
            try:
                check()
            except Exception as exc:  # a check must never take the service down: block the run instead
                text = failures.describe("QUALITY_CHECK_FAILED", exc, f"check={name}")
                report.record(f"{name} ran", False, f"crashed: {text}", critical=True)
    return report
