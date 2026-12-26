import uuid
from datetime import date
from decimal import Decimal
from typing import Literal, Optional

from pydantic import BaseModel, Field

# What a line of a bill is: an installment of a purchase, a subscription's
# charge, any other purchase (one-off), or money back on the card (a refund).
CardBillLineKind = Literal["installment", "subscription", "one_off", "credit"]
# Already on the card, or expected before the bill closes.
CardBillLineStatus = Literal["charged", "upcoming"]
# A bill whose cycle ended, the one purchases go to today, or one ahead.
CardBillStatus = Literal["closed", "open", "future"]


class CardBillLine(BaseModel):
    kind: CardBillLineKind
    status: CardBillLineStatus
    date: date
    description: str
    # What the person called the subscription, when they renamed it.
    display_name: Optional[str] = None
    category_id: Optional[uuid.UUID] = None
    # In the workspace currency; a credit is negative.
    amount: Decimal
    installment_number: Optional[int] = None
    total_installments: Optional[int] = None
    # The transaction behind a charged line; None for an expected one.
    transaction_id: Optional[uuid.UUID] = None
    # Internal, never sent: the transactions whose split tells whose part this
    # line is (the row itself, the latest installment, or a subscription's
    # charges), for the scope (ADR 0179).
    basis_ids: list[uuid.UUID] = Field(default_factory=list, exclude=True)
    # What each of those was, in the same order, when the line reads several.
    basis_amounts: list[Decimal] = Field(default_factory=list, exclude=True)


class CardBillKinds(BaseModel):
    """A bill (or one category of it) split by kind, in the workspace currency."""

    installments_charged: Decimal = Decimal("0")
    installments_upcoming: Decimal = Decimal("0")
    subscriptions_charged: Decimal = Decimal("0")
    subscriptions_upcoming: Decimal = Decimal("0")
    one_off: Decimal = Decimal("0")
    credits: Decimal = Decimal("0")  # negative
    total: Decimal = Decimal("0")


class CardBillCategory(CardBillKinds):
    category_id: Optional[uuid.UUID] = None  # None: lines without a category


class CardBillSummary(BaseModel):
    due_date: date
    close_date: date
    status: CardBillStatus
    # Charged so far (refunds taken off), expected still, and both.
    charged_total: Decimal
    upcoming_total: Decimal
    projected_total: Decimal
    # The bank's own total for this bill, when the connection sends bills.
    bank_total: Optional[Decimal] = None


class CardBillDetail(CardBillSummary):
    # Purchases from this day to the day before the close land on this bill.
    period_start: date
    period_end: date  # the day before the close
    totals: CardBillKinds
    categories: list[CardBillCategory]
    lines: list[CardBillLine]


class CardBillCard(BaseModel):
    account_id: uuid.UUID
    name: str
    currency: str
    # The card has no close and due days: its cycle is assumed.
    assumed_cycle: bool
    bills: list[CardBillSummary]  # newest due date first


class CardBillsResponse(BaseModel):
    workspace_id: uuid.UUID
    currency: str
    cards: list[CardBillCard]
    account_id: Optional[uuid.UUID] = None
    bill: Optional[CardBillDetail] = None
    unconverted_currencies: list[str]


class MoveToNextBillBody(BaseModel):
    transaction_id: uuid.UUID


class MoveToNextBillOut(BaseModel):
    moved: int
    due_date: date
