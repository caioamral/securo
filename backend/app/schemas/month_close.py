"""Closing a month (ADR 0086): how it went, what changed in it, and the
next month's budget, decided in one pass."""
import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Literal, Optional

from pydantic import BaseModel, Field, model_validator

from app.schemas.budget import MAX_BUDGET_AMOUNT

BudgetDirection = Literal["auto", "inflow", "outflow"]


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
    """A recurring outflow whose price changed during the month: ``up`` when
    it got dearer, ``down`` when it got cheaper. Either a registered
    recurring transaction (``recurring_id``) or a subscription found on a
    card (``key``, the subscriptions list's own)."""

    recurring_id: Optional[uuid.UUID] = None
    key: Optional[str] = None
    description: str
    category_id: Optional[uuid.UUID] = None
    on_card: bool = False
    currency: str
    direction: Literal["up", "down"] = "up"
    previous_amount: Decimal
    current_amount: Decimal
    # The new price in the report's currency, None without a rate.
    monthly_amount: Optional[Decimal] = None
    # How much less it costs a month (cheaper ones), in the report's currency.
    monthly_saving: Optional[Decimal] = None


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
    # The side of the budget (ADR 0107): ``auto`` follows the category's
    # side; a category with separate directions has a row per side,
    # ``inflow`` (to receive) and ``outflow`` (to pay).
    direction: BudgetDirection = "auto"
    amount: Decimal = Decimal("0")
    card_amount: Decimal = Decimal("0")
    last_amount: Optional[Decimal] = None
    last_card_amount: Decimal = Decimal("0")
    last_actual: Decimal = Decimal("0")


class MonthCloseSubscriptionDecision(BaseModel):
    """A subscription whose price changed. Dearer: ``keep`` or ``cancel``;
    cheaper: ``lower`` (the budget follows the new price) or ``keep``.
    Names a registered recurring transaction or a card subscription's key."""

    recurring_id: Optional[uuid.UUID] = None
    key: Optional[str] = Field(default=None, max_length=300)
    kind: Literal["dearer", "cheaper"] = "dearer"
    action: Literal["keep", "cancel", "lower"]
    description: Optional[str] = Field(default=None, max_length=500)
    # What the decision saves a month: the price cancelled, or the price drop.
    monthly_amount: Optional[Decimal] = Field(default=None, ge=0, le=MAX_BUDGET_AMOUNT)

    @model_validator(mode="after")
    def _names_one(self):
        if self.recurring_id is None and not self.key:
            raise ValueError("a subscription decision names a recurring_id or a key")
        return self


class MonthCloseInstallmentDecision(BaseModel):
    key: str = Field(max_length=300)
    action: Literal["save", "free"]
    # The category the installment fell on, whose budget it leaves when kept.
    category_id: Optional[uuid.UUID] = None
    description: Optional[str] = Field(default=None, max_length=500)
    monthly_amount: Optional[Decimal] = Field(default=None, ge=0, le=MAX_BUDGET_AMOUNT)


class MonthCloseDecisions(BaseModel):
    subscriptions: list[MonthCloseSubscriptionDecision] = Field(default_factory=list, max_length=200)
    installments: list[MonthCloseInstallmentDecision] = Field(default_factory=list, max_length=200)
    # What the decisions free each month: cancelled subscriptions, price drops and saved installments.
    savings_found_monthly: Decimal = Field(default=Decimal("0"), ge=0, le=MAX_BUDGET_AMOUNT)


class MonthCloseAchievement(BaseModel):
    """A decision taken when closing an earlier month, and whether it held:
    a cancelled subscription that stopped charging, a subscription that got
    cheaper, an ended installment kept out of the budget."""

    kind: Literal["cancelled", "cheaper", "saved"]
    description: str
    decided_in: date  # the month whose closing took the decision
    monthly_amount: Decimal
    # What it saved from the month after the decision to the month closed now.
    accumulated: Decimal
    # A cancelled subscription still charged in the month closed now: not held.
    held: bool = True
    last_charge: Optional[date] = None


class MonthCloseSavings(BaseModel):
    """What the decisions of the earlier closings saved, up to the month closed now."""

    since: Optional[date] = None  # the first month closed with a decision
    monthly: Decimal = Decimal("0")  # what the decisions that held save a month now
    accumulated: Decimal = Decimal("0")
    items: list[MonthCloseAchievement] = []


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
    savings: MonthCloseSavings = Field(default_factory=MonthCloseSavings)
    unconverted_currencies: list[str] = []


class MonthClosePending(BaseModel):
    """The month waiting to be closed, if any: the one just over, when it had
    a budget and was not closed yet."""

    month: Optional[date] = None


class MonthCloseBudgetItem(BaseModel):
    category_id: uuid.UUID
    # ``auto`` for a category that follows its side; ``inflow`` or
    # ``outflow`` for one with separate directions (ADR 0107).
    direction: BudgetDirection = "auto"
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
