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
"""

import logging
import uuid
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Optional

from sqlalchemy import delete, event, exists, select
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
from app.models.transaction import Transaction
from app.services.fx_rate_service import convert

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
    its buy/sell ledger; a payment linked to it would be counted twice.
    """
    if asset.valuation_method == "market_price" or asset.ticker is not None:
        raise ContributionError("A market-priced asset records its buys in its own ledger")
    if asset.connection_id is not None or asset.source != "manual":
        raise ContributionError("A synced asset is kept by its connection")
    if await _ledger_backed(session, asset):
        raise ContributionError("This asset records its buys in its own ledger")


async def _check_linkable_transaction(session: AsyncSession, tx: Transaction) -> None:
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
        await _check_linkable_transaction(session, tx)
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
    their totals, in the asset's currency."""
    items = await contributions(session, asset)
    paid_in = sum((c.amount for c in items if c.amount > 0), Decimal("0"))
    paid_back = -sum((c.amount for c in items if c.amount < 0), Decimal("0"))
    opening = Decimal(str(asset.purchase_price)) if asset.purchase_price is not None else None
    return {
        "asset_id": asset.id,
        "currency": asset.currency,
        "opening_amount": float(opening) if opening is not None else None,
        "paid_in": float(paid_in.quantize(_CENT)),
        "paid_back": float(paid_back.quantize(_CENT)),
        "contributed_amount": float((paid_in - paid_back).quantize(_CENT)),
        "total": float(((opening or Decimal("0")) + paid_in - paid_back).quantize(_CENT)),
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


# --- Links a rule made ----------------------------------------------------------
#
# A rule links a row while an import, a sync or a new transaction is still being
# written, before the row is even flushed. The asset is recounted once that
# work commits, by a task (`asset_tasks.refresh_asset_contributions`), as the
# recurring detection is queued after the rows land (ADR 0077).

_PENDING_KEY = "securo_pending_asset_refresh"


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
