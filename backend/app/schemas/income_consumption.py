"""Income against consumption, month by month (ADR 0082)."""
import uuid
from datetime import date
from decimal import Decimal
from enum import Enum
from typing import Literal, Optional

from pydantic import BaseModel, Field


class SpendingBreakdown(BaseModel):
    """A month's consumption by spending type (ADR 0119). ``untyped`` is what
    sits in categories with no type; the five add up to the consumption."""

    fixed: Decimal = Decimal("0")
    essential_variable: Decimal = Decimal("0")
    reducible: Decimal = Decimal("0")
    cuttable: Decimal = Decimal("0")
    untyped: Decimal = Decimal("0")


class IncomeConsumptionMonth(BaseModel):
    """One month: what came in, what was consumed (a card purchase on the day
    it was made, an installment purchase whole on that day), and what was
    left. ``savings_rate`` is ``net`` over ``income`` (None with no income);
    ``net_trend`` is the average net of this month and the two before it,
    once there are three months of history."""

    month: date
    income: Decimal
    consumption: Decimal
    net: Decimal
    savings_rate: Optional[Decimal] = None
    net_trend: Optional[Decimal] = None
    # Before the first month with data: shown empty, left out of averages.
    before_history: bool = False
    partial: bool = False
    # The consumption by how flexible it is (ADR 0119); the parts add up to it.
    by_spending_type: SpendingBreakdown = Field(default_factory=SpendingBreakdown)
    # Money set aside: into savings accounts, categories that count as saved,
    # and payments into an asset; net of what came back. Not consumption.
    saved: Decimal = Decimal("0")


class SpendingTypeSummary(BaseModel):
    """What essential living costs and what could be cut, in the month shown
    and on average over the closed months before it (the same months as the
    comparison). ``essential`` is fixed plus essential variable; ``cuttable``
    is reducible plus cuttable. Shares are of the consumption.
    ``emergency_months`` is how many months of the average essential cost the
    money in the liquid accounts covers today."""

    essential: Decimal
    essential_average: Optional[Decimal] = None
    essential_share: Optional[Decimal] = None
    cut_potential: Decimal
    cut_potential_average: Optional[Decimal] = None
    cut_potential_share: Optional[Decimal] = None
    untyped: Decimal
    untyped_share: Optional[Decimal] = None
    months: int = 0
    liquid_balance: Optional[Decimal] = None
    emergency_months: Optional[Decimal] = None


class SavedSummary(BaseModel):
    """Money set aside in the month shown and on average over the closed
    months before it, how much of it came from payments into assets and how
    much paid loans' principal down.
    ``share_of_net`` is the month's saved over its net (what was left), plus the
    loan principal, which is consumption but also saved (ADR 0130)."""

    amount: Decimal
    average: Optional[Decimal] = None
    months: int = 0
    into_assets: Decimal = Decimal("0")
    # The principal paid down on loans in the month (ADR 0128).
    into_loans: Decimal = Decimal("0")
    share_of_net: Optional[Decimal] = None


class SavingsSummary(BaseModel):
    """The month's savings rate beside the rate over the last 6 and 12 months
    (their total net over their total income), each with how many months of
    history it took."""

    rate: Optional[Decimal] = None
    average_6: Optional[Decimal] = None
    months_6: int = 0
    average_12: Optional[Decimal] = None
    months_12: int = 0


class DriverTransaction(BaseModel):
    """The largest item behind a category's month: a transaction, or one
    installment of a purchase (``installment_number`` of ``installments``)."""

    name: str
    amount: Decimal
    date: date
    installments: Optional[int] = None
    installment_number: Optional[int] = None
    on_card: bool = False


class ConsumptionDriver(BaseModel):
    """A category's consumption this month against its average over the
    months before (every month counts, those with nothing as zero, so the
    differences add up to the month's)."""

    category_id: Optional[uuid.UUID] = None  # None: the categories not listed, together
    category_name: str
    actual: Decimal
    average: Decimal
    difference: Decimal
    count: int = 0
    average_count: Decimal = Decimal("0")
    top: Optional[DriverTransaction] = None


