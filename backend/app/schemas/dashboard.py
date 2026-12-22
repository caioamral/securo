from datetime import date
from decimal import Decimal
from typing import Optional

from pydantic import BaseModel, Field


class MonthCompare(BaseModel):
    """A month's income and expenses up to a day, next to the previous month's
    up to the same day (the whole month when it is shorter)."""

    currency: str
    month: date
    through_day: int
    previous_through_day: int
    income: float
    expenses: float
    result: float
    previous_income: float
    previous_expenses: float
    previous_result: float


class DashboardSummary(BaseModel):
    total_balance: dict[str, float]  # currency -> amount
    total_balance_primary: float = 0.0  # consolidated in primary currency
    projected_balance: dict[str, float] = Field(
        default_factory=dict
    )  # current balance plus forecast rows
    projected_balance_primary: float = 0.0  # consolidated projected balance
    balance_date: str  # ISO date string, e.g. "2026-03-02"
    monthly_income: float
    monthly_expenses: float
    monthly_income_primary: float = 0.0
    monthly_expenses_primary: float = 0.0
    projected_income: float = 0.0
    projected_expenses: float = 0.0
    projected_income_primary: float = 0.0
    projected_expenses_primary: float = 0.0
    accounts_count: int
    pending_categorization: int
    pending_categorization_amount: float
    assets_value: dict[str, float] = Field(default_factory=dict)  # currency -> total asset value
    assets_value_primary: float = 0.0
    # Liquid / near-liquid cash (checking + savings + wallet). Not investments.
    cash_balance: dict[str, float] = Field(default_factory=dict)
    cash_balance_primary: float = 0.0
    # Brokerage / investment *accounts* (type=investment). Distinct from assets_value.
    investment_accounts: dict[str, float] = Field(default_factory=dict)
    investment_accounts_primary: float = 0.0
    # What the contracts being paid off (a property off-plan, a consortium quota,
    # a fund's committed capital) still owe, for the assets worth what was paid
    # into them: that balance is not in their value, so not in net worth. Shown
    # beside it: those assets in full are `assets_value_primary` plus this, the
    # debt this, and net worth is the same (ADR 0149).
    contracts_owed_primary: float = 0.0
    primary_currency: str = "USD"
    # No real FX rate for at least one currency bucket: the *_primary totals
    # sum that bucket at 1:1, so they are an estimate, not a conversion.
    # Same flag the account list carries (issue #1165).
    fx_fallback: bool = False
    # Net pending balance from group splits (in primary currency).
    # Negative = the user is a net debtor (others paid for them, debt
    # owed). Positive = the user is a net creditor (paid for others,
    # waiting to be paid back). Computed from group balance lines so
    # it already accounts for any partial settlements.
    pending_shares_net: float = 0.0


class SpendingByCategory(BaseModel):
    category_id: Optional[str]
    category_name: str
    category_icon: str
    category_color: str
    # The actuals (posted rows and card purchases already made, ADR 0131),
    # so the breakdown sums to the expenses card.
    total: float
    # Actual plus forecast, mirroring the card's projected sub-line.
    projected_total: float = 0.0
    percentage: float


class CategoryAverage(BaseModel):
    """A category's monthly average over the closed months before a month;
    None when it had spending in too few of them for one."""

    category_id: str
    average: Optional[float] = None
    months_with_spend: int


class CategoryAverageResponse(BaseModel):
    month: date
    months_analyzed: int
    items: list[CategoryAverage]


class MonthlyTrend(BaseModel):
    month: str  # "2026-01"
    income: float
    expenses: float


class DailyBalance(BaseModel):
    day: int
    balance: Optional[float]  # None for future days beyond cutoff


class DailyBaseline(BaseModel):
    day: int
    median: Optional[float] = None  # None when fewer than 2 months contribute
    lower_quartile: Optional[float] = None  # None when fewer than 3 contribute
    upper_quartile: Optional[float] = None  # None when fewer than 3 contribute


class BalanceHistory(BaseModel):
    current: list[DailyBalance]
    # True when the curve counts linked rows for the user's share only
    # (netting); False when it is the real balance, including when netting was
    # asked for but the chart is scoped to some accounts.
    netted: bool = False
    opening_balance: float
    baseline: list[DailyBaseline]  # cumulative change since month opening
    comparison: Optional[list[DailyBalance]] = None
    # The months ("YYYY-MM") the chart was compared to: the ones asked for,
    # or when none were, those with data among the previous 12.
    comparison_months: list[str] = []
    comparison_month: Optional[str] = None
    comparison_opening_balance: Optional[float] = None


class ProjectedCategoryLine(BaseModel):
    """One part of a projected occurrence of a split recurring template."""

    category_id: str
    category_name: Optional[str] = None
    category_icon: Optional[str] = None
    category_color: Optional[str] = None
    amount: float
    treat_as_transfer: bool = False
    pnl_direction: str = "expense"


class ProjectedTransaction(BaseModel):
    recurring_id: str
    account_id: Optional[str] = None
    description: str
    amount: float
    amount_primary: Optional[float] = None
    currency: str
    type: str  # debit, credit
    date: str  # YYYY-MM-DD
    # The date the month list files it under: the card bill's due date in
    # accrual mode, else ``date``.
    reporting_date: Optional[str] = None
    category_id: Optional[str]
    category_name: Optional[str]
    category_icon: Optional[str]
    category_color: Optional[str] = None
    category_treat_as_transfer: bool = False
    # "income" or "expense": the total the occurrence counts in (#1177).
    pnl_direction: str = "expense"
    # Split template: `category_*` are empty and the parts are listed here.
    has_category_lines: bool = False
    category_lines: list[ProjectedCategoryLine] = []


class GettingStartedProgress(BaseModel):
    """Which first steps the workspace has already taken."""

    accounts: bool
    transactions: bool
    bank_connection: bool
    budget: bool
    goal: bool
    shared: bool
    assets: bool = False
    rules_reviewed: bool = False
    insight_seen: bool = False
    trail_dismissed: bool = False


class UpcomingItem(BaseModel):
    """One dated flow of the "what is coming" card."""

    date: date
    title: str
    # The category, for a flow that has one.
    subtitle: Optional[str] = None
    # "bill" (a card bill, named after the card), "person" (what a person you
    # split with owes you) or "dated" (a recurring or planned flow).
    kind: str
    amount: Decimal
    estimated: bool = False


class UpcomingSide(BaseModel):
    """One side of the card: the first flows, and what the rest adds up to."""

    total: Decimal
    items: list[UpcomingItem]
    hidden_count: int = 0
    hidden_total: Decimal = Decimal("0")


class UpcomingResponse(BaseModel):
    currency: str
    today: date
    window_end: date
    outflow: UpcomingSide
    inflow: UpcomingSide
