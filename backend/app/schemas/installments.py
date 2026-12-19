import uuid
from datetime import date
from decimal import Decimal
from typing import Optional

from pydantic import BaseModel, Field


class InstallmentPurchase(BaseModel):
    """One purchase paid in installments that still has some left to pay."""

    key: str
    description: str
    # What the person called it, when they renamed it.
    display_name: Optional[str] = None
    account_id: uuid.UUID
    category_id: Optional[uuid.UUID] = None
    currency: str
    # The amount of one installment, in the purchase's own currency.
    installment_amount: Decimal
    # Installments charged so far (dated today or earlier) out of the total.
    paid_installments: int
    total_installments: int
    # The month of the last installment.
    ends_on: date
    # What is still to be charged, in the workspace currency (None without a rate).
    remaining_amount: Optional[Decimal] = None
    monthly_amount: Optional[Decimal] = None
    # The part of remaining_amount not yet charged to the account (its
    # installments dated after today), in the workspace currency: what sits
    # on a card's later bills rather than in its balance (ADR 0126).
    uncharged_amount: Optional[Decimal] = None
    # How many installments that amount covers (the debts screen's "left").
    uncharged_count: int = 0
    # What this purchase charges in the first month of committed_by_month, in
    # the workspace currency (the part of that month's total it makes up).
    due_next_month: Optional[Decimal] = None
    # Internal, never sent: the installment whose split tells whose part this
    # purchase is, and what it charges in each month of the committed window
    # (ADR 0179), so a scope can be applied afterwards.
    source_id: Optional[uuid.UUID] = Field(default=None, exclude=True)
    committed: dict[date, Decimal] = Field(default_factory=dict, exclude=True)


class InstallmentCategory(BaseModel):
    """What the purchases of one category still commit, in the workspace currency."""

    category_id: Optional[uuid.UUID] = None  # None: purchases without a category
    purchase_count: int
    monthly_amount: Decimal
    remaining_amount: Decimal


class CommittedMonth(BaseModel):
    month: date  # first day of the month
    amount: Decimal


class LoanOverview(BaseModel):
    account_id: uuid.UUID
    name: str
    currency: str
    monthly_payment: Optional[float] = None
    payments_made: Optional[int] = None
    total_payments: Optional[int] = None
    payoff_date: Optional[date] = None


class InstallmentOverviewResponse(BaseModel):
    workspace_id: uuid.UUID
    currency: str
    purchases: list[InstallmentPurchase]
    # Installments already due in each of the next months, in the workspace currency.
    committed_by_month: list[CommittedMonth]
    remaining_total: Decimal
    by_category: list[InstallmentCategory] = Field(default_factory=list)
    last_ends_on: Optional[date] = None
    loans: list[LoanOverview] = Field(default_factory=list)
    unconverted_currencies: list[str] = Field(default_factory=list)
