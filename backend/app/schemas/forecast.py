import uuid
from datetime import date
from decimal import Decimal
from enum import Enum
from typing import Literal, Optional

from pydantic import BaseModel, Field


class CadenceEnum(str, Enum):
    WEEKLY = "weekly"
    BI_WEEKLY = "bi_weekly"
    MONTHLY = "monthly"
    QUARTERLY = "quarterly"
    SEMI_ANNUAL = "semi_annual"
    ANNUAL = "annual"
    IRREGULAR = "irregular"


class SubscriptionStatusEnum(str, Enum):
    ACTIVE = "active"
    LAPSED = "lapsed"
    PENDING = "pending"


class FlowDirectionEnum(str, Enum):
    INFLOW = "inflow"
    OUTFLOW = "outflow"


class DetectedRecurringItem(BaseModel):
    merchant_name: str
    normalized_key: str
    direction: FlowDirectionEnum
    cadence: CadenceEnum
    average_interval_days: float
    # The usual gap between charges: a skipped one doubles a gap and drags the
    # average, not this. None when nobody computed it.
    median_interval_days: Optional[float] = None
    occurrence_count: int
    first_seen_date: date
    last_seen_date: date
    next_expected_date: date
    # The day of the month the charges usually fall on (the median of the latest ones).
    anchor_day: Optional[int] = None
    average_amount: Decimal
    currency: str
    confidence_score: float = Field(..., ge=0.0, le=1.0)
    is_subscription: bool
    status: SubscriptionStatusEnum
    estimated_annual_impact: Decimal
    category_id: Optional[uuid.UUID] = None
    account_id: Optional[uuid.UUID] = None
    sample_transaction_ids: list[uuid.UUID] = Field(default_factory=list)


class RecurringDetectionResponse(BaseModel):
    workspace_id: uuid.UUID
    total_detected: int
    active_subscriptions_count: int
    total_monthly_subscription_cost: Decimal
    total_annual_subscription_cost: Decimal
    items: list[DetectedRecurringItem]
    # Currencies of transactions left out of the amounts because no FX rate to
    # the workspace currency was available.
    unconverted_currencies: list[str] = Field(default_factory=list)


class DailyForecastPoint(BaseModel):
    date: date
    starting_balance: Decimal
    recurring_inflow: Decimal
    recurring_outflow: Decimal
    discretionary_burn: Decimal
    net_change: Decimal
    ending_balance: Decimal
    events: list[str] = Field(default_factory=list)


class ForecastSummary(BaseModel):
    horizon_days: int
    start_date: date
    end_date: date
    starting_liquid_balance: Decimal
    # What the credit cards stand at, signed like the account screen (debt is
    # negative). Not part of the liquid balance: it is not due today.
    credit_card_balance: Decimal = Decimal("0.00")
    projected_ending_balance: Decimal
    lowest_projected_balance: Decimal
    lowest_balance_date: date
    total_projected_inflow: Decimal
    total_projected_outflow: Decimal
    total_projected_discretionary: Decimal
    net_cashflow: Decimal
    runway_days: Optional[int] = None
    has_shortfall_risk: bool
    first_shortfall_date: Optional[date] = None
    # Currencies of balances or bills left out because no FX rate to the
    # workspace currency was available.
    unconverted_currencies: list[str] = Field(default_factory=list)


class CashflowForecastResponse(BaseModel):
    workspace_id: uuid.UUID
    summary: ForecastSummary
    daily_trajectory: list[DailyForecastPoint]


class CardRecurringKindEnum(str, Enum):
    SUBSCRIPTION = "subscription"
    HABIT = "habit"


class CardRecurringMaturityEnum(str, Enum):
    """A habit seen in two months is emerging; in three or more, confirmed."""

    EMERGING = "emerging"
    CONFIRMED = "confirmed"


class CardRecurringCategoryTotal(BaseModel):
    category_id: Optional[uuid.UUID] = None
    amount: Decimal


class CardRecurringMonth(BaseModel):
    """One calendar month of a habit: what was spent and how many purchases."""

    month: str  # "2026-11"
    total: Decimal
    count: int


class CardRecurringMerged(BaseModel):
    """A habit the person counted together with another (ADR 0203)."""

    brand: str
    name: str


