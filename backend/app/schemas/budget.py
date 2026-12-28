import uuid
from datetime import date as _Date
from decimal import Decimal
from typing import Annotated, Literal, Optional

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator
from pydantic_core import PydanticCustomError

from app.core.money import MAX_MONEY_AMOUNT

# A budget limit is money in the same Numeric(15, 2) column as a transaction
# amount, so it keeps the same ceiling (ADR 0008), and 0.01 is the smallest
# limit that can be spent against. A limit out of that range used to reach the
# driver, where the answer carried its internals instead of naming the bound.
MIN_BUDGET_AMOUNT = Decimal("0.01")
MAX_BUDGET_AMOUNT = MAX_MONEY_AMOUNT

# The side a budget plans (ADR 0107): `auto` follows the category's history;
# a category with separate directions takes `inflow` and `outflow` budgets.
BudgetDirection = Literal["auto", "inflow", "outflow"]


def validate_budget_amount(value: Decimal, *, allow_zero: bool = False) -> Decimal:
    """Check a limit against what Numeric(15, 2) stores.

    `allow_zero` is for an edit: the budgets screen clears a limit by sending
    `amount: 0`, and that zero row is the tombstone that stops a recurring
    series (`planBudgetChange` in budget-settings-utils.ts). Create and batch
    keep the 0.01 floor, since a new budget of nothing has no use.

    The ceiling is the exact last value the column holds, so a limit that
    would round up to the next digit (9999999999999.999) is refused here
    instead of overflowing the write.
    """
    if allow_zero:
        if value < 0:
            raise PydanticCustomError(
                "budget_amount_negative",
                "The budget limit cannot be negative",
            )
    elif value < MIN_BUDGET_AMOUNT:
        raise PydanticCustomError(
            "budget_amount_not_positive",
            "The budget limit must be at least 0.01",
        )
    if value > MAX_BUDGET_AMOUNT:
        raise PydanticCustomError(
            "budget_amount_too_large",
            "The budget limit is too large",
        )
    return value


def _validate_budget_amount(value: Decimal) -> Decimal:
    return validate_budget_amount(value)


def _validate_budget_update_amount(value: Decimal) -> Decimal:
    return validate_budget_amount(value, allow_zero=True)


BudgetAmount = Annotated[Decimal, AfterValidator(_validate_budget_amount)]
BudgetUpdateAmount = Annotated[Decimal, AfterValidator(_validate_budget_update_amount)]


def check_card_part(amount: Optional[Decimal], card_amount: Optional[Decimal]) -> None:
    """The part of a limit paid on a card is part of it: never more."""
    if amount is not None and card_amount is not None and card_amount > amount:
        raise ValueError("The card part cannot be more than the budget")


class _WithCardPart(BaseModel):
    @model_validator(mode="after")
    def _card_within_amount(self):
        check_card_part(getattr(self, "amount", None), getattr(self, "card_amount", None))
        return self


class BudgetCreate(_WithCardPart):
    category_id: uuid.UUID
    amount: BudgetAmount
    # How much of the limit is paid on a card; the rest from the accounts.
    card_amount: BudgetUpdateAmount = Decimal("0")
    month: _Date  # First day of month
    is_recurring: bool = False
    direction: BudgetDirection = "auto"


class BudgetUpdate(_WithCardPart):
    amount: Optional[BudgetUpdateAmount] = None
    card_amount: Optional[BudgetUpdateAmount] = None
    effective_month: Optional[_Date] = None


class BudgetRead(BaseModel):
    id: uuid.UUID
    user_id: uuid.UUID
    category_id: uuid.UUID
    amount: Decimal
    card_amount: Decimal = Decimal("0")
    # The currency `amount` was typed in; `amount_primary` is the same limit
    # in the viewer's display currency.
    currency: Optional[str] = None
    amount_primary: Optional[Decimal] = None
    month: _Date
    is_recurring: bool
    direction: BudgetDirection = "auto"

    model_config = ConfigDict(from_attributes=True)


class BudgetVsActual(BaseModel):
    category_id: uuid.UUID
    category_name: str
    category_icon: str
    category_color: str
    group_id: Optional[uuid.UUID] = None
    group_name: Optional[str] = None
    budget_amount: Optional[Decimal] = None
    # A positive limit can also round to zero in the viewer's currency.
    budget_cleared: bool = Field(default=False, exclude=True)
    actual_amount: Decimal
    projected_amount: Decimal = Decimal("0")
    prev_month_amount: Decimal = Decimal("0")
    projected_prev_month_amount: Decimal = Decimal("0")
    percentage_used: Optional[float] = None
    is_recurring: bool = False
    # `auto` for a category read on one side; `inflow` (what came in) or
    # `outflow` (what went out) for each row of one with separate directions.
    direction: BudgetDirection = "auto"
    # Money invested or back from investments, apart from spending (ADR 0107).
    investment: bool = False


