"""Rossmann Store Sales (Kaggle) as a BranchEye tenant: the adapter for validating the Forecast engine on public data.

It plays the part .NET would play: turn a source's own files into the BranchEye input contracts, so the data
reaches the engine through the SAME path as every tenant (mock .NET -> snapshot -> quality gate -> marts). The
core forecast engine is not changed.

    tenant          public-rossmann (token "rossmann-token" on the mock), data_origin "demo"
    branches        one per selected store: branch_id "ros:<Store>", Germany, Europe/Berlin, EUR (assumed)
    sales-lines     ONE line per store-day with Open = 1 and Sales > 0: net_amount = Sales, product "ros:ALL"
                    (Rossmann has daily store totals only; no products, tickets or times)
    open, 0 sales   Open = 1 with Sales = 0 (54 rows): kept as an observation, never dropped and never "missing":
                    a line with net_amount 0, which the engine classes "zero_net_activity" (an open day with zero
                    net; not learned from, not scored: without declared opening hours the v1 engine cannot
                    confirm a genuine zero). `open_zero_days()` lists them for separate reporting
    not sent        days with Open = 0 (closures) and days with no row at all (missing): no line, never 0
    closures        Open = 0 days, in the shape proposed to .NET (DOTNET_INTEGRATION.md §3.6). They have no
                    .NET contract yet, so they are NOT in the snapshot: `branch_meta()` hands them to the engine
                    as BranchMeta, the engine's existing input for declared closures

Point in time: every function takes `as_of` and reads ONLY rows dated on or before it (None = all rows).
    weekly closed day   a weekday the store was closed on at every occurrence up to as_of, with at least
                        MIN_WEEKS_FOR_SCHEDULE occurrences: its schedule as known on that day, projected forward
    other closures      Open = 0 days up to as_of (holidays, refurbishments): facts of the past, known on their
                        own day. No future closure is ever read from the data (the holiday calendar and
                        test.csv's schedule are not engine inputs)

The raw files are Kaggle competition data: the rules forbid redistribution, so they live in
datasets/rossmann/ (git-ignored) and are never committed. Set BE_ROSSMANN_DIR to read them elsewhere.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import date
from functools import lru_cache
from pathlib import Path

import pandas as pd

from engines.forecast.closures import BranchMeta, Closure

MIN_WEEKS_FOR_SCHEDULE = 8  # occurrences of a weekday needed before "always closed" counts as a schedule

TENANT_ID = "public-rossmann"
SOURCE_ID = "rossmann-csv"
PRODUCT_ID = "ros:ALL"
DEFAULT_DIR = Path(__file__).resolve().parents[1] / "datasets" / "rossmann"

TRAIN_COLUMNS = ["Store", "DayOfWeek", "Date", "Sales", "Customers", "Open", "Promo", "StateHoliday", "SchoolHoliday"]
STORE_COLUMNS = [
    "Store",
    "StoreType",
    "Assortment",
    "CompetitionDistance",
    "CompetitionOpenSinceMonth",
    "CompetitionOpenSinceYear",
    "Promo2",
    "Promo2SinceWeek",
    "Promo2SinceYear",
    "PromoInterval",
]
TEST_COLUMNS = ["Id", "Store", "DayOfWeek", "Date", "Open", "Promo", "StateHoliday", "SchoolHoliday"]

# Every Rossmann field and where it goes. "not consumed" = the v1 engine cannot use it (documented gap).
FIELD_MAP: list[tuple[str, str, str, str]] = [
    ("train.Store", "Branch.branch_id, SalesLine.branch_id", "mapped", 'prefixed: "ros:<Store>"'),
    ("train.Date", "SalesLine.business_date", "mapped", "already a local business day"),
    (
        "train.Sales",
        "SalesLine.net_amount",
        "mapped",
        "daily store turnover; whether it includes VAT is not stated (assumed net); currency not stated (EUR assumed)",
    ),
    (
        "train.Open",
        "no line / closures (BranchMeta)",
        "mapped",
        "Open = 0 -> declared closure; closures have no .NET contract yet (§3.6). Open = 1 with Sales = 0 -> "
        "a 0 line (zero_net_activity), kept apart from missing",
    ),
    (
        "train.StateHoliday",
        "Closure kind",
        "partly",
        "only labels a closure; the effect of an open holiday on sales is not modelled",
    ),
    ("train.DayOfWeek", "(derived from date)", "redundant", "checked against the date, then dropped"),
    ("train.Customers", "-", "not consumed", "customers per day: no contract field; an order-count target is F6"),
    ("train.Promo", "-", "not consumed", "daily promotion flag: the engine has no regressors"),
    ("train.SchoolHoliday", "-", "not consumed", "no calendar input in the engine (Saudi calendar is F6)"),
    ("store.Store", "join key", "mapped", "joins store attributes to train.Store"),
    ("store.StoreType", "-", "not consumed", "store attribute: used only to pick a representative sample"),
    ("store.Assortment", "-", "not consumed", "store attribute: used only to pick a representative sample"),
    ("store.CompetitionDistance", "-", "not consumed", "no store-attribute or competitor input"),
    (
        "store.CompetitionOpenSinceMonth",
        "-",
        "not consumed",
        "a competitor opening is a level shift the engine cannot see",
    ),
    ("store.CompetitionOpenSinceYear", "-", "not consumed", "as CompetitionOpenSinceMonth"),
    ("store.Promo2", "-", "not consumed", "recurring promotion participation: no regressors"),
    ("store.Promo2SinceWeek", "-", "not consumed", "start of Promo2: no regressors"),
    ("store.Promo2SinceYear", "-", "not consumed", "start of Promo2: no regressors"),
    ("store.PromoInterval", "-", "not consumed", "months Promo2 restarts: no regressors"),
    ("test.Id", "-", "not consumed", "Kaggle submission row id"),
    ("test.Store", "Branch.branch_id", "mapped", "as train.Store"),
    ("test.DayOfWeek", "(derived from date)", "redundant", "checked against the date"),
    ("test.Date", "future business day", "mapped", "the 48 days after train (2015-08-01 .. 09-17); no sales"),
    (
        "test.Open",
        "future closures (possible)",
        "not consumed",
        "the declared future schedule; Stage 2 may pass it as future closures",
    ),
    ("test.Promo", "-", "not consumed", "future promotion flag: no regressors in v1"),
    ("test.StateHoliday", "-", "not consumed", "future holiday flag: no calendar input in v1"),
    ("test.SchoolHoliday", "-", "not consumed", "future school holiday flag: no calendar input in v1"),
]


def data_dir() -> Path:
    return Path(os.getenv("BE_ROSSMANN_DIR") or DEFAULT_DIR)


def available() -> bool:
    return all((data_dir() / f).exists() for f in ("train.csv", "store.csv"))


@dataclass(frozen=True)
class Raw:
    train: pd.DataFrame
    store: pd.DataFrame
    test: pd.DataFrame | None


def _read(path: Path, columns: list[str]) -> pd.DataFrame:
    df = pd.read_csv(path, dtype={"StateHoliday": str, "PromoInterval": str}, keep_default_na=True)
    missing = [c for c in columns if c not in df.columns]
    if missing:
        raise ValueError(f"{path.name}: missing columns {missing}; is this the Kaggle Rossmann file?")
    return df


@lru_cache(maxsize=1)
def load_raw() -> Raw:
    """The three Kaggle files, schema-checked, with dates parsed and DayOfWeek verified against the date."""
    d = data_dir()
    train = _read(d / "train.csv", TRAIN_COLUMNS)
    store = _read(d / "store.csv", STORE_COLUMNS)
    test = _read(d / "test.csv", TEST_COLUMNS) if (d / "test.csv").exists() else None
    for df in (train, test):
        if df is None:
            continue
        df["Date"] = pd.to_datetime(df["Date"], format="%Y-%m-%d")
        if not (df["Date"].dt.dayofweek + 1 == df["DayOfWeek"]).all():
            raise ValueError("DayOfWeek does not match Date")
        df["StateHoliday"] = df["StateHoliday"].fillna("0")
    if train.duplicated(["Store", "Date"]).any():
        raise ValueError("train.csv has duplicate (Store, Date) rows")
    return Raw(train, store, test)


def branch_id(store: int) -> str:
    return f"ros:{int(store)}"


def upto(df: pd.DataFrame, as_of: date | None) -> pd.DataFrame:
    """Rows dated on or before as_of: the only rows any point-in-time function may read."""
    return df if as_of is None else df[df["Date"] <= pd.Timestamp(as_of)]


# ---------------------------------------------------------------- profile
def profile(raw: Raw) -> dict[str, object]:
    """Facts about the whole dataset that decide how it can be used (all stores)."""
    t = raw.train
    days = pd.date_range(t["Date"].min(), t["Date"].max())
    rows = t.groupby("Store").size()
    opened = t[t["Open"] == 1]
    closed = t[t["Open"] == 0]
    gaps = missing_dates(t)
    return {
        "rows": len(t),
        "stores": t["Store"].nunique(),
        "first_day": days[0].date(),
        "last_day": days[-1].date(),
        "calendar_days": len(days),
        "stores_complete": int((rows == len(days)).sum()),
        "stores_with_missing_dates": int((rows < len(days)).sum()),
        "missing_store_days": int(len(days) * t["Store"].nunique() - len(t)),
        "missing_runs": gaps.groupby(["first", "last"]).size().rename("stores").reset_index(),
        "open_days": len(opened),
        "closed_days": len(closed),
        "closed_on_sunday": int((closed["DayOfWeek"] == 7).sum()),
        "closed_on_state_holiday": int((closed["StateHoliday"] != "0").sum()),
        "closed_other": int(((closed["DayOfWeek"] != 7) & (closed["StateHoliday"] == "0")).sum()),
        "stores_open_on_some_sunday": int(opened.loc[opened["DayOfWeek"] == 7, "Store"].nunique()),
        "open_zero_sales": int((opened["Sales"] == 0).sum()),
        "closed_with_sales": int((closed["Sales"] > 0).sum()),
        "sales_open": opened["Sales"].describe(percentiles=[0.01, 0.05, 0.5, 0.95, 0.99]),
        "store_mean_sales": opened.groupby("Store")["Sales"].mean().describe(),
        "sales_customers_corr": float(opened["Sales"].corr(opened["Customers"])),
        "promo_share_open": float(opened["Promo"].mean()),
    }


def missing_dates(train: pd.DataFrame) -> pd.DataFrame:
    """One row per store with missing calendar days: how many, and the first and last missing day."""
    days = pd.date_range(train["Date"].min(), train["Date"].max())
    out = []
    for s, dates in train.groupby("Store")["Date"]:
        gap = days.difference(pd.DatetimeIndex(dates))
        if len(gap):
            out.append((int(s), len(gap), gap.min().date(), gap.max().date()))
    return pd.DataFrame(out, columns=["store", "n", "first", "last"])


def store_summary(raw: Raw, as_of: date | None = None) -> pd.DataFrame:
    """Per store: type, assortment, mean sales on open days, history quirks, from rows up to as_of only."""
    t = upto(raw.train, as_of)
    opened = t[t["Open"] == 1]
    s = raw.store.set_index("Store")[["StoreType", "Assortment", "Promo2", "CompetitionDistance"]].copy()
    s["rows"] = t.groupby("Store").size()
    s["mean_sales"] = opened.groupby("Store")["Sales"].mean().round(0)
    s["cv"] = (opened.groupby("Store")["Sales"].std() / s["mean_sales"]).round(3)
    s["sunday_open_days"] = opened[opened["DayOfWeek"] == 7].groupby("Store").size()
    s["open_zero_sales"] = opened[opened["Sales"] == 0].groupby("Store").size()
    s["other_closures"] = (
        t[(t["Open"] == 0) & (t["DayOfWeek"] != 7) & (t["StateHoliday"] == "0")].groupby("Store").size()
    )
    return s.fillna({"sunday_open_days": 0, "open_zero_sales": 0, "other_closures": 0}).astype(
        {"sunday_open_days": int, "open_zero_sales": int, "other_closures": int}
    )


# ---------------------------------------------------------------- sample
def select_stores(raw: Raw, as_of: date | None = None) -> pd.DataFrame:
    """A deterministic, representative sample of 15 stores, each with the reason it was picked:
    - every StoreType, at low / median / high volume (a, c, d: 3 each; b: the 2 extremes, there are only 17);
    - 2 stores with the six-month 2014 gap (the engine must handle missing history, not read it as 0);
    - the store that opens on most Sundays among types a/c/d (no weekly closed day);
    - the store with the most open-but-zero-sales days (data anomalies);
    Ties are broken by the lowest store number. Only complete-history stores fill the volume slots.
    Every statistic comes from rows up to as_of: the sample cannot depend on the evaluation period."""
    s = store_summary(raw, as_of)
    full = s[s["rows"] == s["rows"].max()]
    picked: dict[int, str] = {}

    def take(store: int, why: str) -> None:
        picked.setdefault(int(store), why)

    for st, slots in (("a", (0.1, 0.5, 0.9)), ("c", (0.1, 0.5, 0.9)), ("d", (0.1, 0.5, 0.9)), ("b", (0.0, 1.0))):
        group = full[(full["StoreType"] == st) & ~full.index.isin(list(picked))].sort_values(["mean_sales"])
        for q in slots:
            target = group["mean_sales"].quantile(q)
            pos = (group["mean_sales"] - target).abs().sort_values(kind="stable")
            pos = pos[~pos.index.isin(list(picked))]
            take(pos.index[0], f"type {st}, {'low' if q < 0.3 else 'high' if q > 0.7 else 'median'} volume")
    gap = s[s["rows"] < s["rows"].max() - 1].sort_values("mean_sales")
    for q in (0.25, 0.75):
        target = gap["mean_sales"].quantile(q)
        pos = (gap["mean_sales"] - target).abs().sort_values(kind="stable")
        take(pos[~pos.index.isin(list(picked))].index[0], "2014 H2 missing (184 days)")
    sunday = full[full["StoreType"] != "b"].sort_values(["sunday_open_days"], ascending=False, kind="stable")
    take(sunday.index[0], "open on Sundays (no weekly closed day)")
    zero = s.sort_values(["open_zero_sales"], ascending=False, kind="stable")
    take(zero.index[0], "most open days with 0 sales (anomalies)")
    out = s.loc[sorted(picked)].assign(reason=[picked[i] for i in sorted(picked)])
    return out[
        [
            "reason",
            "StoreType",
            "Assortment",
            "mean_sales",
            "cv",
            "rows",
            "sunday_open_days",
            "open_zero_sales",
            "other_closures",
            "Promo2",
        ]
    ]


# ---------------------------------------------------------------- contracts
def capabilities(stores: list[int], as_of: date | None = None) -> dict:
    last = upto(load_raw().train, as_of)["Date"].max().date().isoformat()
    return {
        "tenant_id": TENANT_ID,
        "data_origin": "demo",
        "industry": "retail",
        "currency": "EUR",
        "reporting_currency": "EUR",
        "timezone": "Europe/Berlin",
        "available": ["sales"],
        "vocabulary": {"branch": "store"},
        "sources": [
            {
                "source_id": SOURCE_ID,
                "kind": "file",
                "vendor": "kaggle",
                "name": "Rossmann Store Sales",
                "branch_ids": [branch_id(s) for s in stores],
                "capabilities": ["sales"],
                "data_until": last,
            }
        ],
    }


def contract_tables(stores: list[int], as_of: date | None = None) -> dict[str, pd.DataFrame]:
    """branches, products, sales-lines for the given stores, rows up to as_of (see the module doc)."""
    t = upto(load_raw().train, as_of)
    t = t[t["Store"].isin(stores)]
    sold = t[t["Open"] == 1].sort_values(["Store", "Date"])  # Sales > 0, and the open zero days
    bid = sold["Store"].map(branch_id)
    day = sold["Date"].dt.strftime("%Y-%m-%d")
    lines = pd.DataFrame(
        {
            "line_id": bid + ":" + day,
            "order_id": bid + ":" + day,
            "branch_id": bid,
            "business_date": day,
            "time": "12:00:00",  # no times in Rossmann: a placeholder, unused without declared opening hours
            "product_id": PRODUCT_ID,
            "qty": (sold["Sales"] > 0).astype(float),
            "unit_price": sold["Sales"].astype(float),
            "discount": 0.0,
            "net_amount": sold["Sales"].astype(float),
        }
    )
    branches = pd.DataFrame(
        [
            {
                "branch_id": branch_id(s),
                "name": f"Rossmann store {s}",
                "source_id": SOURCE_ID,
                "country": "DE",
                "timezone": "Europe/Berlin",
                "currency": "EUR",
                "opens": None,
                "closes": None,
            }
            for s in sorted(stores)
        ]
    )
    products = pd.DataFrame(
        [
            {
                "product_id": PRODUCT_ID,
                "name": "All sales (daily store total)",
                "category": "All",
                "list_price": 0.0,  # required field; Rossmann has no prices
                "unit_cost": None,
            }
        ]
    )
    out = {"branches": branches, "products": products, "sales-lines": lines.reset_index(drop=True)}
    return {k: v.astype(object).where(pd.notna(v), None) for k, v in out.items()}


def closures(stores: list[int], as_of: date | None = None) -> pd.DataFrame:
    """Every Open = 0 day up to as_of, in the shape proposed to .NET (§3.6). kind: weekly (covered by the
    schedule known at as_of), holiday (StateHoliday), unplanned. All are past facts: known on their own day."""
    t = upto(load_raw().train, as_of)
    t = t[t["Store"].isin(stores) & (t["Open"] == 0)]
    weekly = closed_weekdays(stores, as_of)
    holiday = t["StateHoliday"] != "0"
    is_weekly = [d.dayofweek in weekly.get(int(s), frozenset()) for s, d in zip(t["Store"], t["Date"], strict=True)]
    out = pd.DataFrame(
        {
            "branch_id": t["Store"].map(branch_id),
            "date": t["Date"].dt.date,
            "kind": [
                "weekly" if w else "holiday" if h else "unplanned" for w, h in zip(is_weekly, holiday, strict=True)
            ],
            "reason": [f"state holiday {x}" if x != "0" else None for x in t["StateHoliday"]],
            "declared_on": None,  # known on the day itself: a past fact
        }
    )
    return out.sort_values(["branch_id", "date"]).reset_index(drop=True)


def closed_weekdays(stores: list[int], as_of: date | None = None) -> dict[int, frozenset[int]]:
    """Weekdays (0 = Monday) the store was closed on at EVERY occurrence up to as_of (at least
    MIN_WEEKS_FOR_SCHEDULE of them): its schedule as known on that day."""
    t = upto(load_raw().train, as_of)
    t = t[t["Store"].isin(stores)]
    out = {}
    for s, g in t.groupby("Store"):
        wd = g.groupby(g["Date"].dt.dayofweek)["Open"].agg(["max", "size"])
        out[int(s)] = frozenset(
            int(w) for w, r in wd.iterrows() if r["max"] == 0 and r["size"] >= MIN_WEEKS_FOR_SCHEDULE
        )
    return out


def open_zero_days(stores: list[int], as_of: date | None = None) -> pd.DataFrame:
    """Open = 1 with Sales = 0: kept apart from missing days and reported separately."""
    t = upto(load_raw().train, as_of)
    z = t[t["Store"].isin(stores) & (t["Open"] == 1) & (t["Sales"] == 0)]
    return z[["Store", "Date", "Customers", "Promo", "StateHoliday", "SchoolHoliday"]].reset_index(drop=True)


def branch_meta(base: dict[str, BranchMeta], stores: list[int], as_of: date | None = None) -> dict[str, BranchMeta]:
    """The engine's own BranchMeta (from the snapshot) plus the closures known at as_of, which it cannot get
    from the snapshot yet. Closures covered by the weekly schedule are not repeated as dates."""
    weekly = closed_weekdays(stores, as_of)
    cl = closures(stores, as_of)
    cl = cl[cl["kind"] != "weekly"]
    out = dict(base)
    for s in stores:
        bid = branch_id(s)
        mine = cl[cl["branch_id"] == bid]
        dated = tuple(Closure(day=d, declared_on=o) for d, o in zip(mine["date"], mine["declared_on"], strict=True))
        b = base.get(bid, BranchMeta())
        out[bid] = BranchMeta(
            source_id=b.source_id,
            opens_hour=b.opens_hour,
            closes_hour=b.closes_hour,
            data_until=b.data_until,
            observed_until=b.observed_until,
            closed_weekdays=weekly.get(s, frozenset()),
            closures=dated,
        )
    return out


# ---------------------------------------------------------------- the mock tenant
SAMPLE_ENV = "BE_ROSSMANN_STORES"  # comma-separated store numbers; default: select_stores()
AS_OF_ENV = "BE_ROSSMANN_AS_OF"  # YYYY-MM-DD: the mock serves only rows up to this day (default: all)


def as_of_from_env() -> date | None:
    v = os.getenv(AS_OF_ENV)
    return date.fromisoformat(v) if v else None


def sample() -> list[int]:
    env = os.getenv(SAMPLE_ENV)
    if env:
        return [int(x) for x in env.split(",")]
    return [int(s) for s in select_stores(load_raw(), as_of_from_env()).index]


@lru_cache(maxsize=8)
def _tenant(stores: tuple[int, ...], as_of: date | None) -> tuple[dict, dict[str, pd.DataFrame]]:
    return capabilities(list(stores), as_of), contract_tables(list(stores), as_of)


def tenant() -> tuple[dict, dict[str, pd.DataFrame]]:
    """(capabilities, tables) for the mock .NET backend, up to BE_ROSSMANN_AS_OF when it is set."""
    return _tenant(tuple(sample()), as_of_from_env())
