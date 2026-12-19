"""What is free to spend until the end of the month (ADR 0085)."""
import uuid
from datetime import date
from decimal import Decimal
from typing import Optional

from pydantic import BaseModel, Field


class FreeToSpendBill(BaseModel):
    """A card bill that falls due before the month ends."""

    account_id: uuid.UUID
    account_name: str
    due_date: date
    amount: Decimal
    # The bill is still open: part of it is an estimate, not yet on the card.
    estimated: bool = False


class FreeToSpendCommitment(BaseModel):
    """A recurring outflow from the accounts that has not happened yet this month."""

    name: str
    date: date
    amount: Decimal


class FreeToSpendIncoming(BaseModel):
    """An income with a date that has not arrived yet this month. It is shown,
    never added to what is free."""

    name: str
    date: date
    amount: Decimal


class FreeToSpendAwaiting(BaseModel):
    """What a person with no day to pay owes you (ADR 0175). Listed, never
    counted: nothing says when it arrives."""

    name: str
    amount: Decimal


class FreeToSpendGoal(BaseModel):
    """What an active goal with a date asks to be set aside each month."""

    goal_id: uuid.UUID
    name: str
    amount: Decimal


class FreeToSpendResponse(BaseModel):
    workspace_id: uuid.UUID
    currency: str
    today: date
    month_end: date
    # Days left in the month, today included.
    days_left: int
    # Money in the liquid accounts today.
    available_now: Decimal
    bills: list[FreeToSpendBill] = Field(default_factory=list)
    bills_total: Decimal
    commitments: list[FreeToSpendCommitment] = Field(default_factory=list)
    commitments_total: Decimal
    goals: list[FreeToSpendGoal] = Field(default_factory=list)
    goals_total: Decimal
    # available_now - bills_total - commitments_total - goals_total; negative
    # when the month's obligations pass what is in the accounts.
    free: Decimal
    # Income still to come by the month's end that has a date (a recurring
    # credit or a pattern on schedule; an estimate is left out). Not counted in
    # `free`; `free_with_incoming` is free plus it, None when there is none.
    incoming: list[FreeToSpendIncoming] = Field(default_factory=list)
    incoming_total: Decimal = Decimal("0")
    free_with_incoming: Optional[Decimal] = None
    # People who owe you and have no day to pay, apart from everything above.
    awaiting: list[FreeToSpendAwaiting] = Field(default_factory=list)
    # free / days_left, or None when free is not positive.
    per_day: Optional[Decimal] = None
    # What was spent this month, up to today: card bills paid and the
    # categories that spend. Money moved to investments or between one's own
    # accounts, and what was paid into an asset, are not in it.
    spent_so_far: Decimal
    # What was paid into an asset this month, up to today (a consortium, a
    # property's installments: rows linked to the asset, ADR 0090).
    committed_so_far: Decimal = Decimal("0")
    # What the cards already hold on bills that fall due next month: it will
    # reduce next month's free amount, not this one's.
    next_cycle_card: Decimal = Decimal("0")
    next_month: date
    unconverted_currencies: list[str] = Field(default_factory=list)
