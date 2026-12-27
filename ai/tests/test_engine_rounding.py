"""P2-4: one rounding rule for the published numbers."""

from __future__ import annotations

import importlib
import inspect
import math

import numpy as np
import pandas as pd
import pytest

from engines import rounding

ENGINES = ("reconciliation", "price_elasticity", "root_cause", "supplier_prices", "peak_hours", "menu_engineering")


@pytest.mark.parametrize("v", [None, float("nan"), float("inf"), float("-inf"), np.nan, pd.NA if False else None])
def test_unknown_and_non_finite_values_are_null(v) -> None:
    assert rounding.r(v) is None and rounding.r(v, 4) is None


def test_values_are_rounded_to_the_asked_decimals() -> None:
    assert rounding.r(1.005 + 0.0049, 2) == round(1.0099, 2) and rounding.r(np.float64(2.345), 1) == 2.3
    assert rounding.r(3) == 3.0 and isinstance(rounding.r(3), float)
    assert (rounding.MONEY_DP, rounding.PCT_DP, rounding.UNIT_COST_DP) == (2, 1, 4)


@pytest.mark.parametrize("name", ENGINES)
def test_every_engine_rounds_through_the_shared_function(name) -> None:
    mod = importlib.import_module(f"engines.{name}.engine")
    src = inspect.getsource(mod)
    assert "from engines.rounding import r as _round" in src
    assert "round(float(v)" not in src  # no private copy of the rule
    assert mod._r(float("inf")) is None and mod._r(None) is None and math.isclose(mod._r(1.23456, 3), 1.235)
    assert mod._r(
        2.0,
    ) == (2.0 if name != "peak_hours" else 2.0)
