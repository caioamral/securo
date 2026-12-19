"""Transactions linked to the asset they pay into (ADR 0090).

A consortium's installments, the payments to a builder for a property under
construction and a fund's capital calls are paid from an account, as ordinary
transactions. Linking one to its asset says the money moved into the asset:
the row stays in the account's balance, leaves income and expense as a
transfer does (`_query_filters.is_transfer`), and counts as paid into the
asset. A credit linked the same way is money back from it (a distribution, a
refund), and counts against what was paid in.

`refresh` keeps two things from the links: `Asset.contributed_amount`, what
was paid in less what came back, in the asset's currency; and, for an asset
valued by what was paid in (`valuation_method="contributions"`), its value
history, one row per day the links moved it.

A recurring transaction can be linked to the asset too (ADR 0091): every
transaction linked to that bill, generated, synced, imported or matched by
hand, is linked to the asset as it is written (`_inherit_from_recurring`), and
the bill's occurrences still to come are what is left to pay (`schedule`).
"""

import logging
import uuid
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import Optional

from sqlalchemy import delete, event, exists, inspect, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from app.core.app_clock import app_today
from app.models.account import Account
from app.models.asset import Asset
from app.models.asset_transaction import AssetTransaction
from app.models.asset_value import AssetValue
from app.models.mortgage_payment_allocation import (
    MORTGAGE_PRINCIPAL_SOURCE,
    MortgagePaymentAllocation,
)
from app.models.recurring_transaction import RecurringTransaction
from app.models.transaction import Transaction
from app.services.fx_rate_service import convert
from app.services.reserve_contribution_service import is_reserve

logger = logging.getLogger(__name__)

#: AssetValue.source of the rows `refresh` writes for an asset valued by what
#: was paid in. Only these are rewritten; a value typed by hand stays.
CONTRIBUTION_VALUE_SOURCE = "contribution"

_CENT = Decimal("0.01")
# Rows a link never takes: the opening balance is not a payment, and a loan's
# principal entry belongs to its payment's breakdown.
_UNLINKABLE_SOURCES = frozenset({"opening_balance", MORTGAGE_PRINCIPAL_SOURCE})


class ContributionError(ValueError):
    """A link the rules refuse; the message is shown as is."""


@dataclass(frozen=True)
class Contribution:
    transaction: Transaction
    #: Signed, in the asset's currency: positive paid in, negative paid back.
    amount: Decimal


async def _ledger_backed(session: AsyncSession, asset: Asset) -> bool:
    if asset.average_price is not None:
        return True
    return bool(
        await session.scalar(
            select(exists().where(AssetTransaction.asset_id == asset.id))
        )
    )


async def check_linkable_asset(session: AsyncSession, asset: Asset) -> None:
    """Refuse an asset whose value comes from somewhere else than the person.

    A market-priced or synced holding is kept by its quote, its provider or
    its buy/sell ledger; a payment linked to it would be counted twice. A
    bank reserve is the exception: the bank reports its value, not what went
    in, so its moves are linked to it (ADR 0202).
    """
    if asset.valuation_method == "market_price" or asset.ticker is not None:
        raise ContributionError("A market-priced asset records its buys in its own ledger")
    if (asset.connection_id is not None or asset.source != "manual") and not is_reserve(asset):
        raise ContributionError("A synced asset is kept by its connection")
    if await _ledger_backed(session, asset):
        raise ContributionError("This asset records its buys in its own ledger")


async def check_linkable_transaction(session: AsyncSession, tx: Transaction) -> None:
    if tx.transfer_pair_id is not None:
        raise ContributionError("A transfer between accounts cannot be linked to an asset")
    if tx.source in _UNLINKABLE_SOURCES:
        raise ContributionError("This transaction cannot be linked to an asset")
    has_breakdown = await session.scalar(
        select(
            exists().where(MortgagePaymentAllocation.payment_transaction_id == tx.id)
        )
    )
    if has_breakdown:
        raise ContributionError("A loan payment is linked to its loan, not to an asset")


async def get_asset(
    session: AsyncSession, workspace_id: uuid.UUID, asset_id: uuid.UUID
) -> Optional[Asset]:
    return await session.scalar(
        select(Asset).where(Asset.id == asset_id, Asset.workspace_id == workspace_id)
    )


