"""Where the money came from and where it went in a period (ADR 0223)."""
import uuid
from datetime import date
from datetime import date as date_type
from decimal import Decimal
from typing import Literal, Optional

from pydantic import BaseModel, Field

MoneyMapGroup = Literal[
    "income", "expenses", "contributions", "withdrawals", "moved_in", "moved_out", "paid_back", "advanced",
]
# Whose part the map reads (ADR 0230): the person's own, or that and, in nodes
# apart, what was paid for others and what they paid back.
MoneyMapScope = Literal["mine", "all"]

# What the spending is grouped by (ADR 0226); everything else stays by category.
MoneyMapGroupBy = Literal["category", "spending_type", "nature"]
# Each expense is of one nature, the first that fits in this order.
# ``budget`` is only forecast: what is left of a budget has no nature yet (ADR 0228).
MoneyMapNature = Literal["debt", "installment", "subscription", "recurring", "habit", "one_off", "budget"]
# What a forecast is read from (ADR 0228): a row already there that counts on
# a day ahead, a dated flow, a card's next installment or subscription, what is
# left of a budget, or the pace of the last months.
MoneyMapForecastKind = Literal["booked", "dated", "installment", "subscription", "budget", "typical"]
# What parts the map's result from the cash plan's (ADR 0228).
MoneyMapBridgeKey = Literal[
    "card_purchases", "card_bills", "budget_on_card", "withdrawals", "contributions", "moved", "people", "other_month",
    "own_accounts", "other",
]


class MoneyMapCategory(BaseModel):
    """A category's part. ``key`` is its id, or ``uncategorized``; in
    ``paid_back`` and ``advanced`` a person's, or ``reimbursed``."""

    key: str
    category_id: Optional[uuid.UUID] = None
    name: Optional[str] = None  # None: no category, or no person
    icon: Optional[str] = None
    color: Optional[str] = None
    amount: Decimal
    # The part of ``amount`` still to come this month (ADR 0228).
    forecast: Decimal = Decimal("0")
    count: int  # transactions in it, none for what is forecast


class MoneyMapNode(MoneyMapCategory):
    """One node on one side of the map: a category, or with the spending
    grouped another way a spending type (``untyped`` for none) or a nature.

    ``amount`` is in the group's own direction, so a spending category that
    got back more than it spent is negative in ``expenses``. With ``group``,
    ``key`` names the node."""

    group: MoneyMapGroup
    # The categories inside a spending type or a nature; they add up to it.
    categories: list[MoneyMapCategory] = Field(default_factory=list)


class MoneyMapBridgeLine(BaseModel):
    key: MoneyMapBridgeKey
    amount: Decimal  # what it adds to the result, or takes off
    forecast: Decimal = Decimal("0")  # the card purchases still to come, in their line


class MoneyMapForecast(BaseModel):
    """What the month under way still expects (ADR 0228): the part of each
    total that is forecast, and the way from the map's result to the cash
    plan's. ``result`` plus the ``bridge`` lines is ``cash_result``."""

    today: date  # what is after it is forecast
    result_today: Decimal
    income: Decimal
    expenses: Decimal
    contributions: Decimal
    withdrawals: Decimal
    moved_in: Decimal
    moved_out: Decimal
    paid_back: Decimal = Decimal("0")
    advanced: Decimal = Decimal("0")
    cash_result: Decimal
    bridge: list[MoneyMapBridgeLine]


class MoneyMapResponse(BaseModel):
    """What was done from ``start`` to ``end``; with ``forecast``, the whole
    month under way, what is still to come included in every figure.

    ``result`` is ``income`` less ``expenses``. ``surplus`` is what was left
    after the money that moves: ``result`` plus what came back
    (``withdrawals``, ``moved_in``) less what was set aside or lent
    (``contributions``, ``moved_out``).

    With ``scope`` ``all`` there are also ``advanced``, what was paid for
    other people, and ``paid_back``, what they gave back: both are in
    ``result``, and ``income`` and ``expenses`` are still only the person's
    own (ADR 0230)."""

    start: date
    end: date
    currency: str
    scope: MoneyMapScope = "mine"
    income: Decimal
    expenses: Decimal
    result: Decimal
    contributions: Decimal
    withdrawals: Decimal
    moved_in: Decimal
    moved_out: Decimal
    paid_back: Decimal = Decimal("0")
    advanced: Decimal = Decimal("0")
    surplus: Decimal
    # Money that went into an investment and came back on the same day in the
    # same amount: on neither side, said apart.
    round_trips: Decimal = Decimal("0")
    round_trip_count: int = 0
    nodes: list[MoneyMapNode] = Field(default_factory=list)
    # Currencies with no rate: their rows are not in the map.
    unconverted_currencies: list[str] = Field(default_factory=list)
    # None unless asked for, and only for the month under way with every account.
    forecast: Optional[MoneyMapForecast] = None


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


class MoneyMapForecastRow(BaseModel):
    """Something a node still expects this month (ADR 0228)."""

    kind: MoneyMapForecastKind
    name: Optional[str] = None  # None for a budget or a pace: its category names it
    date: Optional[date_type] = None  # None: spread over the days left
    on_card: bool
    category_name: Optional[str] = None
    amount: Decimal


class MoneyMapTransactionsResponse(BaseModel):
    """The rows a node is made of, and with the forecast what it still
    expects. ``total`` is the node's amount: both together."""

    currency: str
    total: Decimal
    transactions: list[MoneyMapTransaction]
    forecast: list[MoneyMapForecastRow] = Field(default_factory=list)
