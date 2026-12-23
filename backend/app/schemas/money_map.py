"""Where the money came from and where it went in a period (ADR 0223)."""
import uuid
from datetime import date
from decimal import Decimal
from typing import Literal, Optional

from pydantic import BaseModel, Field

MoneyMapGroup = Literal["income", "expenses", "contributions", "withdrawals", "moved_in", "moved_out"]

# What the spending is grouped by (ADR 0225); everything else stays by category.
MoneyMapGroupBy = Literal["category", "spending_type", "nature"]
# Each expense is of one nature, the first that fits in this order.
MoneyMapNature = Literal["debt", "installment", "subscription", "recurring", "habit", "one_off"]


class MoneyMapCategory(BaseModel):
    """A category's part. ``key`` is its id, or ``uncategorized``."""

    key: str
    category_id: Optional[uuid.UUID] = None
    name: Optional[str] = None  # None: no category
    icon: Optional[str] = None
    color: Optional[str] = None
    amount: Decimal
    count: int  # transactions in it


class MoneyMapNode(MoneyMapCategory):
    """One node on one side of the map: a category, or with the spending
    grouped another way a spending type (``untyped`` for none) or a nature.

    ``amount`` is in the group's own direction, so a spending category that
    got back more than it spent is negative in ``expenses``. With ``group``,
    ``key`` names the node."""

    group: MoneyMapGroup
    # The categories inside a spending type or a nature; they add up to it.
    categories: list[MoneyMapCategory] = Field(default_factory=list)


class MoneyMapResponse(BaseModel):
    """What was done from ``start`` to ``end``, never what is forecast.

    ``result`` is ``income`` less ``expenses``. ``surplus`` is what was left
    after the money that moves: ``result`` plus what came back
    (``withdrawals``, ``moved_in``) less what was set aside or lent
    (``contributions``, ``moved_out``)."""

    start: date
    end: date
    currency: str
    income: Decimal
    expenses: Decimal
    result: Decimal
    contributions: Decimal
    withdrawals: Decimal
    moved_in: Decimal
    moved_out: Decimal
    surplus: Decimal
    # Money that went into an investment and came back on the same day in the
    # same amount: on neither side, said apart.
    round_trips: Decimal = Decimal("0")
    round_trip_count: int = 0
    nodes: list[MoneyMapNode] = Field(default_factory=list)
    # Currencies with no rate: their rows are not in the map.
    unconverted_currencies: list[str] = Field(default_factory=list)


class MoneyMapTransaction(BaseModel):
    """A transaction, or the part of it, inside a node."""

    transaction_id: uuid.UUID
    date: date  # the day it counts on
    name: str
    account_name: str
    category_name: Optional[str] = None
    # In the group's direction and the map's currency; a refund is negative.
    amount: Decimal
    # The whole row, when only part of it is in the node.
    whole: Optional[Decimal] = None
    whole_currency: Optional[str] = None


class MoneyMapTransactionsResponse(BaseModel):
    """The rows a node is made of. ``total`` is the node's amount."""

    currency: str
    total: Decimal
    transactions: list[MoneyMapTransaction]