class CardRecurringPurchase(BaseModel):
    """What one purchase behind a habit or subscription was, for a scope to
    read it by its own part (ADR 0234). Internal: never sent to clients."""

    date: date
    # In the workspace currency.
    amount: Decimal
    # What each category took of it, as shares that add up to one.
    categories: list[tuple[Optional[uuid.UUID], Decimal]]


class CardRecurringItem(BaseModel):
    """A brand charged again and again on a credit card: a fixed monthly
    subscription, or a habit (frequent charges of any amount)."""

    # Stable across runs: "brand:monthly" for a brand that is one subscription,
    # "brand:<price>" for each plan of a brand with several, "brand:habit".
    key: str
    # What the person called it, when they renamed it.
    display_name: Optional[str] = None
    # The person marked it "not this" (ADR 0210): it stays in the list, apart, and out of the totals on screen.
    hidden: bool = False
    brand: str
    kind: CardRecurringKindEnum
    merchant_names: list[str]
    account_id: uuid.UUID
    occurrence_count: int
    months_with_charges: int
    first_seen_date: date
    last_seen_date: date
    last_amount: Decimal
    monthly_cost: Decimal
    annual_cost: Decimal
    # A subscription whose bill varies month to month: monthly_cost is its
    # average, not its last amount.
    amount_varies: bool = False
    currency: str
    is_active: bool
    # Category of the latest charge, to break the cost down by category.
    category_id: Optional[uuid.UUID] = None
    # A fixed-price subscription that recently got dearer: what it cost
    # before, and the day the new price was first charged.
    previous_amount: Optional[Decimal] = None
    price_changed_on: Optional[date] = None
    # Habits only: how settled it is, whether the brand is a platform with
    # many sellers, and what each category took of it (largest first).
    maturity: Optional[CardRecurringMaturityEnum] = None
    is_platform: bool = False
    # The platform's own name ("Mercado Livre"), shown instead of a seller's line.
    platform_name: Optional[str] = None
    # A habit seen for a few months only: annual_cost is what was spent so far
    # and monthly_cost the average of the months since the first purchase.
    young: bool = False
    # Habits only: the last twelve calendar months (the current one included),
    # and how the last three complete months compare with the three before
    # them, in percent; None when there is no earlier spending to compare with.
    monthly_series: list[CardRecurringMonth] = Field(default_factory=list)
    trend_pct: Optional[Decimal] = None
    category_totals: list[CardRecurringCategoryTotal] = Field(default_factory=list)
    # Habits only: the other habits the person counted into this one; their
    # purchases are in every figure above.
    merged: list[CardRecurringMerged] = Field(default_factory=list)
    # The transactions the detection read this item from. Internal: the budget
    # takes exactly these out of its average (ADR 0108); never sent to clients.
    transaction_ids: list[uuid.UUID] = Field(default_factory=list, exclude=True)
    # One per id above, in the same order. Internal: never sent to clients.
    purchases: list[CardRecurringPurchase] = Field(default_factory=list, exclude=True)

    @property
    def purchase_amounts(self) -> list[Decimal]:
        return [p.amount for p in self.purchases]


class CardRecurringCharge(BaseModel):
    """One purchase a card habit or subscription was read from."""

    id: uuid.UUID
    date: date
    description: str
    # In the workspace currency.
    amount: Decimal
    category_id: Optional[uuid.UUID] = None


class CardRecurringChargesResponse(BaseModel):
    key: str
    currency: str
    charges: list[CardRecurringCharge]


class CardRecurringResponse(BaseModel):
    workspace_id: uuid.UUID
    currency: str
    items: list[CardRecurringItem]
    active_subscriptions_monthly: Decimal
    active_subscriptions_annual: Decimal
    habits_annual: Decimal
    installment_rows_left_out: int
    unconverted_currencies: list[str] = Field(default_factory=list)
    # Every key the person marked "not this", for the number history to tell a
    # mark from a change in the data (ADR 0235). Internal: never sent to clients.
    not_this: list[str] = Field(default_factory=list, exclude=True)


class CashPlanEventKind(str, Enum):
    INCOME = "income"
    RECURRING = "recurring"
    BILL = "bill"


class CashPlanCategoryAmount(BaseModel):
    """One category's part of an estimated figure in the cash plan."""

    category_id: Optional[uuid.UUID] = None
    category_name: Optional[str] = None
    amount: Decimal


