import uuid
from dataclasses import dataclass
import logging
from datetime import date
from decimal import Decimal
from typing import Any, Optional

from sqlalchemy import delete, exists, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.category import Category
from app.models.mortgage_payment_allocation import (
    MORTGAGE_PRINCIPAL_SOURCE,
    MortgagePaymentAllocation,
)
from app.models.recurring_transaction import RecurringTransaction
from app.models.transaction import Transaction
from app.models.user import User
from app.services.credit_card_service import apply_effective_date
from app.services.fx_rate_service import _resolve_rate, stamp_primary_amount


logger = logging.getLogger(__name__)

#: How far from an installment's due date a payment may fall and still be it.
MATCH_DAYS = 20
_CENT = Decimal("0.01")


class AllocationError(ValueError):
    """A breakdown the payment or its loans cannot take; the message says why."""


class PaymentNotFound(LookupError):
    """No payment transaction with that id in the workspace."""


@dataclass(frozen=True)
class AllocationPart:
    """One loan's share of a payment: what reduced the debt and what did not."""

    loan_account_id: uuid.UUID
    principal_amount: Decimal
    interest_amount: Decimal


async def opening_balance_date(session: AsyncSession, loan: Account) -> Optional[date]:
    return await session.scalar(
        select(Transaction.date)
        .where(
            Transaction.account_id == loan.id,
            Transaction.workspace_id == loan.workspace_id,
            Transaction.source == "opening_balance",
        )
        .order_by(Transaction.date.desc())
        .limit(1)
    )


def posts_principal(
    loan: Account, principal: object, payment_date: date, opening_date: Optional[date]
) -> bool:
    """Whether a breakdown's principal belongs in the loan's own ledger.

    A bank-connected loan's balance comes from the bank, which also books the
    repayment itself; posting principal here would count it twice. An opening
    balance is a snapshot of the loan at the end of that date, so a payment on
    or before it is already reflected in the balance.
    """
    if not principal or loan.connection_id is not None:
        return False
    return opening_date is None or payment_date > opening_date


def principal_entry(
    loan: Account, user_id: uuid.UUID, payment: Transaction, principal
) -> Transaction:
    entry = Transaction(
        user_id=user_id,
        workspace_id=loan.workspace_id,
        account_id=loan.id,
        description=f"Principal repayment: {payment.description}",
        amount=principal,
        currency=loan.currency,
        date=payment.date,
        type="credit",
        status="posted",
        source=MORTGAGE_PRINCIPAL_SOURCE,
        exclude_from_pnl=True,
    )
    apply_effective_date(entry, loan)
    return entry


async def create_principal_entry(
    session: AsyncSession,
    loan: Account,
    user_id: uuid.UUID,
    payment: Transaction,
    principal,
    *,
    allow_fetch: bool = True,
) -> Transaction:
    entry = principal_entry(loan, user_id, payment, principal)
    await stamp_primary_amount(session, user_id, entry, allow_fetch=allow_fetch)
    session.add(entry)
    await session.flush()
    return entry


async def resync_principal_entries(session: AsyncSession, loan: Account) -> None:
    """Re-apply the posting rule to every breakdown on this loan.

    Called when the loan's opening balance moves: a later snapshot already
    includes repayments made before it, and an earlier one no longer does.
    Does not commit; the caller owns the transaction boundary.
    """
    opening_date = await opening_balance_date(session, loan)
    rows = await session.execute(
        select(MortgagePaymentAllocation, Transaction)
        .join(Transaction, Transaction.id == MortgagePaymentAllocation.payment_transaction_id)
        .where(MortgagePaymentAllocation.loan_account_id == loan.id)
    )
    for allocation, payment in rows.all():
        wanted = posts_principal(loan, allocation.principal_amount, payment.date, opening_date)
        if wanted and allocation.loan_transaction_id is None:
            entry = await create_principal_entry(
                session,
                loan,
                payment.user_id,
                payment,
                allocation.principal_amount,
                allow_fetch=False,
            )
            allocation.loan_transaction_id = entry.id
        elif not wanted and allocation.loan_transaction_id is not None:
            entry_id = allocation.loan_transaction_id
            # Detach first: the principal entry's foreign key cascades to the
            # breakdown row, which has to survive.
            await session.execute(
                update(MortgagePaymentAllocation)
                .where(MortgagePaymentAllocation.id == allocation.id)
                .values(loan_transaction_id=None)
            )
            allocation.loan_transaction_id = None
            entry = await session.get(Transaction, entry_id)
            if entry is not None:
                await session.delete(entry)
    await session.flush()


async def get_payment(
    session: AsyncSession,
    payment_id: uuid.UUID,
    workspace_id: uuid.UUID,
    *,
    lock: bool = False,
) -> Optional[tuple[Transaction, Account]]:
    """The payment transaction and the account it left, or None."""
    query = (
        select(Transaction, Account)
        .join(Account, Transaction.account_id == Account.id)
        .where(Transaction.id == payment_id, Transaction.workspace_id == workspace_id)
    )
    if lock:
        # Replacing a breakdown deletes and re-inserts its rows; two saves of
        # the same payment must take turns, or both insert the same loan part.
        # populate_existing ensures any ORM instance already in the identity map
        # reflects the committed state observed once the lock is acquired.
        query = query.with_for_update(of=Transaction).execution_options(
            populate_existing=True
        )
    result = await session.execute(query)
    row = result.one_or_none()
    return (row[0], row[1]) if row is not None else None


