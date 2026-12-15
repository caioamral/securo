"""What part of a row is the person's own (ADR 0173).

A row can be partly someone else's money: an expense split with people, a
refund or reimbursement netted against it (ADR 0033), or a credit that is a
person paying back what was advanced (a settlement). The planning screens
(Income × Consumption, budget against actual, the month's closing) read what
the person consumed or earned, so they take the others' part off before they
add a row up. This is the one place that says how much stays.

The fraction is the row owner's: the screens are kept per workspace, so it
cannot depend on who is looking. The reports and the dashboard take the same
parts off as totals (`owner_split_offset_*` in `_query_filters.py`); this
reads them row by row, which is what a planning screen needs.
"""
import uuid
from collections import defaultdict
from decimal import Decimal
from typing import Iterable, Literal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.group_settlement import GroupSettlement
from app.models.transaction import Transaction

Scope = Literal["all", "mine", "others"]
ONE = Decimal("1")
ZERO = Decimal("0")


async def my_share_fractions(
    session: AsyncSession, transactions: Iterable[Transaction]
) -> dict[uuid.UUID, Decimal]:
    """The fraction of each row that is its owner's own, 0 to 1 (a missing id
    is 1: nothing to take off). Splits and reimbursement allocations come
    from `forecast_owner_share_fractions`; a credit settled by people paying
    back stops counting as income for the settled part, and any remainder
    stays."""
    from app.services._query_filters import forecast_owner_share_fractions

    rows = list(transactions)
    if not rows:
        return {}
    by_owner: dict[uuid.UUID, list[Transaction]] = defaultdict(list)
    for tx in rows:
        by_owner[tx.user_id].append(tx)

    fractions: dict[uuid.UUID, Decimal] = {}
    for user_id, owned in by_owner.items():
        fractions.update(await forecast_owner_share_fractions(session, user_id, owned))

    credits = {tx.id: tx for tx in rows if tx.type == "credit"}
    if credits:
        settled = await session.execute(
            select(GroupSettlement.receiver_transaction_id, func.sum(GroupSettlement.amount))
            .where(GroupSettlement.receiver_transaction_id.in_(list(credits)))
            .group_by(GroupSettlement.receiver_transaction_id)
        )
        for tx_id, total in settled.all():
            full = abs(Decimal(str(credits[tx_id].amount)))
            if full and total:
                fractions[tx_id] = fractions.get(tx_id, ONE) - Decimal(str(total)) / full
    return {tx_id: min(max(f, ZERO), ONE) for tx_id, f in fractions.items() if f != ONE}


def scoped(value: Decimal, fraction: Decimal, scope: Scope = "mine") -> Decimal:
    """`value` for a scope: the person's part, the others' part, or all of it."""
    if scope == "all":
        return value
    return value * fraction if scope == "mine" else value * (ONE - fraction)