class CashPlanSheetItem(BaseModel):
    """A flow with a day inside a line of the month's sheet."""

    date: date
    name: str
    amount: Decimal
    # The category of the flow, when it has one (the dashboard's list names it).
    category_id: Optional[uuid.UUID] = None


class CashPlanDoneLine(BaseModel):
    """Money that already came into or went out of the accounts this month:
    a card bill paid (``kind`` "bill", named after the card) or a category.

    A bill paid carries what that bill held, by category (``lines``); a
    category that moved a large sum carries its transactions (``items``).
    """

    kind: str
    name: Optional[str] = None
    category_id: Optional[uuid.UUID] = None
    direction: FlowDirectionEnum
    amount: Decimal
    lines: list[CashPlanCategoryAmount] = []
    items: list[CashPlanSheetItem] = []


class CashPlanBill(BaseModel):
    """A card bill paid from the accounts, and what it is made of.

    ``posted`` is what the card already holds for this bill; the rest is
    estimated: installments still to come, the card's active subscriptions,
    its typical spending outside both for the days of the cycle left, and
    the card part of the budget (ADR 0080).
    """

    account_id: uuid.UUID
    account_name: str
    due_date: date
    amount: Decimal
    posted: Decimal
    installments: Decimal
    subscriptions: Decimal
    typical: Decimal
    # The card part of the budget still to be spent in this bill's cycle:
    # it stands for those categories' typical spending.
    budgeted: Decimal = Decimal("0")
    # The part of ``posted`` that is installments the bank already put on
    # this bill, so a bill reads the same whether its installments are
    # already posted or still projected (``installments``).
    posted_installments: Decimal = Decimal("0")
    # What the bill already holds (outside its posted installments), its
    # typical part and its budget part, category by category.
    posted_lines: list[CashPlanCategoryAmount] = []
    posted_installment_lines: list[CashPlanCategoryAmount] = []
    typical_lines: list[CashPlanCategoryAmount] = []
    budgeted_lines: list[CashPlanCategoryAmount] = []
    estimated: bool
    # The card has no close and due days: its bill is placed on an assumed cycle.
    cycle_assumed: bool = False


class CashPlanSheetLine(BaseModel):
    """One line of a month read as a cash sheet (ADR 0080): a budgeted
    category, a card bill, a dated flow outside the budget, what a person you split with owes you on the
    day they pay (``person``, one line per person, ADR 0176), what the
    averages add outside the budget, or, in the month under way, a category
    with no budget that already moved money (``unplanned``: planned zero).
    ``due`` is what is still to come in or go out of the accounts that month;
    their sum is the month's in and out."""

    key: str
    kind: str  # budget | bill | dated | person | outside | unplanned
    name: Optional[str] = None
    direction: FlowDirectionEnum
    planned: Optional[Decimal] = None
    done: Decimal = Decimal("0")
    due: Decimal
    dated: list[CashPlanSheetItem] = []
    # What of ``due`` has no day: spread over the days left in the month.
    undated: Decimal = Decimal("0")
    # A budget line's card part (ADR 0080): what was planned on a card, what
    # was already bought on one this month, and what still goes on one. It
    # reaches the accounts with the bills, so it is not in ``due``.
    card_planned: Decimal = Decimal("0")
    card_done: Decimal = Decimal("0")
    card_due: Decimal = Decimal("0")
    # What of ``card_due`` has no day, spread over the days left. Read by the
    # Money Map (ADR 0228), like the other fields kept out of the answer.
    card_undated: Decimal = Field(default=Decimal("0"), exclude=True)
    bill: Optional[CashPlanBill] = None


class CashPlanBudgetLine(BaseModel):
    """One budgeted category in a month of the cash plan (ADR 0080).

    ``dated`` is what already has a day in it (recurring records, detected
    patterns, installments, subscriptions), ``actual`` what already came in
    or went out this month, and ``remaining`` the rest, spread over the days.
    """

    category_id: uuid.UUID
    category_name: str
    direction: FlowDirectionEnum
    planned: Decimal
    dated: Decimal
    actual: Decimal
    remaining: Decimal