class AverageComparison(BaseModel):
    """The month's consumption against the average of the months before it."""

    months: int
    average: Decimal
    actual: Decimal
    difference: Decimal
    # ``difference`` over ``average``; None when the average is zero.
    share: Optional[Decimal] = None
    drivers: list[ConsumptionDriver] = []


class TrendDirection(str, Enum):
    FALLING = "falling"
    RISING = "rising"
    STEADY = "steady"


class NetTrend(BaseModel):
    """Where the net has been going: how many months in a row it fell or rose
    up to the month shown (``streak``, from ``streak_from`` to the month's
    net), and the last three months against the three before them."""

    direction: TrendDirection
    streak: int = 0
    streak_start: Optional[date] = None
    streak_from: Optional[Decimal] = None
    net_now: Decimal = Decimal("0")
    consumption_3: Optional[Decimal] = None
    consumption_prev_3: Optional[Decimal] = None
    consumption_change: Optional[Decimal] = None
    income_change: Optional[Decimal] = None


class SeasonalityState(str, Enum):
    # Less than a year of closed months: the months wait to be filled.
    WAITING = "waiting"
    # One year: each month is what happened that one time.
    ONE_YEAR = "one_year"
    # Two years or more: what a month usually does.
    YEARS = "years"


class SeasonalMonth(BaseModel):
    """A calendar month (1 to 12) against the typical month: its consumption
    (the average of its years) above or below the median month, its income
    likewise, and the categories that weighed most above their own average."""

    month: int
    recorded: bool = False
    consumption: Optional[Decimal] = None
    share: Optional[Decimal] = None
    extra: Optional[Decimal] = None
    income_share: Optional[Decimal] = None
    years: int = 0
    categories: list[str] = []


class Seasonality(BaseModel):
    state: SeasonalityState
    history_months: int
    required_months: int = 12
    # When the months are first shown (WAITING only).
    shown_from: Optional[date] = None
    typical: Optional[Decimal] = None
    months: list[SeasonalMonth] = []


class BridgeBill(BaseModel):
    """A card's next bill: what was already bought for it (``bought``) and
    the whole bill the cash plan expects (``amount``)."""

    account_id: uuid.UUID
    account_name: str
    due_date: date
    bought: Decimal
    amount: Decimal
    estimated: bool


class ConsumptionBridge(BaseModel):
    """What was consumed on the cards and has not left the accounts yet: the
    next bill of each card (``total``). The installments already bought that
    fall on the bills after those (until ``later_until``) are not consumed yet,
    each counts in its own month (ADR 0125); they are reported apart, outside
    ``total``."""

    total: Decimal
    bills: list[BridgeBill] = []
    later_installments: Decimal = Decimal("0")
    later_until: Optional[date] = None


class NewInstallmentPurchase(BaseModel):
    """A purchase in installments made in the month shown."""

    name: str
    date: date
    installments: int
    installment_amount: Decimal
    total: Decimal  # what the purchase commits whole
    this_month: Decimal  # the part counted in the month shown
    later: Decimal  # the part left for the months after
    on_card: bool = False


class NewInstallments(BaseModel):
    """The purchases in installments made in the month shown: only their
    installments count in consumption, month by month (ADR 0125); this says
    what they commit for the months after."""

    count: int
    total: Decimal
    this_month: Decimal
    later: Decimal
    purchases: list[NewInstallmentPurchase] = []


class IncomeConsumptionResponse(BaseModel):
    workspace_id: uuid.UUID
    # Whose part the figures read (ADR 0178): `mine` (the person's own, the
    # default), `all` (the whole rows) or `others` (what is someone else's).
    scope: Literal["mine", "all", "others"] = "mine"
    currency: str
    today: date
    month: date
    first_month: Optional[date] = None
    months: list[IncomeConsumptionMonth]
    savings: SavingsSummary
    comparison: Optional[AverageComparison] = None
    trend: Optional[NetTrend] = None
    seasonality: Seasonality
    bridge: Optional[ConsumptionBridge] = None
    new_installments: Optional[NewInstallments] = None
    spending_types: Optional[SpendingTypeSummary] = None
    saved: Optional[SavedSummary] = None
    unconverted_currencies: list[str] = []
