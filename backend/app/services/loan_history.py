"""What a hand-kept loan owed before its opening balance (ADR 0226).

A loan added today with what is owed today has nothing in the ledger before
that day, so a past net worth counted the house and not its debt. When the
loan has its whole contract, the schedule says what was owed on each earlier
day. Nothing is written: the ledger keeps starting at the opening balance.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Optional

from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction
from app.services.loan_schedule import (
    Installment,
    add_months,
    build_schedule,
    scheduled_balance_on,
    stored_readjustments,
)

ZERO = Decimal("0")


def contract_schedule(account: Account) -> Optional[list[Installment]]:
    """The loan's schedule, or None while a term of its contract is missing."""
    if (
        account.loan_original_amount is None
        or account.loan_interest_rate is None
        or account.loan_rate_period is None
        or not account.loan_term_months
        or account.loan_first_payment_date is None
        or account.loan_amortization is None
    ):
        return None
    return build_schedule(
        principal=account.loan_original_amount,
        rate_percent=account.loan_interest_rate,
        rate_period=account.loan_rate_period,
        term_months=account.loan_term_months,
        first_payment_date=account.loan_first_payment_date,
        method=account.loan_amortization,
        readjustments=stored_readjustments(account.loan_readjustments),
    )


@dataclass(frozen=True)
class LoanPast:
    """A loan's balance on the days before its opening balance."""

    opened: date
    # A month before the first installment: nothing was owed before it.
    started: date
    # Opening balance less what the contract says for its day. Kept on every
    # earlier day, so the debt does not jump on the day the loan was added.
    gap: Decimal
    schedule: list[Installment]
    due_dates: list[date]

    def signed_balance(self, day: date) -> Optional[float]:
        """The balance on ``day``, a debt as a negative number. None from the
        opening balance on: there the ledger answers."""
        if day >= self.opened:
            return None
        if day < self.started:
            return 0.0
        return -float(max(ZERO, scheduled_balance_on(self.schedule, day, self.due_dates) + self.gap))


async def loans_before_opening(
    session: AsyncSession, accounts: Iterable[Account], first_day: date, today: date
) -> dict[uuid.UUID, LoanPast]:
    """The past of each loan the contract can answer for on ``first_day`` or later.

    One query, and none from today on or when no account is a hand-kept loan
    with its whole contract. Left out: a loan whose ledger holds anything before its opening
    balance (it tells its own past), one opened with nothing owed, and one
    opened before its first installment fell due (it has no past to fill).
    """
    if first_day >= today:
        return {}
    loans = {
        account.id: account
        for account in accounts
        if account.type == "loan" and account.connection_id is None and account.loan_first_payment_date is not None
    }
    schedules = {id_: schedule for id_, loan in loans.items() if (schedule := contract_schedule(loan))}
    if not schedules:
        return {}
    is_opening = Transaction.source == "opening_balance"
    owed = case((Transaction.type == "debit", Transaction.amount), else_=-Transaction.amount)
    rows = await session.execute(
        select(
            Transaction.account_id,
            func.min(Transaction.date),
            func.min(case((is_opening, Transaction.date))),
            func.sum(case((is_opening, owed), else_=0)),
        )
        .where(
            Transaction.account_id.in_(list(schedules)),
            Transaction.is_ignored == False,
            Transaction.status == "posted",
        )
        .group_by(Transaction.account_id)
    )
    past: dict[uuid.UUID, LoanPast] = {}
    for account_id, first_row, opened, opening in rows.all():
        schedule = schedules[account_id]
        due_dates = [row.due_date for row in schedule]
        if opened is None or first_row < opened or not first_day < opened <= today or due_dates[0] >= opened:
            continue
        debt = Decimal(str(opening))
        if debt <= 0:
            continue
        past[account_id] = LoanPast(
            opened=opened,
            started=add_months(due_dates[0], -1),
            gap=debt - scheduled_balance_on(schedule, opened, due_dates),
            schedule=schedule,
            due_dates=due_dates,
        )
    return past