class CashPlanEvent(BaseModel):
    date: date
    name: str
    kind: CashPlanEventKind
    direction: FlowDirectionEnum
    amount: Decimal
    estimated: bool = False
    done: bool = False
    bill: Optional[CashPlanBill] = None
    # The category of a dated flow, when it has one.
    category_id: Optional[uuid.UUID] = None
    # What a person you split with owes you on the day they pay (ADR 0176), and which group member they are.
    from_person: bool = False
    person_id: Optional[uuid.UUID] = Field(default=None, exclude=True)
    # Where a dated flow comes from: its recurring record and the asset it pays into.
    recurring_id: Optional[uuid.UUID] = Field(default=None, exclude=True)
    asset_id: Optional[uuid.UUID] = Field(default=None, exclude=True)


class CashPlanDay(BaseModel):
    date: date
    balance: Decimal
    actual: bool


class CashPlanDaily(BaseModel):
    """One projected day of the whole horizon, for the Cash flow report."""

    date: date
    balance: Decimal
    inflow: Decimal
    outflow: Decimal


class CashPlanMonth(BaseModel):
    month: date
    inflow: Decimal
    outflow: Decimal
    bills: Decimal
    typical_spending: Decimal
    # Part of ``inflow`` that is an average of what came in without a clean
    # cadence, not a dated entry.
    typical_income: Decimal = Decimal("0")
    # Part of ``inflow`` that people you split with owe you on the day they pay
    # (ADR 0176).
    from_people: Decimal = Decimal("0")
    # What the budget adds for its categories, beyond what has a date.
    budget_income: Decimal = Decimal("0")
    budget_spending: Decimal = Decimal("0")
    budget_lines: list[CashPlanBudgetLine] = []
    # ``typical_spending`` category by category.
    typical_lines: list[CashPlanCategoryAmount] = []
    typical_income_lines: list[CashPlanCategoryAmount] = Field(default=[], exclude=True)
    balance: Decimal
    # The month already started: its flows count only from tomorrow on.
    partial: bool = False
    # In the month already started, what came in and went out up to today.
    done_inflow: Decimal = Decimal("0")
    done_outflow: Decimal = Decimal("0")
    # Of done_outflow: what was spending (bills paid, categories that spend)
    # and what was committed to an asset (a consortium, a property). Money
    # moved to investments or between one's own accounts is neither.
    done_spending: Decimal = Decimal("0")
    done_committed: Decimal = Decimal("0")
    done_lines: list[CashPlanDoneLine] = []
    # The month's result: how much the money in the accounts changes in the
    # month, all that came in less all that goes out, done and still to come. ``moved`` is the part of it that came back from (or went to,
    # negative) investments and other categories treated as transfers (ADR 0219).
    result: Decimal = Decimal("0")
    moved: Decimal = Decimal("0")
    # The money the month starts from (today's in the month under way, the
    # end of the month before after it) and its sheet: start + in − out is
    # ``balance``.
    start: Decimal = Decimal("0")
    sheet: list[CashPlanSheetLine] = []


class CashPlanReceivable(BaseModel):
    """What a person owes you and has no fixed day to pay (ADR 0175): listed,
    never projected, never in the balance."""

    name: str
    amount: Decimal


class CashPlanResponse(BaseModel):
    workspace_id: uuid.UUID
    currency: str
    today: date
    available_now: Decimal
    card_debt: Decimal
    end_of_month: Decimal
    lowest_balance: Decimal
    lowest_date: date
    first_negative_date: Optional[date] = None
    # Spending from the accounts outside what has a date, a day, on average.
    daily_typical_spending: Decimal
    # Income outside what has a date, a day, on average.
    daily_typical_income: Decimal = Decimal("0")
    days: list[CashPlanDay]
    # Every projected day of the horizon, only when asked for (``with_daily``).
    daily: list[CashPlanDaily] = Field(default_factory=list)
    # The balance at the end of each day after this month, up to the horizon,
    # one per day in order (``days`` holds this month's): the screen's line of
    # the money over time, without a date on each (ADR 0219).
    balances_ahead: list[Decimal] = Field(default_factory=list)
    months: list[CashPlanMonth]
    agenda: list[CashPlanEvent]
    bills: list[CashPlanBill]
    # Categories left out of the averages because their spending did not
    # repeat in the window (a loan paid off, a repair).
    one_off_categories: list[str] = Field(default_factory=list)
    # The same with what each spent in the window, largest first.
    one_off_lines: list[CashPlanCategoryAmount] = Field(default_factory=list)
    cards_without_cycle: list[str] = Field(default_factory=list)
    unconverted_currencies: list[str] = Field(default_factory=list)
    # People who owe you and have no day to pay: outside the projection.
    receivables_without_date: list[CashPlanReceivable] = Field(default_factory=list)


