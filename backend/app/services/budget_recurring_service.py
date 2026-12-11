"""Registered recurring transactions, as a budget suggestion reads them (ADR 0105).

A suggestion used to average everything a category spent, a recurring bill
included, so a bill that ended kept weighing and one that began took months to
show. Here the bill is taken out of the average and counted once, from its
schedule: the transactions linked to a registered recurring transaction leave
the history, and what its schedule puts in the month asked for is added.

Only what a person (or a detection run) registered is read. A transaction that
only looks like one is not linked, so it stays in the average.
"""

import uuid
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.recurring_transaction import RecurringTransaction
from app.models.recurring_transaction_category_line import RecurringTransactionCategoryLine
from app.services.fx_rate_service import convert_or_none
from app.services.recurring_transaction_service import get_occurrences_in_range

CENT = Decimal("0.01")


@dataclass
class MonthRecurring:
    """What one category owes through registered recurring transactions in a month."""

    amount: Decimal = Decimal("0")
    card_amount: Decimal = Decimal("0")
    # Registered recurring transactions that put something in the month.
    count: int = 0


@dataclass
class BudgetRecurring:
    by_category: dict[uuid.UUID, MonthRecurring] = field(default_factory=dict)


async def budget_recurring(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    month: date,
    currency: str,
) -> BudgetRecurring:
    """The expenses the registered schedules put in ``month``, by category.

    Every occurrence of an active schedule that falls in the month counts, by
    the schedule alone: a transaction already generated for it is not added a
    second time. A schedule that ended, was switched off or has no occurrence
    in the month adds nothing. A schedule on a credit card counts on the card.
    Income schedules, schedules with no category, and amounts with no stored
    rate to the viewer's currency are left out.
    """
    first = month.replace(day=1)
    following = date(first.year + (first.month == 12), first.month % 12 + 1, 1)
    out = BudgetRecurring()
    schedules = (
        await session.execute(
            select(RecurringTransaction).where(
                RecurringTransaction.workspace_id == workspace_id,
                RecurringTransaction.is_active.is_(True),
                RecurringTransaction.type == "debit",
            )
        )
    ).scalars().all()
    if not schedules:
        return out

    card_accounts = set(
        (
            await session.execute(
                select(Account.id).where(Account.workspace_id == workspace_id, Account.type == "credit_card")
            )
        ).scalars()
    )
    lines: dict[uuid.UUID, list[tuple[uuid.UUID, Decimal]]] = {}
    with_lines = [s.id for s in schedules if s.has_category_lines]
    if with_lines:
        for rid, cid, amount in (
            await session.execute(
                select(
                    RecurringTransactionCategoryLine.recurring_transaction_id,
                    RecurringTransactionCategoryLine.category_id,
                    RecurringTransactionCategoryLine.amount,
                ).where(RecurringTransactionCategoryLine.recurring_transaction_id.in_(with_lines))
            )
        ).all():
            lines.setdefault(rid, []).append((cid, Decimal(str(amount))))

    for schedule in schedules:
        occurrences = get_occurrences_in_range(
            schedule.start_date,
            schedule.frequency,
            schedule.end_date,
            first,
            following,
            intended_day=schedule.day_of_month,
            weekend_adjustment=schedule.weekend_adjustment or "none",
        )
        if not occurrences:
            continue
        parts = lines.get(schedule.id, []) if schedule.has_category_lines else (
            [(schedule.category_id, Decimal(str(schedule.amount)))] if schedule.category_id else []
        )
        counted = False
        for category_id, amount in parts:
            value, _ = await convert_or_none(
                session, abs(amount), schedule.currency, currency, first, allow_fetch=False
            )
            if value is None:
                continue
            total = value * len(occurrences)
            entry = out.by_category.setdefault(category_id, MonthRecurring())
            entry.amount += total
            if schedule.account_id in card_accounts:
                entry.card_amount += total
            if not counted:
                entry.count += 1
                counted = True
    return out
