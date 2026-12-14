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
    #: Of the payouts, the distributions the person marked (a consortium
    #: group paying out when a quota is drawn, ADR 0162).
    distributions: int = 0
    #: How many quotas the group has in all, when given: "3 of 24 drawn".
    group_quotas: Optional[int] = None
    held_quotas: Optional[Decimal] = None
    cdi: Optional[IndexComparison] = None
    ipca: Optional[IndexComparison] = None


class IlliquidReturnsRead(BaseModel):
    currency: str
    cdi_available: bool = False
    ipca_available: bool = False
    items: list[IlliquidReturn] = Field(default_factory=list)


class AssetReceivedLink(BaseModel):
    """Credits to mark as money back from an asset (ADR 0162)."""

    transaction_ids: list[uuid.UUID] = Field(min_length=1, max_length=100)


class AssetReceivedItem(BaseModel):
    transaction_id: uuid.UUID
    date: date
    description: str
    amount: Decimal
    currency: str


class AssetReceivedRead(BaseModel):
    """The credits marked as money back from the asset, oldest first, and the
    group's size when given ("3 of 24 drawn")."""

    asset_id: uuid.UUID
    currency: str
    group_quotas: Optional[int] = None
    held_quotas: Optional[Decimal] = None
    #: In the asset's currency; a credit in another currency is listed but not summed.
    total: Decimal = Decimal("0")
    items: list[AssetReceivedItem] = Field(default_factory=list)
