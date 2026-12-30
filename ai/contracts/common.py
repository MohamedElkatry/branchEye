"""Shared building blocks for every contract.

Rule: contracts are industry-agnostic. A coffee shop, a pharmacy and a fashion store all map their POS
data into the same names. Food-specific things (recipes) live in optional modules (see Capabilities).
"""

from __future__ import annotations

import numbers
import re
from datetime import date
from typing import Annotated, Any, Final, Generic, TypeVar

import numpy as np

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, WithJsonSchema

T = TypeVar("T")

SCHEMA_VERSION = "1.0.0"


# the tool catalog's branch pattern (agent/tools/catalog.py BRANCH): no space, comma or control character, so one id
# can never read as two (a comma-joined filter) or as another branch once trimmed
BRANCH_ID_PATTERN: Final = r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,63}$"
_BRANCH_ID = re.compile(BRANCH_ID_PATTERN)


def branch_id(value: Any) -> str:
    """One canonical form for a branch id that comes in from .NET (P1-2, 30 Dec 2026): .NET's Branch.Id is an int,
    older tenants and the fake .NET use text. A positive integer (numpy's too) becomes its decimal text (7 and "7" are
    one branch); text must match BRANCH_ID_PATTERN and is never trimmed (" R1" is not "R1"). A bool, a float, zero (an
    unset int id) or a negative number is a .NET bug, never a branch: refused."""
    if isinstance(value, (bool, np.bool_)) or not isinstance(value, (numbers.Integral, str)):
        raise ValueError("a branch id is a positive integer or a non-empty string")
    if isinstance(value, numbers.Integral):
        if int(value) < 1:
            raise ValueError("an integer branch id is 1 or more")
        return str(int(value))
    if not _BRANCH_ID.fullmatch(value):
        raise ValueError("a text branch id is letters, digits and _.:- only (at most 64), with no space or comma")
    return value


# accepts int or str from .NET, always a str inside the AI service (scope checks, joins and results compare text)
BranchId = Annotated[
    str,
    BeforeValidator(branch_id),
    WithJsonSchema(
        {
            "anyOf": [{"type": "integer", "minimum": 1}, {"type": "string", "pattern": BRANCH_ID_PATTERN}],
            "title": "BranchId",
        },
        mode="validation",
    ),
]


class Contract(BaseModel):
    """Base for all contracts: unknown fields are rejected so a .NET change is noticed early."""

    model_config = ConfigDict(extra="forbid", frozen=False)


class Page(Contract, Generic[T]):
    """Paged response returned by every /ai/data/* endpoint."""

    items: list[T]
    page: int
    page_size: int
    total: int
    next_page: int | None = None


class Period(Contract):
    start: date
    end: date


class Scope(Contract):
    """What a result or signal is about. Leave a field empty when it does not apply."""

    branch_id: str | None = None
    product_id: str | None = None
    item_id: str | None = None  # inventory item (an ingredient in F&B, a SKU elsewhere)
    category: str | None = None
    hour: int | None = Field(default=None, ge=0, le=23)