async def validate_allocations(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    payment: Transaction,
    payment_account: Account,
    parts: list[AllocationPart],
) -> dict[uuid.UUID, Account]:
    """The loans of a breakdown the payment can take; AllocationError otherwise."""
    if payment.type != "debit" or payment_account.type == "loan" or payment.amount <= 0:
        raise AllocationError("Mortgage allocations require a debit from a non-loan account")
    if payment.status != "posted":
        raise AllocationError("Mortgage allocations require a posted payment")
    if payment.is_ignored:
        raise AllocationError("An ignored payment cannot have a mortgage breakdown")
    if payment.category_id is not None and await session.scalar(
        select(Category.is_ignored).where(Category.id == payment.category_id)
    ):
        raise AllocationError("A payment in an ignored category cannot have a mortgage breakdown")
    if payment.transfer_pair_id is not None:
        raise AllocationError("A transfer to another account cannot be a mortgage payment")
    if payment.has_category_lines:
        raise AllocationError(
            "Undo the split across categories before adding a mortgage breakdown"
        )
    if not parts:
        raise AllocationError("A breakdown needs at least one loan part")
    ids = [part.loan_account_id for part in parts]
    if len(ids) != len(set(ids)):
        raise AllocationError("Each loan part can only appear once")
    if any(part.principal_amount < 0 or part.interest_amount < 0 for part in parts):
        raise AllocationError("Principal and interest cannot be negative")
    total = sum(
        (part.principal_amount + part.interest_amount for part in parts),
        Decimal("0.00"),
    )
    if total != payment.amount:
        raise AllocationError("Principal and interest must add up to the payment amount")

    result = await session.execute(
        select(Account).where(
            Account.id.in_(ids),
            Account.workspace_id == workspace_id,
            Account.type == "loan",
        )
    )
    loans = {account.id: account for account in result.scalars().all()}
    if len(loans) != len(ids):
        raise AllocationError("Every linked account must be a loan in this workspace")
    if any(account.currency != payment.currency for account in loans.values()):
        raise AllocationError("Payment and loan parts must use the same currency")
    return loans


async def delete_allocations(
    session: AsyncSession, payment_id: uuid.UUID, workspace_id: uuid.UUID
) -> None:
    """Drop a payment's breakdown and the principal entries it posted. Does not commit."""
    existing = await session.execute(
        select(MortgagePaymentAllocation.loan_transaction_id).where(
            MortgagePaymentAllocation.payment_transaction_id == payment_id,
            MortgagePaymentAllocation.workspace_id == workspace_id,
        )
    )
    loan_transaction_ids = [row[0] for row in existing.all() if row[0] is not None]
    await session.execute(
        delete(MortgagePaymentAllocation).where(
            MortgagePaymentAllocation.payment_transaction_id == payment_id,
            MortgagePaymentAllocation.workspace_id == workspace_id,
        )
    )
    if loan_transaction_ids:
        await session.execute(
            delete(Transaction).where(
                Transaction.id.in_(loan_transaction_ids),
                Transaction.source == MORTGAGE_PRINCIPAL_SOURCE,
            )
        )
    await session.flush()


async def replace_allocations(
    session: AsyncSession,
    *,
    workspace_id: uuid.UUID,
    user_id: uuid.UUID,
    primary_currency: str,
    payment_id: uuid.UUID,
    parts: list[AllocationPart],
) -> tuple[Transaction, Account, list[tuple[MortgagePaymentAllocation, Account]]]:
    """Replace a payment's breakdown between loans, and commit.

    Each loan's principal is posted to its own ledger when `posts_principal`
    says so (a manual loan, a payment after its opening balance). Raises
    PaymentNotFound or AllocationError; nothing is written then.
    """
    row = await get_payment(session, payment_id, workspace_id)
    if row is None:
        raise PaymentNotFound(payment_id)
    payment, payment_account = row
    # Reject invalid requests before pre-warming FX rates so malformed ones
    # never initiate an on-demand FX sync.
    await validate_allocations(session, workspace_id, payment, payment_account, parts)
    if payment.currency != primary_currency:
        # Pre-warm FX rates outside the FOR UPDATE transaction because
        # sync_rates commits its session even when zero rates are synced.
        await _resolve_rate(session, payment.currency, primary_currency, payment.date)
    # End any open pre-warm read transaction cleanly before acquiring FOR UPDATE.
    if session.in_transaction():
        await session.rollback()

    row = await get_payment(session, payment_id, workspace_id, lock=True)
    if row is None:
        raise PaymentNotFound(payment_id)
    payment, payment_account = row
    loans = await validate_allocations(session, workspace_id, payment, payment_account, parts)

    await delete_allocations(session, payment_id, workspace_id)

    allocation_rows: list[tuple[MortgagePaymentAllocation, Account]] = []
    for part in parts:
        loan = loans[part.loan_account_id]
        loan_tx_id = None
        opening_date = await opening_balance_date(session, loan)
        if posts_principal(loan, part.principal_amount, payment.date, opening_date):
            loan_tx = await create_principal_entry(
                session,
                loan,
                user_id,
                payment,
                part.principal_amount,
                allow_fetch=False,
            )
            loan_tx_id = loan_tx.id
        allocation = MortgagePaymentAllocation(
            workspace_id=workspace_id,
            payment_transaction_id=payment_id,
            loan_account_id=loan.id,
            principal_amount=part.principal_amount,
            interest_amount=part.interest_amount,
            loan_transaction_id=loan_tx_id,
        )
        session.add(allocation)
        allocation_rows.append((allocation, loan))

    await session.commit()
    return payment, payment_account, allocation_rows