async def link(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    asset: Asset,
    transaction_ids: list[uuid.UUID],
) -> list[Transaction]:
    """Link the transactions to `asset`; one linked elsewhere moves here.

    Every row is checked before any is written, so a refused one leaves the
    others as they were.
    """
    await check_linkable_asset(session, asset)
    rows = list(
        (
            await session.execute(
                select(Transaction).where(
                    Transaction.id.in_(set(transaction_ids)),
                    Transaction.workspace_id == workspace_id,
                )
            )
        ).scalars()
    )
    if len(rows) != len(set(transaction_ids)):
        raise LookupError("Transaction not found")
    for tx in rows:
        await check_linkable_transaction(session, tx)
    previous = {tx.asset_id for tx in rows if tx.asset_id and tx.asset_id != asset.id}
    for tx in rows:
        tx.asset_id = asset.id
    await session.flush()
    await refresh(session, asset)
    for other_id in previous:
        other = await get_asset(session, workspace_id, other_id)
        if other is not None:
            await refresh(session, other)
    return rows


async def unlink(
    session: AsyncSession, workspace_id: uuid.UUID, asset: Asset, transaction_id: uuid.UUID
) -> None:
    tx = await session.scalar(
        select(Transaction).where(
            Transaction.id == transaction_id,
            Transaction.workspace_id == workspace_id,
            Transaction.asset_id == asset.id,
        )
    )
    if tx is None:
        raise LookupError("Transaction not found")
    tx.asset_id = None
    await session.flush()
    await refresh(session, asset)


# --- Recurring transactions that pay into an asset (ADR 0091) -------------------


def _inheritable(tx: Transaction) -> bool:
    return tx.transfer_pair_id is None and tx.source not in _UNLINKABLE_SOURCES


async def _recurring_in_workspace(
    session: AsyncSession, workspace_id: uuid.UUID, recurring_ids: list[uuid.UUID]
) -> list[RecurringTransaction]:
    rows = list(
        (
            await session.execute(
                select(RecurringTransaction).where(
                    RecurringTransaction.id.in_(set(recurring_ids)),
                    RecurringTransaction.workspace_id == workspace_id,
                )
            )
        ).scalars()
    )
    if len(rows) != len(set(recurring_ids)):
        raise LookupError("Recurring transaction not found")
    return rows


async def bill_payments(
    session: AsyncSession, workspace_id: uuid.UUID, recurring_id: uuid.UUID
) -> list[Transaction]:
    rows = (
        await session.execute(
            select(Transaction).where(
                Transaction.workspace_id == workspace_id,
                Transaction.recurring_transaction_id == recurring_id,
            )
        )
    ).scalars()
    result = []
    for tx in rows:
        if not _inheritable(tx):
            continue
        has_breakdown = await session.scalar(
            select(exists().where(MortgagePaymentAllocation.payment_transaction_id == tx.id))
        )
        if not has_breakdown:
            result.append(tx)
    return result


async def link_recurring(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    asset: Asset,
    recurring_ids: list[uuid.UUID],
) -> None:
    """Link the recurring transactions to `asset`, with what they already paid.

    A bill linked to another asset moves here with its payments. A payment
    of the bill that is linked to an asset the bill was not, by hand or by a
    rule, keeps that link.
    """
    await check_linkable_asset(session, asset)
    bills = await _recurring_in_workspace(session, workspace_id, recurring_ids)
    touched: set[uuid.UUID] = set()
    for bill in bills:
        previous = bill.asset_id
        if previous is not None and previous != asset.id:
            touched.add(previous)
        bill.asset_id = asset.id
        for tx in await bill_payments(session, workspace_id, bill.id):
            if tx.asset_id is None or tx.asset_id == previous:
                if tx.asset_id is not None:
                    touched.add(tx.asset_id)
                tx.asset_id = asset.id
    await session.flush()
    await refresh(session, asset)
    for other_id in touched - {asset.id}:
        other = await get_asset(session, workspace_id, other_id)
        if other is not None:
            await refresh(session, other)


async def unlink_recurring(
    session: AsyncSession, workspace_id: uuid.UUID, asset: Asset, recurring_id: uuid.UUID
) -> None:
    """Unlink the bill and the payments it brought to `asset`."""
    bill = await session.scalar(
        select(RecurringTransaction).where(
            RecurringTransaction.id == recurring_id,
            RecurringTransaction.workspace_id == workspace_id,
            RecurringTransaction.asset_id == asset.id,
        )
    )
    if bill is None:
        raise LookupError("Recurring transaction not found")
    bill.asset_id = None
    for tx in (
        await session.execute(
            select(Transaction).where(
                Transaction.workspace_id == workspace_id,
                Transaction.recurring_transaction_id == bill.id,
                Transaction.asset_id == asset.id,
            )
        )
    ).scalars():
        tx.asset_id = None
    await session.flush()
    await refresh(session, asset)


