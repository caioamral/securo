"""A provider's reserved funds the person marks as theirs (ADR 0146).

Pluggy reports a bank's cofrinhos and other earmarked funds apart from the
account balance (ADR 0022), and does not say whether the balance already holds
them. The person does know. A reserve they mark counts in net worth, only
there: it stays out of the available balance, the free-to-spend number and the
cash plan, because the money is earmarked.

Only today's amount is stored, so the sum reaches a net worth read for today
or later, never an earlier date.
"""

import uuid
from collections import defaultdict
from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.account_reserved_balance import AccountReservedBalance


async def set_counts_in_net_worth(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    account_id: uuid.UUID,
    reserved_id: uuid.UUID,
    counts: bool,
) -> Optional[AccountReservedBalance]:
    row = (
        await session.execute(
            select(AccountReservedBalance).where(
                AccountReservedBalance.id == reserved_id,
                AccountReservedBalance.account_id == account_id,
                AccountReservedBalance.workspace_id == workspace_id,
            )
        )
    ).scalar_one_or_none()
    if row is None:
        return None
    row.counts_in_net_worth = counts
    await session.commit()
    await session.refresh(row)
    return row


async def counted_rows(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    account_ids: Optional[list[uuid.UUID]] = None,
) -> list[tuple[AccountReservedBalance, Account]]:
    """The reserves the person marked as theirs, with their open account."""
    query = (
        select(AccountReservedBalance, Account)
        .join(Account, Account.id == AccountReservedBalance.account_id)
        .where(
            AccountReservedBalance.workspace_id == workspace_id,
            AccountReservedBalance.counts_in_net_worth.is_(True),
            Account.is_closed.is_(False),
        )
        .order_by(AccountReservedBalance.name, AccountReservedBalance.id)
    )
    if account_ids is not None:
        query = query.where(AccountReservedBalance.account_id.in_(account_ids))
    return [(row, account) for row, account in (await session.execute(query)).all()]


async def counted_by_currency(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    account_ids: Optional[list[uuid.UUID]] = None,
) -> dict[str, float]:
    """What the person marked as theirs, per currency, on the open accounts
    (all of them, or only `account_ids` under a collection)."""
    totals: dict[str, float] = defaultdict(float)
    for row, _account in await counted_rows(session, workspace_id, account_ids):
        totals[row.currency] += float(row.amount or 0)
    return dict(totals)
