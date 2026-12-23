"""The portfolio read as a whole: allocation and return month by month (ADR 0133)."""
import uuid
from datetime import date
from decimal import Decimal
from typing import Optional

from pydantic import BaseModel, Field

from app.schemas.asset import LeftOutHoldingRead


class AllocationHolding(BaseModel):
    """One holding behind a slice, so a wrong class or liquidity can be found."""

    #: None for the money in the accounts (`kind` "cash").
    asset_id: Optional[uuid.UUID] = None
    name: str
    asset_class: str
    liquidity: str
    #: What decided the class (`manual`, `provider`, `type`, `name`, `default`).
    source: Optional[str] = None
    indexer: Optional[str] = None
    indexer_pct: Optional[float] = None
    fixed_rate: Optional[float] = None
    value: Decimal
    #: `holding`, `contract` (what a contract still owes, exposure view) or `cash`.
    kind: str = "holding"


class AllocationSlice(BaseModel):
    """One class or one liquidity level and what it weighs."""

    key: str
    value: Decimal
    #: Share of the total of its view, in percent (0 to 100).
    share: float
    count: int = 0
    #: What is behind the slice, largest first.
    holdings: list[AllocationHolding] = Field(default_factory=list)


class AllocationView(BaseModel):
    total: Decimal
    by_class: list[AllocationSlice] = Field(default_factory=list)
    by_liquidity: list[AllocationSlice] = Field(default_factory=list)


class UnpricedHolding(BaseModel):
    """A holding left out of the totals: no exchange rate for its currency."""

    asset_id: uuid.UUID
    name: str
    currency: str


class PortfolioAllocationRead(BaseModel):
    currency: str
    #: The financial holdings only: fixed income, stocks, funds, pension, crypto
    #: and what is not classified yet. No property, vehicle or thing being paid off.
    portfolio: AllocationView
    #: Everything owned: the holdings and the money in the accounts (`cash`).
    wealth: AllocationView
    #: Everything owned with the assets being paid off valued in full: what was
    #: paid plus what their contracts still owe (the balance on the Debts page,
    #: ADR 0140). Not net worth: the balance owed is not taken off (ADR 0141).
    exposure: Optional[AllocationView] = None
    #: What those contracts still owe, the part `exposure` adds to `wealth`.
    contracts_owed: Decimal = Decimal("0")
    cash: Decimal
    unpriced: list[UnpricedHolding] = Field(default_factory=list)
    #: Holdings that read as `other`: the portfolio is clearer once they are classified.
    unclassified_count: int = 0


class MonthlyReturn(BaseModel):
    #: First day of the month.
    month: date
    #: The portfolio's time-weighted return in the month, in percent.
    portfolio: Optional[float] = None
    #: The CDI over the same days, in percent; None when the index is not available.
    cdi: Optional[float] = None
    #: portfolio − cdi, in percentage points.
    excess: Optional[float] = None
    #: The IPCA's change in the month, in percent (ADR 0142); None until the IBGE
    #: publishes it (the running month) or when the index is not available.
    ipca: Optional[float] = None
    #: portfolio − ipca, in percentage points.
    ipca_excess: Optional[float] = None
    #: The month is still running: its return is up to the last day measured.
    partial: bool = False
    #: What the holdings paid out in the month (dividends, interest on equity,
    #: coupons, net of the tax withheld; ADR 0139), in the viewer's currency.
    incomes: Decimal = Decimal("0")
    #: The month's measurement starts on this day, not on the 1st: the first
    #: day any holding had a reported value (ADR 0222). The CDI is taken over
    #: the same days and the month is not compared with the IPCA.
    measured_from: Optional[date] = None
    #: How much of what was held the month's return reads, by value, averaged
    #: over its days, in percent; None in a month with no return (ADR 0222).
    coverage_percent: Optional[float] = None
    #: The holdings left out for part of the month or all of it.
    left_out: list[LeftOutHoldingRead] = Field(default_factory=list)


class PortfolioMonthlyReturnsRead(BaseModel):
    months: int
    #: The currency `incomes` are in.
    currency: str = "BRL"
    start_date: date
    end_date: date
    #: Whether the CDI could be read (the benchmark switch is on and the source answered).
    cdi_available: bool = False
    items: list[MonthlyReturn] = Field(default_factory=list)
    #: The return over the whole range, compounded, in percent.
    portfolio_return: Optional[float] = None
    cdi_return: Optional[float] = None
    #: The portfolio's return as a share of the CDI's (110 is "110% do CDI").
    pct_of_cdi: Optional[float] = None
    #: Months the portfolio beat the CDI, out of the months both were measured.
    months_above_cdi: int = 0
    months_compared: int = 0
    #: Whether the IPCA could be read (ADR 0142).
    ipca_available: bool = False
    #: The IPCA over the months it was published and the portfolio measured, compounded.
    ipca_return: Optional[float] = None
    #: The portfolio's return above inflation over those months, in percent:
    #: (1 + portfolio) / (1 + ipca) − 1.
    real_return: Optional[float] = None
    months_above_ipca: int = 0
    months_compared_ipca: int = 0
    holdings_count: int = 0
    #: When the range starts with holdings but none with a value the bank or
    #: the market reported (only purchase prices), the day the first one had
    #: it; the months before are not measured (ADR 0222).
    observed_from: Optional[date] = None
    #: The lowest coverage among the months measured.
    coverage_percent: Optional[float] = None
    #: Holdings left out of the comparison because their value is only what was
    #: paid into them (a fund paid in by capital calls): they have no market return.
    excluded_count: int = 0
    #: What the holdings paid out over the whole range (ADR 0139).
    incomes_total: Decimal = Decimal("0")


