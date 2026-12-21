"""What makes up each person's balance and what is still to come (ADR 0209)."""
import uuid
import datetime as dt
from decimal import Decimal
from typing import Optional

from pydantic import BaseModel


class BreakdownItem(BaseModel):
    """A row that counts in the balance today (or the remainder no row explains)."""

    transaction_id: Optional[uuid.UUID] = None
    description: str
    date: Optional[dt.date] = None
    share_pct: Optional[Decimal] = None
    currency: str
    amount: Decimal  # the part of the row that counts, in the row's currency
    amount_default: Decimal  # the same in the group's currency
    partial: bool = False  # only part of the row's share is still open
    other: bool = False  # the remainder: older rows, payments and adjustments


class BreakdownUpcoming(BaseModel):
    """An installment not charged yet, on the bill it should land on."""

    description: str
    number: int
    total: int
    share_pct: Optional[Decimal] = None
    currency: str
    amount: Decimal
    amount_default: Decimal
    late: bool  # its bill had closed without it; it waits on the open bill
    follows_previous: bool  # the one before it is also projected, one bill earlier


class BreakdownBill(BaseModel):
    account_id: uuid.UUID
    account_name: str
    due_date: dt.date
    open: bool
    total_default: Decimal
    items: list[BreakdownUpcoming]


class BreakdownStep(BaseModel):
    """The balance after a bill, if everything arrives as projected."""

    due_date: dt.date
    delta: Decimal
    balance: Decimal


class PersonBreakdown(BaseModel):
    member_id: uuid.UUID
    name: str
    balance: Decimal  # positive: they owe you; negative: you owe them (group currency)
    items: list[BreakdownItem]
    older_count: int = 0  # rows beyond the first ones listed, folded into `other`
    bills: list[BreakdownBill]
    later_total: Decimal = Decimal("0")  # projected beyond the bills listed
    path: list[BreakdownStep]


class PeopleBreakdown(BaseModel):
    currency: str
    today: dt.date
    people: list[PersonBreakdown]
    unconverted: list[str] = []