class CashPlanHistoryMonth(BaseModel):
    """A month already over, read from the accounts' own movements."""

    month: date
    # The money the month started with and ended with: start + in - out is
    # ``balance`` (moves between one's own accounts are neither in nor out).
    start: Decimal
    balance: Decimal
    inflow: Decimal
    outflow: Decimal
    spending: Decimal = Decimal("0")
    committed: Decimal = Decimal("0")
    lines: list[CashPlanDoneLine] = Field(default_factory=list)
    # As in ``CashPlanMonth``: ``balance`` less ``start``, and the part of it
    # from transfers.
    result: Decimal = Decimal("0")
    moved: Decimal = Decimal("0")


class CashPlanHistoryResponse(BaseModel):
    """The cash plan looking back: the months before this one."""

    workspace_id: uuid.UUID
    currency: str
    today: date
    months: list[CashPlanHistoryMonth]
    # The balance of every day, only when asked for (``with_daily``).
    daily: list[CashPlanDaily] = Field(default_factory=list)
    # The balance at the end of each day from the first month's first day to
    # yesterday's month end, one per day in order (ADR 0219).
    balances: list[Decimal] = Field(default_factory=list)
    unconverted_currencies: list[str] = Field(default_factory=list)


class BudgetReportLine(BaseModel):
    """One category in a month of the budget report (ADR 0081): what the
    budget planned, from the accounts and on a card, against what was done,
    from the accounts and on a card (by purchase date). ``planned`` is None
    for a category with no budget that moved money anyway."""

    category_id: uuid.UUID
    category_name: str
    group_name: Optional[str] = None
    direction: FlowDirectionEnum
    planned: Optional[Decimal] = None
    card_planned: Decimal = Decimal("0")
    actual_accounts: Decimal = Decimal("0")
    actual_card: Decimal = Decimal("0")
    actual: Decimal = Decimal("0")
    # What the category usually comes to: the average of the closed months
    # before this one; None with no history.
    average: Optional[Decimal] = None
    # The category shows what came in and what went out on lines of their
    # own, one per direction (ADR 0107).
    separate_directions: bool = False
    # Money invested or back from investments: a transfer-like category with
    # separate directions, shown apart from income and spending (ADR 0107).
    investment: bool = False
    # How flexible the category's spending is (ADR 0119); only on spending lines.
    spending_type: Optional[str] = None


class BudgetTypeSubtotal(BaseModel):
    """The month's spending lines of one spending type (ADR 0123):
    what their budgets planned, what was done in the budgeted ones, and what
    was spent in the ones with no budget. ``untyped`` gathers the categories
    with no type."""

    spending_type: str
    planned: Decimal = Decimal("0")
    actual: Decimal = Decimal("0")
    unbudgeted: Decimal = Decimal("0")


class BudgetReportMonth(BaseModel):
    month: date
    # The month under way: what was done counts up to today.
    partial: bool = False
    planned_inflow: Decimal = Decimal("0")
    planned_outflow: Decimal = Decimal("0")
    actual_inflow: Decimal = Decimal("0")
    actual_outflow: Decimal = Decimal("0")
    # Spending in categories with no budget that month.
    unbudgeted_outflow: Decimal = Decimal("0")
    lines: list[BudgetReportLine] = []
    # The spending lines by spending type, rigid to free, then untyped; they
    # add up to planned_outflow, actual_outflow and unbudgeted_outflow.
    by_spending_type: list[BudgetTypeSubtotal] = []
    # Spending this month with a type of its own (ADR 0124), which the
    # subtotals above do not read: they follow the category, as the budget.
    own_spending_types: int = 0


class BudgetPaymentMix(BaseModel):
    """How a spending category was paid over the last 90 days: the share of
    it bought on a card (0 to 1), and the monthly average on each side."""

    category_id: uuid.UUID
    card_share: Decimal
    accounts_monthly: Decimal
    card_monthly: Decimal


