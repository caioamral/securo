"""Accounts a backup restored, taken back by the bank connection that names them (ADR 0096).

A backup leaves bank connections out (they hold provider secrets), so a restore
brings each synced account back without its connection: `connection_id` empty,
`external_id` still the old connection's id. Connecting the same bank again
used to create a second row for every account and import its history once
more beside the restored one.

When a new connection is created, each account it reports takes the restored
account it is, instead of a new row, when exactly one matches: same type and
currency, and the same last four digits (the same name too, when several
accounts share the digits) or, when neither side has digits, the same name. Anything less than one-to-one creates the account as before: a
duplicate is visible and can be deleted, a wrong merge mixes two histories.

The first import of a taken account then reuses the restored rows the provider
sends again under new ids: same date, amount, type, status and provider text,
each restored row taken by one incoming entry at most. The row keeps what the
user gave it (category, notes, splits) and takes the new id, so later syncs
find it.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from collections.abc import Callable, Iterable, Sequence
from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.bank_connection import BankConnection
from app.models.institution import Institution
from app.models.transaction import Transaction
from app.providers.base import AccountData, TransactionData


# Kept in a connection's `settings` from the moment it takes restored accounts
# until its first read of the bank ends: whichever path makes that read (the
# OAuth callback or the sync a retry or the scheduler starts) pairs the rows.
RESTORED_ACCOUNTS_KEY = "restored_account_ids"


def pending_restored_ids(settings: Optional[dict]) -> set[uuid.UUID]:
    """The restored accounts whose first history read is still to come."""
    ids: set[uuid.UUID] = set()
    for value in (settings or {}).get(RESTORED_ACCOUNTS_KEY) or []:
        try:
            ids.add(uuid.UUID(str(value)))
        except ValueError:
            continue
    return ids


def without_restored_ids(settings: Optional[dict]) -> dict:
    return {k: v for k, v in (settings or {}).items() if k != RESTORED_ACCOUNTS_KEY}


def _text(value: Optional[str]) -> str:
    return " ".join((value or "").casefold().split())


def _pair_once(
    incoming: Iterable[AccountData],
    restored: Iterable[Account],
    incoming_key: Callable[[AccountData], Optional[tuple]],
    restored_key: Callable[[Account], Optional[tuple]],
) -> dict[str, Account]:
    """Pair incoming and restored accounts whose key is held by one of each."""
    by_incoming: dict[tuple, list[AccountData]] = defaultdict(list)
    by_restored: dict[tuple, list[Account]] = defaultdict(list)
    for acc_data in incoming:
        key = incoming_key(acc_data)
        if key is not None:
            by_incoming[key].append(acc_data)
    for account in restored:
        key = restored_key(account)
        if key is not None:
            by_restored[key].append(account)
    pairs: dict[str, Account] = {}
    for key, datas in by_incoming.items():
        accounts = by_restored.get(key, [])
        if len(datas) == 1 and len(accounts) == 1:
            pairs[datas[0].external_id] = accounts[0]
    return pairs


async def restored_accounts_for(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    accounts: Sequence[AccountData],
) -> dict[str, Account]:
    """The restored account each incoming account is, by its external id.

    Restored means: in this workspace, open, once synced (an external id) and
    connected to nothing. A manual account has no external id and is never
    taken; neither is one another connection holds.
    """
    if not accounts:
        return {}
    restored = list((await session.execute(
        select(Account).where(
            Account.workspace_id == workspace_id,
            Account.connection_id.is_(None),
            Account.external_id.is_not(None),
            Account.is_closed.is_not(True),
        ).order_by(Account.name, Account.id)
    )).scalars())
    if not restored:
        return {}

    pairs = _pair_once(
        accounts,
        restored,
        lambda a: (a.type, a.currency, a.masked_number) if a.masked_number else None,
        lambda a: (a.type, a.currency, a.masked_number) if a.masked_number else None,
    )
    # Two accounts that share their last digits (a bank's checking and
    # investment accounts often do) tie on the number: the same name breaks it.
    taken = {account.id for account in pairs.values()}
    pairs.update(_pair_once(
        [a for a in accounts if a.external_id not in pairs and a.masked_number],
        [a for a in restored if a.id not in taken and a.masked_number],
        lambda a: (a.type, a.currency, a.masked_number, _text(a.name)) if _text(a.name) else None,
        lambda a: (a.type, a.currency, a.masked_number, _text(a.name)) if _text(a.name) else None,
    ))
    # By name only where neither side has digits: an account whose number is
    # known is matched by it or not at all.
    taken = {account.id for account in pairs.values()}
    pairs.update(_pair_once(
        [a for a in accounts if a.external_id not in pairs and not a.masked_number],
        [a for a in restored if a.id not in taken and not a.masked_number],
        lambda a: (a.type, a.currency, _text(a.name)) if _text(a.name) else None,
        lambda a: (a.type, a.currency, _text(a.name)) if _text(a.name) else None,
    ))
    return pairs


def adopt(
    account: Account,
    connection: BankConnection,
    acc_data: AccountData,
    institution: Optional[Institution],
) -> None:
    """Hand a restored account to the new connection.

    What the user set (names, card days, limits) stays; the provider's identity
    for the account is the new connection's. The balance is the first import's.
    """
    account.connection_id = connection.id
    account.external_id = acc_data.external_id
    account.stable_external_id = acc_data.stable_external_id
    if acc_data.masked_number and not account.masked_number:
        account.masked_number = acc_data.masked_number
    if institution is not None and account.institution_id is None:
        account.institution_id = institution.id
    # The group named the old connection; the new one's is written as a new
    # account's would be.
    account.shared_balance_group = (
        f"{connection.id}:{acc_data.shared_balance_group}"
        if acc_data.shared_balance_group else None
    )
    if account.type == "credit_card":
        if account.credit_limit is None:
            account.credit_limit = acc_data.credit_limit
        if account.statement_close_day is None:
            account.statement_close_day = acc_data.statement_close_day
        if account.payment_due_day is None:
            account.payment_due_day = acc_data.payment_due_day
        if account.card_brand is None:
            account.card_brand = acc_data.card_brand
        if account.card_level is None:
            account.card_level = acc_data.card_level


async def find_restored_twin(
    session: AsyncSession,
    account_id: uuid.UUID,
    txn_data: TransactionData,
    taken: set[uuid.UUID],
) -> Optional[Transaction]:
    """A restored row of a taken account that `txn_data` is, sent under a new id.

    The row that already has this entry's id, when the bank kept its ids;
    otherwise only synced rows, not yet taken by another entry of this import,
    with the same date, amount, type and status, and the same provider text
    (the original description, or the description when none was kept).
    """
    if not txn_data.external_id:
        return None
    # A bank that keeps its transaction ids between connections sends the
    # restored row again under the id it already has: that is the same row,
    # whatever its text says now. (Only the first import and the first sync of
    # a restored account come here, so a normal sync still matches by id.)
    same_id = (await session.execute(
        select(Transaction).where(
            Transaction.account_id == account_id,
            Transaction.source == "sync",
            Transaction.external_id == txn_data.external_id,
        ).order_by(Transaction.created_at, Transaction.id)
    )).scalars().first()
    if same_id is not None and same_id.id not in taken:
        return same_id
    text = _text(txn_data.description)
    if not text:
        return None
    candidates = (await session.execute(
        select(Transaction).where(
            Transaction.account_id == account_id,
            Transaction.source == "sync",
            Transaction.date == txn_data.date,
            Transaction.amount == txn_data.amount,
            Transaction.type == txn_data.type,
            Transaction.status == txn_data.status,
            Transaction.external_id.is_not(None),
            Transaction.external_id != txn_data.external_id,
        ).order_by(Transaction.created_at, Transaction.id)
    )).scalars()
    for candidate in candidates:
        if candidate.id in taken:
            continue
        if _text(candidate.original_description or candidate.description) == text:
            return candidate
    return None
