"""Task 3: the same business events as three sources would deliver them in the canonical contract.

FIXTURE_VERSION pos_parity_fixture.v1. SYNTHETIC, deterministic (seeded). The provider normalisers (Foodics, Square,
CSV import) live in .NET, not in this repo, so these are CONTRACT FIXTURES: they show what .NET must deliver for each
source so that the AI gives the same answer. NOT end-to-end verified against a live provider (handoffs in
docs/handoff/: DURABLE_SYNC, CSV_EXCEL_FALLBACK, POS_READINESS_L1_L8).

The events (what the merchant saw), for three branches over DAYS days:
    RUH-01  Riyadh, 07:00-23:00, Asia/Riyadh (UTC+3), SAR
    JED-02  Jeddah, 16:00-02:00 (past midnight), Asia/Riyadh, SAR: sales between 00:00 and 02:00 local belong to the
            previous business date (business-day cutoff 04:00)
    DXB-07  Dubai, 08:00-22:00, Asia/Dubai (UTC+4), local currency AED, reported in SAR at a fixture rate
Orders with 1-3 items, line discounts, refunds on the refund's own business date (negative lines, a new order id
pointing at the original), voids before payment (never canonical lines), and late-arriving transactions (in the last
days, delivered only in the second snapshot).

The renderings (all valid canonical `sales-lines`, all with money in the reporting currency, all with the business
date .NET computes from the event's UTC time, the branch timezone and the cutoff):
    foodics_like   one line per order and item, qty aggregated; ids "fdx:"; Foodics product ids
    square_like    one line per unit (qty 1), the line discount split over the units exactly; ids "sq:"
    csv_like       a file import: one line per order and item; ids "csv:"; product ids = master ids; kind "file"
Amounts are multiples of 0.25 (exact in binary floating point), so any difference between sources is real, never
rounding noise. Real amounts in halalas may add float noise of about 1e-9 per day.

Non-compliant renderings, kept to pin what the contract requires (tests/test_pos_parity.py):
    order_discount_line   an order discount sent as a separate negative line instead of on the item lines
    void_as_zero_line     a voided order sent as a zero-amount line
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from contracts.data import Capabilities, DataSource, Product
from data.quality import run_quality
from data.snapshot import Snapshot

FIXTURE_VERSION = "pos_parity_fixture.v1"
SEED = 20261222
DAYS = 120
END = date(2026, 11, 30)  # the last business date in the second snapshot
LATE_DAYS = 3  # business dates END-2..END: some of their lines arrive only after the first snapshot
CUTOFF_HOURS = 4  # business-day cutoff 04:00 local
AED_TO_SAR = 1.25  # fixture rate, exact in binary (the real conversion is .NET's)
MENU = {  # master product -> price in the branch's local currency, multiples of 0.25
    "latte": 15.50,
    "espresso": 9.75,
    "croissant": 12.25,
    "sandwich": 22.00,
    "water": 6.50,
}


@dataclass(frozen=True)
class BranchSpec:
    key: str
    country: str
    city: str
    tz: str
    opens: int
    closes: int  # last trading hour; earlier than opens = past midnight
    currency: str
    base_orders: int


BRANCHES = (
    BranchSpec("RUH-01", "SA", "Riyadh", "Asia/Riyadh", 7, 23, "SAR", 14),
    BranchSpec("JED-02", "SA", "Jeddah", "Asia/Riyadh", 16, 2, "SAR", 11),
    BranchSpec("DXB-07", "AE", "Dubai", "Asia/Dubai", 8, 22, "AED", 9),
)
WEEKLY = (0.9, 0.95, 1.0, 1.05, 1.25, 1.35, 1.1)  # Monday .. Sunday


@dataclass(frozen=True)
class Line:
    """One item of one order as the merchant saw it."""

    branch: str
    order: str  # the POS order number, without any source prefix
    business_date: date
    local_time: time
    item: str
    qty: int  # negative on a refund
    unit_price: float  # in the reporting currency (SAR)
    discount: float  # line total, >= 0, in SAR
    voided: bool = False
    late: bool = False  # arrives after the first snapshot

    @property
    def net(self) -> float:
        return self.qty * self.unit_price - (self.discount if self.qty > 0 else -self.discount)


def business_date(utc: datetime, tz: str) -> tuple[date, time]:
    """The business date .NET assigns: the local time minus the cutoff. 01:30 local belongs to the day before."""
    local = utc.astimezone(ZoneInfo(tz))
    return (local - timedelta(hours=CUTOFF_HOURS)).date(), local.time().replace(microsecond=0)


def events(days: int = DAYS) -> list[Line]:
    rng = np.random.default_rng(SEED)
    out: list[Line] = []
    items = list(MENU)
    for spec in BRANCHES:
        rate = AED_TO_SAR if spec.currency == "AED" else 1.0
        open_hours = (spec.closes + 24 - spec.opens) % 24 + 1
        for d in range(days):
            day = END - timedelta(days=days - 1 - d)
            n = max(1, round(spec.base_orders * WEEKLY[day.weekday()] * rng.uniform(0.8, 1.2)))
            for k in range(n):
                hour = (spec.opens + int(rng.integers(0, open_hours))) % 24
                minute = int(rng.integers(0, 60))
                local = datetime.combine(day, time(hour, minute), ZoneInfo(spec.tz))
                if hour < CUTOFF_HOURS:  # after midnight: the calendar day after the business date
                    local += timedelta(days=1)
                bday, ltime = business_date(local.astimezone(timezone.utc), spec.tz)
                order = f"{spec.key}-{day:%Y%m%d}-{k:03d}"
                voided = rng.random() < 0.01
                late = (END - bday).days < LATE_DAYS and rng.random() < 0.3
                for item in rng.choice(items, size=int(rng.integers(1, 4)), replace=False):
                    qty = int(rng.integers(1, 4))
                    price = MENU[str(item)] * rate
                    discount = 0.25 * int(rng.integers(1, 9)) if rng.random() < 0.1 else 0.0
                    out.append(Line(spec.key, order, bday, ltime, str(item), qty, price, discount, voided, late))
    # refunds: about 2% of paid orders, 1-3 days later, on the refund's own business date
    paid = sorted({(x.branch, x.order) for x in out if not x.voided})
    refunded = [paid[i] for i in rng.choice(len(paid), size=len(paid) // 50, replace=False)]
    by_order: dict[tuple[str, str], list[Line]] = {}
    for x in out:
        by_order.setdefault((x.branch, x.order), []).append(x)
    for key in sorted(refunded):
        first = by_order[key][0]
        when = first.business_date + timedelta(days=int(rng.integers(1, 4)))
        if when > END:
            continue
        x = by_order[key][int(rng.integers(0, len(by_order[key])))]
        out.append(Line(x.branch, f"R-{x.order}", when, time(12, 0), x.item, -1, x.unit_price, 0.0,
                        late=(END - when).days < LATE_DAYS and x.late))  # fmt: skip
    return out


# ---------------------------------------------------------------- renderings
def _rows(lines: list[Line], prefix: str, product: dict[str, str], per_unit: bool) -> pd.DataFrame:
    rows = []
    for i, x in enumerate(lines):
        if x.voided:
            continue  # a void before payment is never a sales line (handoff FOODICS_RECONCILIATION §3)
        base = dict(order_id=f"{prefix}:{x.order}", branch_id=f"{prefix}:{x.branch}", business_date=x.business_date,
                    time=x.local_time, product_id=product[x.item], unit_price=x.unit_price)  # fmt: skip
        if per_unit and abs(x.qty) > 1:
            n, sign = abs(x.qty), 1 if x.qty > 0 else -1
            quarters, extra = divmod(round(x.discount / 0.25), n)
            for u in range(n):
                disc = 0.25 * (quarters + (1 if u < extra else 0))
                rows.append({**base, "line_id": f"{prefix}:{i}-{u}", "qty": float(sign), "discount": disc,
                             "net_amount": sign * x.unit_price - sign * disc})  # fmt: skip
        else:
            rows.append({**base, "line_id": f"{prefix}:{i}", "qty": float(x.qty), "discount": x.discount,
                         "net_amount": x.net})  # fmt: skip
    cols = ["line_id", "order_id", "branch_id", "business_date", "time", "product_id", "qty", "unit_price",
            "discount", "net_amount"]  # fmt: skip
    return pd.DataFrame(rows, columns=cols)


SOURCES = {
    "foodics_like": dict(prefix="fdx", kind="pos", vendor="foodics", product="fdx-{}", per_unit=False),
    "square_like": dict(prefix="sq", kind="pos", vendor="square", product="sq_{}", per_unit=True),
    "csv_like": dict(prefix="csv", kind="file", vendor="csv", product="{}", per_unit=False),
}


def snapshot(source: str, delivered: str = "all", lines: list[Line] | None = None,
             sales: pd.DataFrame | None = None) -> Snapshot:  # fmt: skip
    """One tenant whose every branch is delivered by `source`. delivered: "first" (before the late lines arrived:
    data_until is the day before the late window) or "all" (data_until = END). `sales` replaces the rendered lines
    (the non-compliant renderings)."""
    s = SOURCES[source]
    lines = events() if lines is None else lines
    if delivered == "first":
        lines = [x for x in lines if not x.late]
    data_until = END - timedelta(days=LATE_DAYS) if delivered == "first" else END
    product = {item: str(s["product"]).format(item) for item in MENU}
    table = sales if sales is not None else _rows(lines, str(s["prefix"]), product, bool(s["per_unit"]))
    branches = pd.DataFrame(
        [
            dict(branch_id=f"{s['prefix']}:{b.key}", name=b.city, source_id=f"{source}-src", country=b.country,
                 city=b.city, timezone=b.tz, currency=b.currency, opens=time(b.opens), closes=time(b.closes))
            for b in BRANCHES
        ]
    )  # fmt: skip
    products = pd.DataFrame(
        [
            Product(product_id=product[item], name=item, category="menu", list_price=price,
                    master_product_id=item).model_dump()
            for item, price in MENU.items()
        ]
    )  # fmt: skip
    source_row = DataSource(
        source_id=f"{source}-src",
        kind=s["kind"],  # type: ignore[arg-type]
        vendor=s["vendor"],  # type: ignore[arg-type]
        branch_ids=list(branches["branch_id"]),
        capabilities=["sales"],
        data_until=data_until,
    )
    caps = Capabilities(tenant_id=f"parity-{source}", reporting_currency="SAR", currency="SAR", available=["sales"],
                        sources=[source_row], data_origin="synthetic")  # fmt: skip
    tables = {"sales-lines": table, "branches": branches, "products": products}
    return Snapshot(f"snap_parity_{source}_{delivered}", caps, tables, run_quality(tables, caps))


def compliant_sales(source: str, delivered: str = "all") -> pd.DataFrame:
    return snapshot(source, delivered).tables["sales-lines"]


def order_discount_line(lines: list[Line]) -> pd.DataFrame:
    """NON-COMPLIANT: the discounts of each order sent as one extra negative line (product "discount") instead of on
    the item lines. Same daily net amount."""
    paid = [x for x in lines if not x.voided]
    stripped = [Line(**{**x.__dict__, "discount": 0.0}) for x in paid]
    table = _rows(stripped, "fdx", {item: f"fdx-{item}" for item in MENU}, per_unit=False)
    extra = []
    by_order: dict[tuple[str, str], list[Line]] = {}
    for x in paid:
        by_order.setdefault((x.branch, x.order), []).append(x)
    for (branch, order), xs in sorted(by_order.items()):
        total = sum(x.discount for x in xs if x.qty > 0)
        if total:
            first = xs[0]
            extra.append(dict(line_id=f"fdx:disc-{order}", order_id=f"fdx:{order}", branch_id=f"fdx:{branch}",
                              business_date=first.business_date, time=first.local_time, product_id="fdx-latte",
                              qty=1.0, unit_price=-total, discount=0.0, net_amount=-total))  # fmt: skip
    return pd.concat([table, pd.DataFrame(extra)], ignore_index=True)


def void_as_zero_line(lines: list[Line], branch: str, day: date) -> pd.DataFrame:
    """NON-COMPLIANT: a day whose only activity is a voided order, sent as a zero-amount line (compliant sources send
    nothing for that day)."""
    kept = [x for x in lines if not (x.branch == branch and x.business_date == day)]
    table = _rows(kept, "fdx", {item: f"fdx-{item}" for item in MENU}, per_unit=False)
    void = dict(
        line_id="fdx:void-1", order_id=f"fdx:{branch}-void", branch_id=f"fdx:{branch}", business_date=day,
        time=time(12, 0), product_id="fdx-latte", qty=1.0, unit_price=0.0, discount=0.0, net_amount=0.0,
    )  # fmt: skip
    return pd.concat([table, pd.DataFrame([void])], ignore_index=True)
