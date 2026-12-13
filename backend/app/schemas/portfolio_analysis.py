"""The portfolio read as a whole: allocation and return month by month (ADR 0133)."""
import uuid
from datetime import date
from decimal import Decimal
from typing import Optional

from pydantic import BaseModel, Field


class AllocationSlice(BaseModel):
    """One class or one liquidity level and what it weighs."""

    key: str
    value: Decimal
    #: Share of the total of its view, in percent (0 to 100).
    share: float
    count: int = 0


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
    #: The month is still running: its return is up to the last day measured.
    partial: bool = False


class PortfolioMonthlyReturnsRead(BaseModel):
    months: int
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
    holdings_count: int = 0