@event.listens_for(Session, "before_flush")
def _inherit_from_recurring(session: Session, flush_context, instances) -> None:
    """A payment of a bill linked to an asset is linked to it as it is written.

    Generation, a sync's match, an import, a reconciliation or a person can
    each tie a transaction to its bill; this is the one place that follows
    the bill to its asset, so none of them has to. A row already linked to
    an asset keeps it, and the asset is recounted once the work commits.
    """
    for tx in list(session.new) + list(session.dirty):
        if not isinstance(tx, Transaction):
            continue
        if tx.asset_id is not None or tx.recurring_transaction_id is None:
            continue
        if tx not in session.new and not inspect(tx).attrs.recurring_transaction_id.history.has_changes():
            continue
        if not _inheritable(tx):
            continue
        bill = session.get(RecurringTransaction, tx.recurring_transaction_id)
        if bill is None or bill.asset_id is None or bill.workspace_id != tx.workspace_id:
            continue
        tx.asset_id = bill.asset_id
        mark_for_refresh(session, tx.workspace_id, bill.asset_id)


async def _bill_amount(session: AsyncSession, bill: RecurringTransaction, currency: str) -> Decimal:
    amount = abs(Decimal(str(bill.amount)))
    if (bill.currency or "").upper() != currency.upper():
        amount, _rate = await convert(
            session, amount, bill.currency, currency, app_today(), allow_fetch=False
        )
        amount = abs(amount)
    return amount if bill.type == "debit" else -amount


def bill_ended(bill: RecurringTransaction) -> bool:
    """A bill that pays nothing more: switched off, or past its end date."""
    return not bill.is_active or (
        bill.end_date is not None and bill.next_occurrence > bill.end_date
    )


def bill_dates(bill: RecurringTransaction, until: Optional[date] = None) -> list[date]:
    """The dates a bill still pays on, from its next occurrence.

    Up to its end date, or, with ``until``, up to the earlier of the two; a
    bill with no end date and no ``until`` gives its next occurrence only.
    The same dates generation and the cash plan use.
    """
    from app.services.recurring_transaction_service import (
        adjust_weekend_date,
        get_occurrences_in_range,
    )

    last = bill.end_date or bill.next_occurrence
    if until is not None:
        last = min(bill.end_date, until) if bill.end_date is not None else until
    first = adjust_weekend_date(bill.next_occurrence, bill.weekend_adjustment)
    # The scan reads effective dates; a nominal date the weekend rule
    # moved back can sit a few days before the pointer.
    range_start = min(first, bill.next_occurrence)
    range_end = last + timedelta(days=4)
    return [
        day for day in get_occurrences_in_range(
            start=bill.start_date,
            frequency=bill.frequency,
            end_date=last,
            range_start=range_start,
            range_end=range_end,
            intended_day=bill.day_of_month or bill.start_date.day,
            weekend_adjustment=bill.weekend_adjustment,
        )
        if day >= first
    ]


async def schedule(session: AsyncSession, asset: Asset) -> dict:
    """What the bills linked to `asset` still have to pay, in its currency.

    Each active bill's occurrences from its next one up to its end date: the
    same dates generation and the cash plan use. A bill with no end date has
    no last occurrence, so what is left is not known and is reported apart.
    """
    bills = list(
        (
            await session.execute(
                select(RecurringTransaction)
                .where(
                    RecurringTransaction.asset_id == asset.id,
                    RecurringTransaction.workspace_id == asset.workspace_id,
                )
                .order_by(RecurringTransaction.next_occurrence, RecurringTransaction.description)
            )
        ).scalars()
    )
    remaining = Decimal("0")
    open_ended = False
    upcoming: list[tuple[date, Decimal]] = []
    last_date: Optional[date] = None
    items = []
    for bill in bills:
        amount = await _bill_amount(session, bill, asset.currency)
        ended = bill_ended(bill)
        dates = [] if ended else bill_dates(bill)
        if bill.end_date is None and not ended:
            open_ended = True
            left = None
        else:
            left = amount * len(dates)
            remaining += left
            if dates and (last_date is None or dates[-1] > last_date):
                last_date = dates[-1]
        if dates:
            upcoming.append((dates[0], amount))
        items.append(
            {
                "recurring_id": bill.id,
                "description": bill.description,
                "amount": float(bill.amount),
                "currency": bill.currency,
                "type": bill.type,
                "frequency": bill.frequency,
                "next_date": dates[0] if dates else None,
                "end_date": bill.end_date,
                "last_date": dates[-1] if dates and bill.end_date is not None else None,
                "remaining_count": len(dates) if bill.end_date is not None else None,
                "remaining": float(left.quantize(_CENT)) if left is not None else None,
                "is_active": not ended,
            }
        )
    next_date = min((day for day, _ in upcoming), default=None)
    next_amount = sum((amount for day, amount in upcoming if day == next_date), Decimal("0"))
    return {
        "recurring": items,
        "remaining": float(remaining.quantize(_CENT)) if bills else None,
        "open_ended": open_ended,
        "next_date": next_date,
        "next_amount": float(next_amount.quantize(_CENT)) if next_date else None,
        "last_date": None if open_ended else last_date,
    }