class BudgetDetailTransaction(BaseModel):
    """A transaction that makes up what was done in a category that month.
    ``amount`` is in the report's currency, positive when it adds to the
    category (spending for an expense, money in for an income) and negative
    for a refund; ``original_amount`` is the transaction's own."""

    id: uuid.UUID
    date: date
    description: str
    payee: Optional[str] = None
    account_id: uuid.UUID
    account_name: str
    on_card: bool
    amount: Decimal
    original_amount: Decimal
    original_currency: str
    recurring_transaction_id: Optional[uuid.UUID] = None
    installment_number: Optional[int] = None
    total_installments: Optional[int] = None
    # On a card: the due date of the bill it is paid in.
    bill_date: Optional[date] = None
    # The reporting period the user set for it, when it differs from its date.
    reporting_date: Optional[date] = None


class BudgetDetailGuess(BaseModel):
    """The transaction that most likely paid an expected recurring one that
    no transaction is linked to: same category and month, close in amount
    and date. ``pending``: still pending at the bank, so not yet done."""

    transaction_id: uuid.UUID
    date: date
    description: str
    account_name: str
    amount: Decimal
    pending: bool = False


class BudgetDetailExpected(BaseModel):
    """A recurring transaction of the category due that month: what was
    expected to come in or go out, and the transactions linked to it.
    ``status`` is ``done`` (a transaction is linked to it), ``probable`` (none
    is, but ``guess`` most likely paid it), ``scheduled`` (``guess`` is a
    pending one), ``late`` (its date passed with none) or ``upcoming``.
    A subscription found on a card has no ``recurring_id``: ``key`` names it
    in the subscriptions list, and it is never guessed or linked."""

    recurring_id: Optional[uuid.UUID] = None
    key: Optional[str] = None
    description: str
    date: date
    amount: Decimal
    on_card: bool
    status: Literal["done", "probable", "scheduled", "late", "upcoming"]
    transaction_ids: list[uuid.UUID] = []
    guess: Optional[BudgetDetailGuess] = None


class BudgetDetailMonth(BaseModel):
    month: date
    planned: Optional[Decimal] = None
    actual: Decimal = Decimal("0")


class BudgetReportCategoryDetail(BaseModel):
    """One category in one month of the budget report, opened: the budget
    and where it came from, the recurring transactions it expected, the
    transactions that made up what was done, and the months before."""

    category_id: uuid.UUID
    category_name: str
    currency: str
    today: date
    month: date
    partial: bool = False
    direction: FlowDirectionEnum
    planned: Optional[Decimal] = None
    card_planned: Decimal = Decimal("0")
    # ``recurring``: the monthly budget, set since ``budget_since``;
    # ``month``: a budget for this month alone; None: no budget.
    budget_kind: Optional[Literal["recurring", "month"]] = None
    budget_since: Optional[date] = None
    actual_accounts: Decimal = Decimal("0")
    actual_card: Decimal = Decimal("0")
    actual: Decimal = Decimal("0")
    # As on the report's line.
    average: Optional[Decimal] = None
    expected: list[BudgetDetailExpected] = []
    transactions: list[BudgetDetailTransaction] = []
    history: list[BudgetDetailMonth] = []


class PersonSettlementMonth(BaseModel):
    """One person's month in the settlements block (ADR 0177): ``expected`` is
    what the splits of their window add up to (what the cash plan projects when
    the pay day is still ahead; None for a person with no pay day), ``received``
    what was registered as paid back in the month (None in a month still ahead),
    ``paid`` what you paid them in the month, the other direction (ADR 0201)."""

    month: date
    pay_date: Optional[date] = None
    expected: Optional[Decimal] = None
    received: Optional[Decimal] = None
    paid: Optional[Decimal] = None


class PersonSettlement(BaseModel):
    """What one person of the people group owes you, over the report's months.
    ``still_missing`` is the account of the period's last month: what was
    expected in it less what they paid in it, never below zero (ADR 0199); all
    they owe now when they have no pay day."""

    member_id: uuid.UUID
    name: str
    pays_on_day: Optional[int] = None
    months: list[PersonSettlementMonth] = []
    still_missing: Decimal = Decimal("0")


class BudgetReportResponse(BaseModel):
    workspace_id: uuid.UUID
    currency: str
    today: date
    months: list[BudgetReportMonth]
    payment_mix: list[BudgetPaymentMix] = []
    # The settlements with people over the same months (ADR 0177).
    settlements: list[PersonSettlement] = []
