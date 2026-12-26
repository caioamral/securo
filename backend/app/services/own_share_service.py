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
from dataclasses import dataclass
from decimal import Decimal
from typing import Iterable, Literal, Optional

from sqlalchemy import func, select, union_all
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.view_cache import shared_result
from app.models.group_settlement import GroupSettlement
from app.models.reimbursement_allocation import ReimbursementAllocation
from app.models.transaction import Transaction
from app.models.transaction_split import TransactionSplit

Scope = Literal["all", "mine", "others"]
ONE = Decimal("1")
ZERO = Decimal("0")
CENT = Decimal("0.01")


async def rows_with_others_share(session: AsyncSession, workspace_id: uuid.UUID) -> frozenset[uuid.UUID]:
    """The workspace's transactions that can have a part that is not the
    person's: split with someone, a credit settled by a payback, or on either
    side of a reimbursement. Few rows among many, kept until the data changes
    (ADR 0169), so reading many rows asks about these only, not about every id."""

    async def read() -> frozenset[uuid.UUID]:
        split = select(TransactionSplit.transaction_id).where(TransactionSplit.workspace_id == workspace_id)
        settled = select(GroupSettlement.receiver_transaction_id).where(
            GroupSettlement.workspace_id == workspace_id,
            GroupSettlement.receiver_transaction_id.is_not(None),
        )
        anchors = select(ReimbursementAllocation.anchor_id).where(ReimbursementAllocation.workspace_id == workspace_id)
        counterparts = select(ReimbursementAllocation.counterpart_id).where(
            ReimbursementAllocation.workspace_id == workspace_id
        )
        # One round trip: the four kinds of row, side by side.
        found = union_all(split, settled, anchors, counterparts).subquery()
        return frozenset((await session.execute(select(found.c[0]).distinct())).scalars().all())

    return await shared_result("rows_with_others_share", workspace_id, {}, read)


async def my_share_fractions(
    session: AsyncSession,
    transactions: Iterable[Transaction],
    workspace_id: uuid.UUID | None = None,
) -> dict[uuid.UUID, Decimal]:
    """The fraction of each row that is its owner's own, 0 to 1 (a missing id
    is 1: nothing to take off). Splits and reimbursement allocations come
    from `forecast_owner_share_fractions`; a credit settled by people paying
    back stops counting as income for the settled part, and any remainder
    stays. With a ``workspace_id`` only the rows that have anything to take
    off are asked about (:func:`rows_with_others_share`)."""
    from app.services._query_filters import forecast_owner_share_fractions

    rows = list(transactions)
    if workspace_id is not None and rows:
        touched = await rows_with_others_share(session, workspace_id)
        rows = [tx for tx in rows if tx.id in touched]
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


async def fractions_for_ids(
    session: AsyncSession, workspace_id: uuid.UUID, ids: Iterable[uuid.UUID]
) -> dict[uuid.UUID, Decimal]:
    """:func:`my_share_fractions` for transactions known by id, loading only
    the ones that have anything to take off (ADR 0169's `rows_with_others_share`),
    so a screen with thousands of rows asks about a handful: a few queries
    whatever the size, none when nothing is split. A missing id is 1."""
    touched = await rows_with_others_share(session, workspace_id)
    wanted = [i for i in set(ids) if i in touched]
    if not wanted:
        return {}
    from app.services._query_filters import without_payload

    rows = (
        await session.execute(
            select(Transaction).options(without_payload()).where(Transaction.id.in_(wanted))
        )
    ).scalars().all()
    return await my_share_fractions(session, rows)


async def others_by_transaction(
    session: AsyncSession, workspace_id: uuid.UUID, ids: Iterable[uuid.UUID]
) -> dict[uuid.UUID, list[str]]:
    """Who else each split transaction is split with (the people on its
    splits other than the owner), by name. Only the rows that are split are
    read (`rows_with_others_share`): one query, none when nothing is split."""
    from app.models.group import GroupMember

    touched = await rows_with_others_share(session, workspace_id)
    wanted = [i for i in set(ids) if i in touched]
    if not wanted:
        return {}
    rows = await session.execute(
        select(TransactionSplit.transaction_id, GroupMember.name)
        .join(GroupMember, GroupMember.id == TransactionSplit.group_member_id)
        .where(TransactionSplit.transaction_id.in_(wanted), GroupMember.is_self.is_(False))
        .order_by(GroupMember.name)
    )
    names: dict[uuid.UUID, list[str]] = defaultdict(list)
    for tx_id, name in rows.all():
        if name not in names[tx_id]:
            names[tx_id].append(name)
    return dict(names)


@dataclass(frozen=True)
class OthersShare:
    """A part of a row that is not its owner's, and whose it is."""

    # Who, the same in every group; None for a reimbursement, which names no one.
    person: Optional[uuid.UUID]
    # Of the part that is not the owner's, 0 to 1: a row's shares add up to 1.
    weight: Decimal
    # Someone paying back, or money given back: not something paid for them.
    settles: bool