async def contributions(session: AsyncSession, asset: Asset) -> list[Contribution]:
    """The rows linked to `asset`, oldest first, each in the asset's currency."""
    rows = (
        await session.execute(
            select(Transaction)
            .where(
                Transaction.asset_id == asset.id,
                Transaction.workspace_id == asset.workspace_id,
            )
            .order_by(Transaction.date, Transaction.created_at)
        )
    ).scalars()
    result = []
    for tx in rows:
        amount = await _in_asset_currency(session, tx, asset.currency)
        signed = amount if tx.type == "debit" else -amount
        result.append(Contribution(transaction=tx, amount=signed))
    return result


async def _in_asset_currency(session: AsyncSession, tx: Transaction, currency: str) -> Decimal:
    amount = abs(Decimal(str(tx.amount)))
    if (tx.currency or "").upper() == currency.upper():
        return amount
    if tx.amount_account is not None and tx.account_id is not None:
        account_currency = await session.scalar(
            select(Account.currency).where(Account.id == tx.account_id)
        )
        if account_currency and account_currency.upper() == currency.upper():
            return abs(Decimal(str(tx.amount_account)))
    converted, _rate = await convert(
        session, amount, tx.currency, currency, tx.date, allow_fetch=False
    )
    return abs(converted)


async def refresh(session: AsyncSession, asset: Asset) -> None:
    """Recompute what `asset` keeps from its links: see the module docstring."""
    items = await contributions(session, asset)
    asset.contributed_amount = (
        sum((c.amount for c in items), Decimal("0")).quantize(_CENT) if items else None
    )
    if asset.valuation_method == "contributions":
        await _rewrite_values(session, asset, items)
    await session.flush()


async def refresh_assets(
    session: AsyncSession, workspace_id: uuid.UUID, asset_ids: set[uuid.UUID]
) -> None:
    """`refresh` each asset, for callers that changed or deleted linked rows."""
    for asset_id in asset_ids:
        asset = await get_asset(session, workspace_id, asset_id)
        if asset is not None:
            await refresh(session, asset)


async def linked_asset_ids(
    session: AsyncSession, transaction_ids: list[uuid.UUID]
) -> set[uuid.UUID]:
    if not transaction_ids:
        return set()
    return {
        asset_id
        for asset_id in (
            await session.execute(
                select(Transaction.asset_id).where(
                    Transaction.id.in_(transaction_ids), Transaction.asset_id.is_not(None)
                )
            )
        ).scalars()
        if asset_id is not None
    }


async def _rewrite_values(
    session: AsyncSession, asset: Asset, items: list[Contribution]
) -> None:
    """The value history of an asset worth what was paid into it.

    It starts at `purchase_price` (what was paid before the first linked row,
    on `purchase_date`) and moves by each day's links. A value typed by hand
    on a day replaces the running total from that day on, so a revaluation
    holds and later payments add to it.
    """
    await session.execute(
        delete(AssetValue).where(
            AssetValue.asset_id == asset.id,
            AssetValue.source == CONTRIBUTION_VALUE_SOURCE,
        )
    )
    manual = {
        value.date: Decimal(str(value.amount))
        for value in (
            await session.execute(
                select(AssetValue)
                .where(AssetValue.asset_id == asset.id)
                .order_by(AssetValue.date, AssetValue.id)
            )
        ).scalars()
    }
    by_day: dict[date, Decimal] = defaultdict(Decimal)
    for item in items:
        by_day[item.transaction.date] += item.amount

    start = asset.purchase_date or (min(by_day) if by_day else app_today())
    opening = Decimal(str(asset.purchase_price)) if asset.purchase_price is not None else None
    days = sorted(set(by_day) | set(manual) | ({start} if opening is not None else set()))
    running = Decimal("0")
    for day in days:
        if opening is not None and day == start:
            running += opening
        running += by_day.get(day, Decimal("0"))
        if day in manual:
            running = manual[day]
            continue
        if opening is None and day not in by_day:
            continue
        session.add(
            AssetValue(
                asset_id=asset.id,
                workspace_id=asset.workspace_id,
                amount=running,
                date=day,
                source=CONTRIBUTION_VALUE_SOURCE,
            )
        )


