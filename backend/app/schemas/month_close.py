"""Closing a month (ADR 0086): how it went, what changed in it, and the
next month's budget, decided in one pass."""
import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Literal, Optional

from pydantic import BaseModel, Field, model_validator

from app.schemas.budget import MAX_BUDGET_AMOUNT


class MonthCloseSummary(BaseModel):
    """The month in four numbers: the budget's spending, what was spent in the
    budgeted categories and outside them, and the savings rate."""

    planned_outflow: Decimal
    actual_outflow: Decimal
    unbudgeted_outflow: Decimal
    income: Optional[Decimal] = None
    savings_rate: Optional[Decimal] = None
    savings_average_6: Optional[Decimal] = None


class MonthCloseDeviation(BaseModel):
    """A budgeted spending category that ended away from its budget."""

    category_id: uuid.UUID
    category_name: str
    group_name: Optional[str] = None
    planned: Decimal
    actual: Decimal
    difference: Decimal  # actual minus planned


class MonthClosePriceChange(BaseModel):
    """A recurring outflow whose price went up during the month."""

    recurring_id: uuid.UUID
    description: str
    category_id: Optional[uuid.UUID] = None
    on_card: bool = False
    currency: str
    previous_amount: Decimal
    current_amount: Decimal
    # The new price in the report's currency, None without a rate.
    monthly_amount: Optional[Decimal] = None


class MonthCloseEndedInstallment(BaseModel):
    """An installment purchase whose last installment fell in the month: its
    money is free from the next month on."""

    key: str
    description: str
    display_name: Optional[str] = None
    category_id: Optional[uuid.UUID] = None
    on_card: bool = True
    total_installments: int
    ended_on: date
    monthly_amount: Optional[Decimal] = None


class MonthCloseBudgetRow(BaseModel):
    """A category in the next month's budget: what it resolves to now
    (``amount`` and ``card_amount``), and the closed month's budget and actual."""

    category_id: uuid.UUID
    category_name: str
    category_icon: Optional[str] = None
    category_color: Optional[str] = None
    group_name: Optional[str] = None
    amount: Decimal = Decimal("0")
    card_amount: Decimal = Decimal("0")
    last_amount: Optional[Decimal] = None
    last_card_amount: Decimal = Decimal("0")
    last_actual: Decimal = Decimal("0")


class MonthCloseSubscriptionDecision(BaseModel):
    recurring_id: uuid.UUID
    action: Literal["keep", "cancel"]


class MonthCloseInstallmentDecision(BaseModel):
    key: str = Field(max_length=300)
    action: Literal["save", "free"]
    # Where the installment's money goes when it is saved.
    category_id: Optional[uuid.UUID] = None


class MonthCloseDecisions(BaseModel):
    subscriptions: list[MonthCloseSubscriptionDecision] = Field(default_factory=list, max_length=200)
    installments: list[MonthCloseInstallmentDecision] = Field(default_factory=list, max_length=200)
    # What the decisions free each month: cancelled subscriptions and saved installments.
    savings_found_monthly: Decimal = Field(default=Decimal("0"), ge=0, le=MAX_BUDGET_AMOUNT)


class MonthCloseResponse(BaseModel):
    workspace_id: uuid.UUID
    currency: str
    today: date
    month: date
    next_month: date
    # Only a month that is over can be closed.
    closable: bool
    closed_at: Optional[datetime] = None
    decisions: Optional[MonthCloseDecisions] = None
    summary: MonthCloseSummary
    over: list[MonthCloseDeviation] = []
    under: list[MonthCloseDeviation] = []
    price_changes: list[MonthClosePriceChange] = []
    ended_installments: list[MonthCloseEndedInstallment] = []
    budgets: list[MonthCloseBudgetRow] = []
    # A category that looks like savings, to send freed money to.
    savings_category_id: Optional[uuid.UUID] = None
    unconverted_currencies: list[str] = []


class MonthClosePending(BaseModel):
    """The month waiting to be closed, if any: the one just over, when it had
    a budget and was not closed yet."""

    month: Optional[date] = None


class MonthCloseBudgetItem(BaseModel):
    category_id: uuid.UUID
    amount: Decimal = Field(ge=0, le=MAX_BUDGET_AMOUNT)
    card_amount: Decimal = Field(default=Decimal("0"), ge=0, le=MAX_BUDGET_AMOUNT)

    @model_validator(mode="after")
    def _card_within_amount(self) -> "MonthCloseBudgetItem":
        if self.card_amount > self.amount:
            raise ValueError("card_amount cannot exceed amount")
        return self


class MonthCloseRequest(BaseModel):
    budgets: list[MonthCloseBudgetItem] = Field(default_factory=list, max_length=500)
    decisions: MonthCloseDecisions = Field(default_factory=MonthCloseDecisions)