class BudgetSuggestion(BaseModel):
    category_id: uuid.UUID
    category_name: str
    category_icon: str
    category_color: str
    group_id: Optional[uuid.UUID] = None
    group_name: Optional[str] = None
    # What to budget: the installments and recurring transactions due in the
    # month plus the usual spending that is neither.
    suggested_amount: Decimal
    total_spent: Decimal
    months_with_data: int
    existing_budget: bool = False
    # Of `suggested_amount`: the average of the spending that is not an
    # installment, and the installments due in the month (and how much of
    # them is charged on a card, and how many purchases they come from).
    variable_amount: Decimal = Decimal("0")
    installments_amount: Decimal = Decimal("0")
    installments_card_amount: Decimal = Decimal("0")
    installments_count: int = 0
    # Whether the history had installments, which the average leaves out.
    has_installment_history: bool = False
    # The registered recurring transactions (bills, rent) due in the month,
    # how much of them is charged on a card, and how many there are. Their
    # past payments leave the average like the installments' do.
    recurring_amount: Decimal = Decimal("0")
    recurring_card_amount: Decimal = Decimal("0")
    recurring_count: int = 0
    has_recurring_history: bool = False
    # The subscriptions billed to a card that Securo found (ADR 0108): their
    # monthly price, always on the card, and how many. Their past charges
    # leave the average too.
    subscriptions_amount: Decimal = Decimal("0")
    subscriptions_count: int = 0
    has_subscription_history: bool = False
    # How flexible the category's spending is (ADR 0119), and how much of the
    # average a tighter suggestion took out of it (ADR 0123); already off
    # `suggested_amount`.
    spending_type: Optional[str] = None
    cut_amount: Decimal = Decimal("0")


class BudgetCutCommitment(BaseModel):
    """A flexible category with charges already scheduled in the month,
    which only cancelling them would save (ADR 0123)."""

    category_id: uuid.UUID
    category_name: str
    spending_type: str
    amount: Decimal


class BudgetCut(BaseModel):
    """A tighter suggestion (ADR 0123): what was asked to spend less a month,
    what the flexible categories' averages gave, from which level, and what
    is still short, with the scheduled charges that could cover it."""

    asked: Decimal
    reached: Decimal
    from_cuttable: Decimal = Decimal("0")
    from_reducible: Decimal = Decimal("0")
    short: Decimal = Decimal("0")
    commitments: list[BudgetCutCommitment] = []


class BudgetSuggestionResponse(BaseModel):
    month: _Date
    months_requested: int
    months_analyzed: int
    suggestions: list[BudgetSuggestion]
    # Present when a cut was asked.
    cut: Optional[BudgetCut] = None


class BudgetBatchItem(_WithCardPart):
    category_id: uuid.UUID
    amount: BudgetAmount
    card_amount: BudgetUpdateAmount = Decimal("0")
    direction: BudgetDirection = "auto"


class BudgetBatchCreate(BaseModel):
    month: _Date
    is_recurring: bool = False
    items: list[BudgetBatchItem] = Field(min_length=1, max_length=200)


class BudgetCopyMonthRequest(BaseModel):
    source_month: _Date
    target_month: _Date
    adjustment_percentage: Decimal = Field(
        default=Decimal("0.0"), ge=Decimal("-100"), le=Decimal("1000")
    )
    overwrite_existing: bool = False


class BudgetRolloverCategory(BaseModel):
    category_id: uuid.UUID
    category_name: str
    budgeted: Decimal
    actual_spent: Decimal
    projected_spent: Decimal
    remaining: Decimal
    carryover_eligible: bool


class BudgetRolloverSummaryResponse(BaseModel):
    month: _Date
    total_budgeted: Decimal
    total_spent: Decimal
    total_projected_spent: Decimal
    net_surplus: Decimal
    categories: list[BudgetRolloverCategory]


class BudgetMultiMonthForecastItem(BaseModel):
    month: _Date
    projected_budget: Decimal
    projected_spend: Decimal
    projected_variance: Decimal


class BudgetForecastResponse(BaseModel):
    forecast_months: int
    items: list[BudgetMultiMonthForecastItem]
