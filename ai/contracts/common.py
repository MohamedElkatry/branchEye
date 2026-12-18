"""Shared building blocks for every contract.

Rule: contracts are industry-agnostic. A coffee shop, a pharmacy and a fashion store all map their POS
data into the same names. Food-specific things (recipes) live in optional modules (see Capabilities).
"""

from __future__ import annotations

from datetime import date
from typing import Generic, TypeVar

from pydantic import BaseModel, ConfigDict, Field

T = TypeVar("T")

SCHEMA_VERSION = "1.0.0"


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
