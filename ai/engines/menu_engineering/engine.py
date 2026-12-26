"""Menu engineering (C-044): each menu item's class from its margin and popularity, per branch and for the network,
published to POST /ai/results/menu-engineering as one MenuEngineeringResult. Feeds the Menu Engineering screen.

    BE_MENU_ENGINEERING   "1" (default): on. "0": skipped.

Over each branch's last WINDOW_DAYS final days (the network: every branch's, products joined by master product):
  per item   units sold, net sales, net price per unit, unit cost and unit margin (when the cost is known), margin %,
             share of units, class
  class      Kasavana & Smith (1982), as engines/product_performance.menu_classes: popular = share of units at least
             POPULARITY_FACTOR / number of items; high margin = unit contribution margin at least the unit-weighted
             average of the items with a known cost. star (popular, high margin), plowhorse (popular, low margin),
             puzzle (unpopular, high margin), dog (unpopular, low margin). An unknown cost gives no class (unknown is
             never zero), and so does an item that sold on fewer than MIN_DAYS_SOLD days of the window; a scope whose
             cost coverage is under MIN_COST_COVERAGE_PCT shows no class at all (C-060). The class name "plowhorse" (the design also says "Workhorse") waits on Mohamed.
  summary    active items (sold in the window), plate cost % (cost / net sales of the items with a known cost, with
             the share of sales that covers), the highest margin % item, count per class, dogs ("underperforming")
Numbers are AI working numbers from the POS lines (metric_source ai_working), not official KPIs. No price suggestion:
that is the price elasticity engine's (C-049), only where the data supports it.
"""

from __future__ import annotations

import os
from typing import Any

import pandas as pd

from contracts.common import Period
from connect.text import clean_text
from contracts.data import money_currency
from contracts.results import EngineRun, MenuEngineeringResult, MenuItem, MenuScope
from data.marts import sum_or_unknown
from engines.rounding import r as _round
from engines.base import Engine, EngineOutput, RunContext
from engines.product_performance.engine import POPULARITY_FACTOR, WINDOW_DAYS, menu_classes

ENABLED = os.environ.get("BE_MENU_ENGINEERING", "1").strip() != "0"
CLASSES = ("star", "plowhorse", "puzzle", "dog")
MIN_COST_COVERAGE_PCT = 80.0  # below this share of net sales with a known cost, no class is shown (C-060)
MIN_DAYS_SOLD = 14  # an item that sold on fewer days of the window is new or seasonal: no class (C-060)


_r = _round


