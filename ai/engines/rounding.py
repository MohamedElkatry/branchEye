"""The one rounding rule for published numbers (P2-4): 2 decimals for money and ratios, 1 for percentages, 4 for
unit costs. An unknown or non-finite value (None, NaN, infinity) is published as null, never as a number."""

from __future__ import annotations

import math
from typing import Any

MONEY_DP = 2
PCT_DP = 1
UNIT_COST_DP = 4


def r(v: Any, n: int = MONEY_DP) -> float | None:
    """`v` rounded to `n` decimals, or None when it is unknown or not finite."""
    if v is None:
        return None
    x = float(v)
    return round(x, n) if math.isfinite(x) else None