async def people(session: AsyncSession, workspace_id: uuid.UUID) -> tuple[dict[uuid.UUID, uuid.UUID], dict[uuid.UUID, str]]:
    """Each group member's person, and each person's name (ADR 0230). A
    member is of one group, so the same name in several groups is one person,
    known by the first of its members."""
    from app.models.group import GroupMember

    person_of: dict[uuid.UUID, uuid.UUID] = {}
    names: dict[uuid.UUID, str] = {}
    first: dict[str, uuid.UUID] = {}
    rows = await session.execute(
        select(GroupMember.id, GroupMember.name)
        .where(GroupMember.workspace_id == workspace_id)
        .order_by(GroupMember.created_at, GroupMember.id)
    )
    for member_id, name in rows.all():
        person = first.setdefault(" ".join(name.split()).casefold(), member_id)
        person_of[member_id] = person
        names.setdefault(person, name)
    return person_of, names


async def others_shares(
    session: AsyncSession, workspace_id: uuid.UUID, ids: Iterable[uuid.UUID]
) -> dict[uuid.UUID, list[OthersShare]]:
    """Whose the part of each row that is not its owner's is (what
    :func:`my_share_fractions` takes off): the people it is split with, the
    ones it settles with, and what a reimbursement gives back. Only the rows
    that have such a part are asked about: a few queries whatever the size."""
    from app.models.group import Group, GroupMember

    touched = await rows_with_others_share(session, workspace_id)
    wanted = [i for i in set(ids) if i in touched]
    if not wanted:
        return {}
    person_of, _ = await people(session, workspace_id)
    parts: dict[uuid.UUID, dict[tuple[Optional[uuid.UUID], bool], Decimal]] = defaultdict(lambda: defaultdict(Decimal))
    split = await session.execute(
        select(
            TransactionSplit.transaction_id, TransactionSplit.group_member_id, TransactionSplit.share_amount,
            GroupMember.linked_user_id, GroupMember.is_self, Group.user_id, Transaction.user_id,
        )
        .join(Transaction, Transaction.id == TransactionSplit.transaction_id)
        .join(GroupMember, GroupMember.id == TransactionSplit.group_member_id)
        .join(Group, Group.id == GroupMember.group_id)
        .where(TransactionSplit.transaction_id.in_(wanted))
    )
    for tx_id, member_id, share, linked_to, is_self, group_owner, owner in split.all():
        # The owner's own members, as `forecast_owner_share_fractions` reads them.
        if linked_to == owner or (is_self and group_owner == owner):
            continue
        parts[tx_id][(person_of.get(member_id, member_id), False)] += Decimal(str(share))
    settled = await session.execute(
        select(GroupSettlement.receiver_transaction_id, GroupSettlement.from_member_id, GroupSettlement.amount)
        .join(Transaction, Transaction.id == GroupSettlement.receiver_transaction_id)
        .where(GroupSettlement.receiver_transaction_id.in_(wanted), Transaction.type == "credit")
    )
    for tx_id, member_id, amount in settled.all():
        parts[tx_id][(person_of.get(member_id, member_id), True)] += Decimal(str(amount))
    # What neither says was netted by a reimbursement.
    mine = await fractions_for_ids(session, workspace_id, wanted)
    amounts = {
        tx_id: abs(Decimal(str(amount)))
        for tx_id, amount in (
            await session.execute(select(Transaction.id, Transaction.amount).where(Transaction.id.in_(wanted)))
        ).all()
    }
    out: dict[uuid.UUID, list[OthersShare]] = {}
    for tx_id in wanted:
        named = {key: value for key, value in parts.get(tx_id, {}).items() if value}
        left = (ONE - mine.get(tx_id, ONE)) * amounts.get(tx_id, ZERO) - sum(named.values(), ZERO)
        if left >= CENT:
            named[(None, True)] = left
        total = sum(named.values(), ZERO)
        if total > 0:
            out[tx_id] = [OthersShare(person, value / total, settles) for (person, settles), value in named.items()]
    return out


def weighted_fraction(
    ids: Iterable[uuid.UUID], fractions: dict[uuid.UUID, Decimal], amounts: Iterable[Decimal] = (),
) -> Decimal:
    """The own fraction of a group of rows read as one (a subscription, a
    habit): by value, so what is someone else's of the group is the sum of
    what is theirs in each row. ``amounts`` come in the order of ``ids``;
    without them the rows count the same."""
    ids = list(ids)
    if not ids or not fractions:
        return ONE
    weights = list(amounts) or [ONE] * len(ids)
    total = sum(weights, ZERO)
    if not total:
        return ONE
    return sum((fractions.get(i, ONE) * w for i, w in zip(ids, weights, strict=True)), ZERO) / total


def scoped(value: Decimal, fraction: Decimal, scope: Scope = "mine") -> Decimal:
    """`value` for a scope: the person's part, the others' part, or all of it."""
    if scope == "all":
        return value
    return value * fraction if scope == "mine" else value * (ONE - fraction)