class MenuEngineeringEngine(Engine):
    name = "menu_engineering"
    version = "0.1.0"
    depends_on = ()  # C-055: no engine reads the metrics output (every engine reads the shared marts), so a failed
    # metrics run must not skip it; `metrics` stays an ordering dependency
    optional_deps = ("metrics",)
    requires = ("sales",)
    result_kind = "menu-engineering"

    def run(self, ctx: RunContext) -> EngineOutput:
        if not ENABLED:
            return EngineOutput(status="skipped", warnings=["menu_engineering: off (BE_MENU_ENGINEERING=0)"])
        m, snap = ctx.marts, ctx.snapshot
        p = m.product_daily.assign(
            branch_id=lambda d: d["branch_id"].astype(str), product_id=lambda d: d["product_id"].astype(str)
        )
        names, cats = self._catalog(snap)
        recipe = m.recipe_products
        windows: dict[str, tuple[pd.Timestamp, pd.Timestamp]] = {}
        parts = []
        for branch, until in m.complete_until.items():
            end = pd.Timestamp(until)
            w = (end - pd.Timedelta(days=WINDOW_DAYS - 1), end)
            windows[str(branch)] = w
            parts.append(p[(p["branch_id"] == str(branch)) & p["business_date"].between(*w)])
        if not parts:
            return EngineOutput(status="skipped", warnings=["menu_engineering: no branch with final days"])
        rows = pd.concat(parts)
        scopes = [self._scope(rows[rows["branch_id"] == b], b, "product_id", names, cats, windows[b], recipe)
                  for b in sorted(windows) if (rows["branch_id"] == b).any()]  # fmt: skip
        span = (min(w[0] for w in windows.values()), max(w[1] for w in windows.values()))
        first = rows.dropna(subset=["master_product_id"]).groupby("master_product_id")["product_id"].first()
        net_names = {**names, **{str(k): names[v] for k, v in first.items() if v in names}}  # a master item: one name
        net_cats = {**cats, **{str(k): cats[v] for k, v in first.items() if v in cats}}
        scopes.append(self._scope(rows, None, "master_product_id", net_names, net_cats, span, recipe))
        result = MenuEngineeringResult(
            run=EngineRun(run_id=ctx.run_id, tenant_id=snap.tenant_id, engine_name=self.name,
                          engine_version=self.version, input_snapshot_id=snap.snapshot_id,
                          period=Period(start=snap.window[0], end=snap.window[1])),
            currency=money_currency(snap.capabilities),
            window_days=WINDOW_DAYS,
            popularity_factor=POPULARITY_FACTOR,
            scopes=scopes,
            data_origin=snap.capabilities.data_origin or "unknown",
        )  # fmt: skip
        return EngineOutput(data={"menu": scopes}, result=result.model_dump(mode="json"))

    @staticmethod
    def _catalog(snap: Any) -> tuple[dict[str, str], dict[str, str]]:
        products = snap.tables.get("products")
        if products is None:
            return {}, {}
        ids = products["product_id"].astype(str)
        names = {i: clean_text(n) or "" for i, n in zip(ids, products["name"], strict=True)}
        cats = {i: clean_text(c) or "" for i, c in zip(ids, products["category"], strict=True)}
        return names, cats  # tenant-written: plain text (C-059)

    def _scope(self, rows: pd.DataFrame, branch: str | None, key: str, names: dict[str, str], cats: dict[str, str],
               w: tuple[pd.Timestamp, pd.Timestamp], recipe: frozenset[str] = frozenset()) -> MenuScope:  # fmt: skip
        g = rows.groupby(key).agg(qty=("qty", "sum"), net_sales=("net_sales", "sum"))
        g["cost"] = sum_or_unknown(rows, key, "cost")
        g = g[g["qty"] > 0]
        days = rows[rows["qty"] > 0].groupby(key)["business_date"].nunique()
        known = g["cost"].notna()
        from_recipe = rows["product_id"].astype(str).isin(recipe)
        share = from_recipe.groupby(rows[key]).mean()  # per item: 1 all recipe-costed, 0 none (the master cost)
        costed = rows[rows["cost"].notna()]
        costed_sales = float(costed["net_sales"].sum())
        master_pct = (
            float(costed.loc[~costed["product_id"].astype(str).isin(recipe), "net_sales"].sum()) / costed_sales * 100
            if costed_sales > 0 else None
        )  # fmt: skip
        all_sales = float(g["net_sales"].sum())
        coverage = float(g.loc[known, "net_sales"].sum()) / all_sales * 100 if all_sales else None
        withheld = coverage is None or coverage < MIN_COST_COVERAGE_PCT
        classes = {} if withheld else menu_classes(g.reset_index().rename(columns={key: "product_id"}))
        avg_cm = ((g.loc[known, "net_sales"] - g.loc[known, "cost"]).sum() / g.loc[known, "qty"].sum()
                  if known.any() else None)  # fmt: skip
        total_units = float(g["qty"].sum())
        items = []
        for pid, r in g.iterrows():
            unit_cost = r["cost"] / r["qty"] if pd.notna(r["cost"]) else None
            price = r["net_sales"] / r["qty"]
            margin = None if unit_cost is None else price - unit_cost
            sold_days = int(days.get(pid, 0))
            klass = None if sold_days < MIN_DAYS_SOLD else classes.get(pid)
            reason = (None if klass else "cost_unknown" if unit_cost is None
                      else "low_cost_coverage" if withheld else "new_item")  # fmt: skip
            items.append(MenuItem(
                product_id=str(pid), name=names.get(str(pid)) or None, category=cats.get(str(pid)) or None, units=_r(r["qty"], 1) or 0.0,
                net_sales=_r(r["net_sales"]) or 0.0, net_price=_r(price), unit_cost=_r(unit_cost),
                unit_margin=_r(margin), margin_pct=None if margin is None or not price else _r(margin / price * 100, 1),
                popularity_share=_r(r["qty"] / total_units * 100, 2) if total_units else None,
                menu_class=klass, class_reason=reason,
                cost_basis=None if unit_cost is None else (
                    "recipe" if share.get(pid, 0.0) >= 1 else "current_master_cost" if share.get(pid, 0.0) <= 0 else "mixed"), days_sold=sold_days, cost_known=unit_cost is not None,
            ))  # fmt: skip
        items.sort(key=lambda i: (-i.net_sales, i.product_id))
        cost_sales = float(g.loc[known, "net_sales"].sum())
        by_class = {c: sum(i.menu_class == c for i in items) for c in CLASSES}
        best = max((i for i in items if i.margin_pct is not None), key=lambda i: i.margin_pct or 0, default=None)
        return MenuScope(
            scope="branch" if branch else "network", branch_id=branch, period=Period(start=w[0].date(), end=w[1].date()),
            active_items=len(items), plate_cost_pct=_r(float(g.loc[known, "cost"].sum()) / cost_sales * 100, 1)
            if cost_sales > 0 else None, cost_coverage_pct=_r(cost_sales / all_sales * 100, 1) if all_sales else None,
            average_unit_margin=_r(avg_cm), popularity_threshold_pct=_r(POPULARITY_FACTOR / len(items) * 100, 2)
            if items else None, highest_margin_item=best.product_id if best else None,
            highest_margin_pct=best.margin_pct if best else None, by_class=by_class,
            underperforming=by_class["dog"], unclassified=sum(i.menu_class is None for i in items), items=items,
            master_cost_sales_pct=_r(master_pct, 1), min_cost_coverage_pct=MIN_COST_COVERAGE_PCT, min_days_sold=MIN_DAYS_SOLD, classes_withheld=withheld,
        )  # fmt: skip