# --- commitments against the liquid reserve (ADR 0134) -------------------------


class CommitmentMonth(BaseModel):
    month: date
    #: What the bills linked to assets pay that month, in the primary currency.
    amount: Decimal
    #: From the first month to this one.
    cumulative: Decimal


class CommitmentAsset(BaseModel):
    asset_id: uuid.UUID
    name: str
    asset_class: Optional[str] = None
    next_date: Optional[date] = None
    next_amount: Optional[Decimal] = None
    #: What its bills pay inside the horizon.
    in_horizon: Decimal
    #: What its bills pay up to their end; null when one has no end date.
    remaining: Optional[Decimal] = None
    last_date: Optional[date] = None
    open_ended: bool = False
    #: The contract's total less what was paid and what the bills still pay,
    #: in the primary currency; null without a contract total or with a bill
    #: that has no end date.
    uncovered: Optional[Decimal] = None


class LiquidReserve(BaseModel):
    #: Money in the liquid accounts, never below zero.
    cash: Decimal
    #: Holdings that can be sold any day (the `liquid` ones of the portfolio).
    liquid_holdings: Decimal
    total: Decimal


class InvestmentCommitmentsRead(BaseModel):
    currency: str
    months: int
    start_date: date
    end_date: date
    items: list[CommitmentMonth]
    assets: list[CommitmentAsset]
    total_in_horizon: Decimal
    reserve: LiquidReserve
    #: The first month whose cumulative commitments pass the reserve, with no
    #: income counted; null when the reserve covers the whole horizon.
    exceeds_reserve_month: Optional[date] = None
    #: Bill currencies with no rate, left out instead of counted 1:1.
    unconverted_currencies: list[str] = []


# --- target allocation (ADR 0135) ----------------------------------------------


class AllocationTargetItem(BaseModel):
    asset_class: str
    target_pct: Decimal = Field(gt=0, le=100, max_digits=5, decimal_places=2)


class AllocationTargetsWrite(BaseModel):
    #: Every target at once; they add up to 100, or the list is empty to drop them.
    targets: list[AllocationTargetItem] = Field(max_length=20)


class AllocationDeviation(BaseModel):
    asset_class: str
    value: Decimal
    #: Share of the portfolio today, in percent.
    current_pct: float
    #: Null for a class held with no target (its target reads as 0).
    target_pct: Optional[Decimal] = None
    #: current - target, in percentage points.
    deviation_pp: float
    #: What the class holds above (positive) or below (negative) its target, in money.
    deviation_value: Decimal
    out_of_plan: bool


class AllocationTargetsRead(BaseModel):
    currency: str
    #: The portfolio's total today (the allocation's `portfolio` view).
    total: Decimal
    #: How far a class may drift, in percentage points, before it reads as out of plan.
    tolerance_pp: float
    targets: list[AllocationTargetItem]
    rows: list[AllocationDeviation]
    out_of_plan_count: int


class AssetIncomeItem(BaseModel):
    """One payout a holding made into an account (ADR 0139)."""

    id: uuid.UUID
    asset_id: uuid.UUID
    asset_name: str
    ticker: Optional[str] = None
    #: The account transaction it was read from.
    transaction_id: Optional[uuid.UUID] = None
    #: dividend, jcp, income, coupon, amortization, or tax (withheld; negative).
    kind: str
    date: date
    #: Signed, in its own currency: positive paid out, negative tax withheld.
    amount: Decimal
    currency: str
    #: In the viewer's currency; None when no rate is known for its day.
    amount_primary: Optional[Decimal] = None


class AssetIncomeTotal(BaseModel):
    asset_id: uuid.UUID
    asset_name: str
    ticker: Optional[str] = None
    #: Net of the tax withheld, in the viewer's currency.
    total: Decimal
    count: int


class AssetIncomesRead(BaseModel):
    start_date: date
    end_date: date
    currency: str
    items: list[AssetIncomeItem] = Field(default_factory=list)
    #: Each holding's net payouts in the range, largest first.
    by_asset: list[AssetIncomeTotal] = Field(default_factory=list)
    #: Net of the tax withheld, in the viewer's currency.
    total: Decimal = Decimal("0")
    #: Payout currencies with no rate on their day, left out of the totals.
    unconverted_currencies: list[str] = Field(default_factory=list)