async def summary(session: AsyncSession, asset: Asset) -> dict:
    """What `GET /api/assets/{id}/contributions` answers: the linked rows and
    their totals, in the asset's currency, and what its contract still owes
    (`contract_owed`, ADR 0149)."""
    plan = await plain_summary(session, asset)
    balance = await contract_balance(session, asset, app_today())
    plan["contract_owed"] = (
        float(balance.owed.quantize(_CENT)) if balance is not None and not balance.balance_unknown else None
    )
    plan["valued_by_payments"] = valued_by_payments(asset)
    return plan


async def plain_summary(session: AsyncSession, asset: Asset) -> dict:
    """`summary` without the contract balance, which is built on it."""
    items = await contributions(session, asset)
    paid_in = sum((c.amount for c in items if c.amount > 0), Decimal("0"))
    paid_back = -sum((c.amount for c in items if c.amount < 0), Decimal("0"))
    opening = Decimal(str(asset.purchase_price)) if asset.purchase_price is not None else None
    total = (opening or Decimal("0")) + paid_in - paid_back
    committed = (
        Decimal(str(asset.committed_amount)) if asset.committed_amount is not None else None
    )
    plan = await schedule(session, asset)
    return {
        "asset_id": asset.id,
        "currency": asset.currency,
        "opening_amount": float(opening) if opening is not None else None,
        "paid_in": float(paid_in.quantize(_CENT)),
        "paid_back": float(paid_back.quantize(_CENT)),
        "contributed_amount": float((paid_in - paid_back).quantize(_CENT)),
        "total": float(total.quantize(_CENT)),
        "committed_amount": float(committed) if committed is not None else None,
        "uncovered": (
            float((committed - total - Decimal(str(plan["remaining"] or 0))).quantize(_CENT))
            if committed is not None and not plan["open_ended"]
            else None
        ),
        **plan,
        "items": [
            {
                "transaction_id": c.transaction.id,
                "date": c.transaction.date,
                "description": c.transaction.description,
                "account_id": c.transaction.account_id,
                "type": c.transaction.type,
                "amount": float(c.transaction.amount),
                "currency": c.transaction.currency,
                "asset_amount": float(c.amount.quantize(_CENT)),
            }
            for c in reversed(items)
        ],
    }


IN_PAYMENT_CLASS = "in_payment"


@dataclass
class ContractBalance:
    """What an asset still owes under its contract (ADR 0140), in its currency."""

    paid: Decimal
    owed: Decimal
    #: The part of the contract no bill schedules yet (never below zero: bills
    #: that pay more than the contract, as an index correction makes them, leave none).
    unscheduled: Decimal
    committed: Optional[Decimal]
    open_ended: bool
    #: A bill with no end and no contract total: something is owed, how much is not known.
    balance_unknown: bool
    #: Share already paid, 0 to 1: what was paid over what was paid plus what is
    #: left, or over the contract total when that is larger.
    progress: Optional[Decimal]
    plan: dict