async def clear_allocations(
    session: AsyncSession, workspace_id: uuid.UUID, payment_id: uuid.UUID
) -> None:
    """Remove a payment's breakdown, and commit. Raises PaymentNotFound."""
    if await get_payment(session, payment_id, workspace_id, lock=True) is None:
        raise PaymentNotFound(payment_id)
    await delete_allocations(session, payment_id, workspace_id)
    await session.commit()


def installment_for(rows: list[dict[str, Any]], when: date) -> Optional[dict[str, Any]]:
    """The contract installment due nearest a payment, within MATCH_DAYS, or None.

    `rows` are the `installments` of `account_service.get_loan_schedule`.
    """
    best: Optional[tuple[int, dict[str, Any]]] = None
    for row in rows:
        gap = abs((row["due_date"] - when).days)
        if gap <= MATCH_DAYS and (best is None or gap < best[0]):
            best = (gap, row)
    return best[1] if best else None


def schedule_principal(rows: list[dict[str, Any]], when: date) -> Optional[Decimal]:
    """The principal of the installment a payment on `when` stands for, or None."""
    installment = installment_for(rows, when)
    if installment is None:
        return None
    return Decimal(str(installment["principal"])).quantize(_CENT)


async def split_linked_payments(
    session: AsyncSession,
    *,
    workspace_id: Optional[uuid.UUID] = None,
    recurring_id: Optional[uuid.UUID] = None,
) -> int:
    """Split the payments of bills that pay a loan into principal and interest (ADR 0115).

    A posted debit linked to a recurring transaction with a `loan_account_id`,
    and with no breakdown yet, takes the principal of the contract installment
    due nearest its date; the rest is interest. A payment that already has a
    breakdown, typed or made before, is never touched; one the schedule cannot
    explain (no terms, no installment near, more principal than paid) is left
    as it is. Commits each payment it splits; returns how many.
    """
    from app.services import account_service

    query = (
        select(
            Transaction.id,
            Transaction.workspace_id,
            Transaction.user_id,
            Transaction.date,
            RecurringTransaction.loan_account_id,
        )
        .join(RecurringTransaction, Transaction.recurring_transaction_id == RecurringTransaction.id)
        .where(
            RecurringTransaction.loan_account_id.is_not(None),
            RecurringTransaction.workspace_id == Transaction.workspace_id,
            Transaction.status == "posted",
            Transaction.type == "debit",
            ~exists().where(MortgagePaymentAllocation.payment_transaction_id == Transaction.id),
        )
        .order_by(Transaction.date, Transaction.id)
    )
    if workspace_id is not None:
        query = query.where(Transaction.workspace_id == workspace_id)
    if recurring_id is not None:
        query = query.where(RecurringTransaction.id == recurring_id)
    # Plain values: each split commits, and a rollback expires ORM rows.
    candidates = (await session.execute(query)).all()
    if not candidates:
        return 0

    schedules: dict[tuple[uuid.UUID, uuid.UUID], list[dict[str, Any]]] = {}
    currencies: dict[uuid.UUID, str] = {}
    done = 0
    for payment_id, ws_id, user_id, when, loan_id in candidates:
        key = (loan_id, ws_id)
        if key not in schedules:
            schedule = await account_service.get_loan_schedule(session, loan_id, ws_id) or {}
            schedules[key] = schedule.get("installments") or []
        principal = schedule_principal(schedules[key], when)
        if principal is None:
            continue
        row = await get_payment(session, payment_id, ws_id)
        if row is None:
            continue
        amount = Decimal(str(row[0].amount))
        if principal > amount:
            continue
        if user_id not in currencies:
            user = await session.get(User, user_id)
            currencies[user_id] = (user.primary_currency if user else None) or row[0].currency
        part = AllocationPart(
            loan_account_id=loan_id,
            principal_amount=principal,
            interest_amount=amount - principal,
        )
        try:
            await replace_allocations(
                session,
                workspace_id=ws_id,
                user_id=user_id,
                primary_currency=currencies[user_id],
                payment_id=payment_id,
                parts=[part],
            )
        except (AllocationError, PaymentNotFound) as exc:
            await session.rollback()
            logger.info("Loan payment %s left unsplit: %s", payment_id, exc)
            continue
        done += 1
    return done
