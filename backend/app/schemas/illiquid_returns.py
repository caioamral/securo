"""The return of each illiquid asset over the time it was held (ADR 0143)."""
from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal
from typing import Literal, Optional

from pydantic import BaseModel, Field

IlliquidStatus = Literal["unrealized", "partial", "realized"]


class IndexComparison(BaseModel):
    """The index bought with the asset's own money: every amount put in buys
    it on the same day, every amount that came back is taken out of it."""

    #: What that position would be worth at the end (today, or the day the
    #: asset was sold): the number to put next to the asset's value.
    value: Decimal
    return_total: Optional[float] = None
    return_annual: Optional[float] = None


class IlliquidReturn(BaseModel):
    asset_id: uuid.UUID
    name: str
    asset_class: str
    valuation_method: str
    currency: str
    #: unrealized: nothing came back yet; partial: part came back (a payout,
    #: a credit linked to it) and it is still held; realized: sold.
    status: IlliquidStatus
    start_date: Optional[date] = None
    end_date: date
    paid_in: Decimal
    received: Decimal
    #: What it is worth today, or what it was sold for.
    value: Decimal
    #: value + received - paid_in.
    result: Decimal
    return_total: Optional[float] = None
    #: The money-weighted return, as a rate a year.
    return_annual: Optional[float] = None
    #: The day of the last value typed for it (an appraisal); None when it is
    #: valued at what was paid into it.
    valued_on: Optional[date] = None
    committed_amount: Optional[Decimal] = None
    payouts: int = 0
    cdi: Optional[IndexComparison] = None
    ipca: Optional[IndexComparison] = None


class IlliquidReturnsRead(BaseModel):
    currency: str
    cdi_available: bool = False
    ipca_available: bool = False
    items: list[IlliquidReturn] = Field(default_factory=list)
