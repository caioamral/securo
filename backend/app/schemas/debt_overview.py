"""Everything owed, in one view (ADR 0126)."""
import uuid
from datetime import date
from decimal import Decimal
from typing import Literal, Optional

from pydantic import BaseModel, Field

# loan: a loan or financing account. revolving: a card whose recent bill
# charged interest. overdraft: a checking account below zero. card_bill: what
# a card holds today, to pay on its bills. installments: a purchase's
# installments not yet charged to the card. contract: an asset still being
# paid off under a contract, a property off-plan, a consortium quota or a
# fund's committed capital (ADR 0140).
DebtKind = Literal["loan", "revolving", "overdraft", "card_bill", "installments", "contract"]


class DebtItem(BaseModel):
    kind: DebtKind
    name: str
    account_id: Optional[uuid.UUID] = None
    loan_kind: Optional[str] = None
    # The account's (or the purchase's) own currency; amounts below are in
    # the workspace currency.
    currency: str
    balance: Decimal
    monthly_payment: Optional[Decimal] = None
    # The contract's rate as entered, and the period it is quoted in.
    interest_rate: Optional[Decimal] = None
    rate_period: Optional[str] = None
    # The contract's correction index (ADR 0127): interest_remaining and
    # payoff_date start from the balance with the index so far, never the
    # index still to come.
    index: Optional[str] = None
    interest_paid_12m: Decimal = Decimal("0")
    # Read from the contract schedule rather than from split payments, or
    # from the recent charges on a card or checking account.
    interest_paid_estimated: bool = False
    interest_remaining: Optional[Decimal] = None
    interest_next_12m: Optional[Decimal] = None
    payoff_date: Optional[date] = None
    # 0 to 1: how much of the original amount was paid.
    progress: Optional[Decimal] = None
    # A loan without the contract terms the schedule needs.
    missing_terms: list[str] = Field(default_factory=list)
    # A debt with no schedule (an informal loan, an overdraft): the day the
    # balance last went below zero.
    open_since: Optional[date] = None
    # Installments: how many are left of how many.
    remaining_installments: Optional[int] = None
    total_installments: Optional[int] = None
    # A contract: the asset it pays into, the part of its contract no
    # installment schedules yet (in `balance` too), and whether a bill has no
    # end date, so the balance is only what the contract says or unknown.
    asset_id: Optional[uuid.UUID] = None
    # A contract's next payment (a monthly installment, a yearly call) and
    # what its bills pay in the next 30 days, its share of monthly_cost.
    # monthly_payment is then only its monthly bills.
    next_payment: Optional[Decimal] = None
    next_payment_date: Optional[date] = None
    due_next_30_days: Optional[Decimal] = None
    unscheduled: Optional[Decimal] = None
    open_ended: bool = False
    balance_unknown: bool = False
    # An installments purchase split with people (ADR 0180): the person's own
    # part and the others', each of the whole purchase (whatever the scope),
    # and who the others are. `balance` is the part the scope reads.
    mine_balance: Optional[Decimal] = None
    others_balance: Optional[Decimal] = None
    others: list[str] = Field(default_factory=list)


# Where a share of monthly_cost comes from.
CostGroup = Literal["loans", "contracts", "installments"]


class DebtCostPart(BaseModel):
    """One item's share of the summary's monthly_cost; the parts add up to it."""

    group: CostGroup
    name: str
    account_id: Optional[uuid.UUID] = None
    amount: Decimal


class DebtSummary(BaseModel):
    # What costs interest plus the contracts being paid off (ADR 0140).
    total_debt: Decimal
    total_contracts: Decimal = Decimal("0")
    total_commitments: Decimal
    grand_total: Decimal
    # Loan payments, what the contracts pay in the next 30 days and the
    # installments due next month.
    monthly_cost: Decimal
    # The average income of the closed months read, and how many there were.
    average_income: Optional[Decimal] = None
    income_months: int = 0
    # monthly_cost / average_income; None without income.
    income_share: Optional[Decimal] = None
    interest_paid_12m: Decimal
    interest_next_12m: Decimal
    # Part of interest_next_12m is projected from recent card or overdraft charges.
    interest_next_12m_estimated: bool = False
    # The last known end among the debts and commitments.
    debt_free_on: Optional[date] = None
    # Some debt has no end date, so debt_free_on is not the whole story.
    debt_free_on_partial: bool = False


class DebtOverviewResponse(BaseModel):
    workspace_id: uuid.UUID
    # Whose part the figures read (ADR 0180).
    scope: Literal["all", "mine", "others"] = "all"
    currency: str
    today: date
    summary: DebtSummary
    # monthly_cost item by item: loan payments, what the contracts pay in the
    # next 30 days and next month's installments, largest first in each group.
    monthly_cost_parts: list[DebtCostPart] = Field(default_factory=list)
    # Costs interest: loans with a rate, revolving card credit, overdraft.
    with_interest: list[DebtItem] = Field(default_factory=list)
    # Costs no interest: bills to pay, installments, interest-free loans.
    without_interest: list[DebtItem] = Field(default_factory=list)
    # Assets still being paid off under a contract: a property off-plan, a
    # consortium quota, a fund's committed capital. Debt, though no interest
    # is charged.
    contracts: list[DebtItem] = Field(default_factory=list)
    unconverted_currencies: list[str] = Field(default_factory=list)