async def contract_balance(session: AsyncSession, asset: Asset, today: date) -> Optional[ContractBalance]:
    """The balance of an asset being paid off under a contract: a property off-plan,
    a consortium quota, a fund's committed capital (ADR 0140). None for an asset
    with no contract, or one already paid off. Debts lists it; the exposure view
    of the allocation adds it to what was paid."""
    from app.services import asset_classification

    if asset.committed_amount is None and asset_classification.classify(asset, today).asset_class != IN_PAYMENT_CLASS:
        return None
    plan = await plain_summary(session, asset)
    zero = Decimal("0")
    committed = Decimal(str(plan["committed_amount"])) if plan["committed_amount"] is not None else None
    paid = Decimal(str(plan["total"]))
    open_ended = bool(plan["open_ended"])
    has_bill = plan["remaining"] is not None
    unscheduled = max(zero, Decimal(str(plan["uncovered"]))) if plan["uncovered"] is not None else zero
    balance_unknown = False
    if has_bill and not open_ended:
        owed = Decimal(str(plan["remaining"])) + unscheduled
    elif committed is not None:
        # A bill with no end, or none at all: the contract says what is left.
        owed = max(zero, committed - paid)
        unscheduled = owed if not has_bill else zero
    elif open_ended:
        owed, balance_unknown = zero, True
    else:
        return None
    if owed <= 0 and not balance_unknown:
        return None
    if balance_unknown:
        whole = committed
    else:
        whole = max(committed or zero, paid + owed)
    progress = (
        min(Decimal("1"), max(zero, paid / whole)).quantize(Decimal("0.0001")) if whole and whole > 0 else None
    )
    return ContractBalance(
        paid=paid,
        owed=owed,
        unscheduled=unscheduled,
        committed=committed,
        open_ended=open_ended,
        balance_unknown=balance_unknown,
        progress=progress,
        plan=plan,
    )


# --- Links a rule made ----------------------------------------------------------
#
# A rule links a row while an import, a sync or a new transaction is still being
# written, before the row is even flushed. The asset is recounted once that
# work commits, by a task (`asset_tasks.refresh_asset_contributions`), as the
# recurring detection is queued after the rows land (ADR 0077).

_PENDING_KEY = "securo_pending_asset_refresh"


def valued_by_payments(asset: Asset) -> bool:
    """The asset is worth what was paid into it (ADR 0090), so what its
    contract still owes is not in its value."""
    return asset.valuation_method == "contributions"


async def contracts_owed_primary(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    primary_currency: str,
    today: date,
    *,
    group_ids: Optional[list[uuid.UUID]] = None,
) -> Decimal:
    """What the contracts being paid off still owe, in the primary currency, for
    the assets worth what was paid into them: the balance the Debts page lists
    (ADR 0140) that their value leaves out, so the dashboard can show the assets
    in full next to it (ADR 0149). An asset with a value typed by hand is left
    out: that value may already be the full price, and net worth cannot tell.
    Display only: net worth does not take it off. `group_ids` limits it to a
    collection's wallets."""
    from app.services.fx_rate_service import convert_or_none

    if group_ids is not None and not group_ids:
        return Decimal("0")
    stmt = select(Asset).where(
        Asset.workspace_id == workspace_id,
        Asset.is_archived.is_(False),
        (Asset.sell_date.is_(None)) | (Asset.sell_date > today),
    )
    if group_ids:
        stmt = stmt.where(Asset.group_id.in_(group_ids))
    total = Decimal("0")
    for asset in (await session.execute(stmt)).scalars():
        if not valued_by_payments(asset):
            continue
        balance = await contract_balance(session, asset, today)
        if balance is None or balance.balance_unknown or balance.owed <= 0:
            continue
        owed = balance.owed
        if asset.currency.upper() != primary_currency.upper():
            owed, _ = await convert_or_none(session, owed, asset.currency, primary_currency, today, allow_fetch=False)
            if owed is None:
                continue
        total += owed
    return total



def mark_for_refresh(session: object, workspace_id: uuid.UUID, asset_id: uuid.UUID) -> None:
    """Note that `asset_id` must be recounted after `session` commits."""
    sync_session = getattr(session, "sync_session", session)
    info = getattr(sync_session, "info", None)
    if info is None:
        return
    info.setdefault(_PENDING_KEY, {}).setdefault(workspace_id, set()).add(asset_id)


def queue_refresh(workspace_id: uuid.UUID, asset_ids: set[uuid.UUID]) -> bool:
    """Queue the recount. Never raises: the caller's work is committed."""
    try:
        from app.tasks.asset_tasks import refresh_asset_contributions

        refresh_asset_contributions.delay(
            str(workspace_id), sorted(str(asset_id) for asset_id in asset_ids)
        )
        return True
    except Exception:
        logger.exception("Could not queue the asset recount for workspace %s", workspace_id)
        return False


@event.listens_for(Session, "after_commit")
def _queue_pending_refresh(session: Session) -> None:
    pending = session.info.pop(_PENDING_KEY, None)
    for workspace_id, asset_ids in (pending or {}).items():
        queue_refresh(workspace_id, asset_ids)


@event.listens_for(Session, "after_soft_rollback")
def _drop_pending_refresh(session: Session, previous_transaction) -> None:
    if not session.in_transaction():
        session.info.pop(_PENDING_KEY, None)
