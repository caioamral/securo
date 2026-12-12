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

from datetime import timedelta
from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.payee import Payee
from app.models.recurring_transaction import RecurringTransaction
from app.models.recurring_transaction_category_line import RecurringTransactionCategoryLine
from app.models.transaction import Transaction
from app.services import recurring_detector_service
from app.services.card_recurring_service import brand_key
from app.services.fx_rate_service import convert_or_none
from app.services.recurring_detection_service import pattern_key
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
    # Payments in the history that no one linked to the schedule that stands for
    # them, found by what they are (the same merchant and amount). A schedule
    # that Securo detected starts after the payments it was detected from, so
    # these are its past: left in the average they would count a second time.
    unlinked_ids: set[uuid.UUID] = field(default_factory=set)
    # (account, brand) of every active expense schedule: a card subscription
    # that one of them already stands for is not counted again (ADR 0108).
    brands: set[tuple[uuid.UUID, str]] = field(default_factory=set)


async def budget_recurring(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    month: date,
    currency: str,
    window_start: Optional[date] = None,
    window_end: Optional[date] = None,
) -> BudgetRecurring:
    """The expenses the registered schedules put in ``month``, by category.

    Every occurrence of an active schedule that falls in the month counts, by
    the schedule alone: a transaction already generated for it is not added a
    second time. A schedule that ended, was switched off or has no occurrence
    in the month adds nothing. A schedule on a credit card counts on the card.
    Income schedules, schedules with no category, and amounts with no stored
    rate to the viewer's currency are left out.

    With the history window, the payments in it that look like a schedule that
    adds to the month, and are linked to no schedule, are listed too
    (``unlinked_ids``), so the caller takes them out of the average with the
    linked ones. A payment is listed for one schedule only.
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
    out.brands = {
        (s.account_id, brand_key(s.description or ""))
        for s in schedules
        if s.account_id and brand_key(s.description or "")
    }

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

    added: list[RecurringTransaction] = []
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
        if counted:
            added.append(schedule)

    if window_start is not None and window_end is not None and added:
        await _claim_unlinked(session, workspace_id, added, window_start, window_end, out)
    return out


def _close(a: Decimal, b: Decimal) -> bool:
    larger = max(abs(a), abs(b))
    return abs(abs(a) - abs(b)) <= recurring_detector_service.AUTO_CREATE_AMOUNT_BAND * larger


# Company forms a bank prints after a name or leaves out ("TELEFONICA BRASIL S.A.",
# "TELEFONICA BRASIL"): they do not make another merchant.
_COMPANY_FORMS = ("sa", "ltda", "me", "epp", "eireli")


def _same_merchant(a: str, b: str) -> bool:
    """Two merchant keys name one merchant: equal, or one is the other plus a company form."""
    if a == b:
        return True
    short, long = sorted((a, b), key=len)
    return len(short) >= 6 and long.startswith(short) and long[len(short):] in _COMPANY_FORMS


# A merchant that renames itself ("CLARO S.A." -> "CLARO NXT TELECOMUNICACOES S/A")
# no longer matches by name. A monthly bill's payment still lands in the bill's
# own day, for the bill's amount to the cent, on its account.
SAME_DAY_TOLERANCE_DAYS = 3


def _same_day_and_cent(tx: Transaction, schedule: RecurringTransaction) -> bool:
    if schedule.frequency != "monthly" or not schedule.day_of_month or tx.currency != schedule.currency:
        return False
    if tx.source == "manual":  # a bank renames its payees; a person's own rows say what they mean
        return False
    if abs(Decimal(str(tx.amount))) != abs(Decimal(str(schedule.amount))):
        return False
    return abs(tx.date.day - schedule.day_of_month) <= SAME_DAY_TOLERANCE_DAYS


async def _claim_unlinked(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    added: list[RecurringTransaction],
    window_start: date,
    window_end: date,
    out: BudgetRecurring,
) -> None:
    """List the unlinked payments that stand for the schedules that added to the month.

    The same test the detection uses to tell a schedule from a pattern
    (`matches_record`): the merchant's key, and an amount in the same band
    (any amount when the currencies differ), or, for a monthly bill whose payee the bank renamed,
    the exact amount on the bill's day. The key is read from the bank's
    description and from the payee (as sent, and as filed): a bank prints "Pagamento de conta ROCHA
    IMOVEIS" for a bill whose schedule is named after the payee it pays.
    """
    rows = (
        await session.execute(
            select(Transaction, Payee.name)
            .outerjoin(Payee, Payee.id == Transaction.payee_id)
            .where(
                Transaction.workspace_id == workspace_id,
                Transaction.account_id.in_({s.account_id for s in added if s.account_id}),
                Transaction.recurring_transaction_id.is_(None),
                Transaction.type == "debit",
                Transaction.status == "posted",
                Transaction.date >= window_start - timedelta(days=31),
                Transaction.date < window_end + timedelta(days=31),
            )
        )
    ).all()
    schedule_keys = {}
    for schedule in added:
        names = {pattern_key(schedule.description)}
        if schedule.detected_key:
            names.add(schedule.detected_key)
        schedule_keys[schedule.id] = {n for n in names if n}
    covered: set[tuple[uuid.UUID, int, int]] = set()
    renamed: list[tuple[Transaction, RecurringTransaction]] = []
    for tx, payee_name in rows:
        # The bank's description, the payee text it sent and the payee the person
        # (or the sync) filed it under: a schedule can be named after any of them.
        texts = [t for t in (tx.description, tx.payee, payee_name) if t]
        keys = {k for k in (pattern_key(t) for t in texts) if k}
        for schedule in added:
            if schedule.account_id != tx.account_id:
                continue
            if tx.currency == schedule.currency and not _close(Decimal(str(tx.amount)), Decimal(str(schedule.amount))):
                continue
            if any(_same_merchant(k, n) for k in keys for n in schedule_keys[schedule.id]):
                out.unlinked_ids.add(tx.id)
                covered.add((schedule.id, tx.date.year, tx.date.month))
                break
            if _same_day_and_cent(tx, schedule):
                renamed.append((tx, schedule))
    # A month the bill already paid under its name takes no second look: a bank
    # row on the same day for the same cents is then another charge.
    for tx, schedule in renamed:
        if (schedule.id, tx.date.year, tx.date.month) not in covered:
            out.unlinked_ids.add(tx.id)
            covered.add((schedule.id, tx.date.year, tx.date.month))
