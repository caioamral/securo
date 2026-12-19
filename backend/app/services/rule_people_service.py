"""Rule actions that put a row's money with a person (ADR 0174).

Two actions, both naming a person of the people group (the one group that
holds the people you split with):

- `split_with_person` on an expense: the whole row is that person's, a 100%
  split. The row still counts in the accounts, and the planning screens leave
  it out of what the person consumed (ADR 0173). The value may also be
  `{"member_id": "<id>", "percent": 33.33}`: the person's part of the row, the
  rest staying yours (ADR 0182).
- `receive_from_person` on a credit: the whole credit is that person paying
  back, one settlement of the credit's amount, so it stops counting as income.

A row that already carries a split, a payback, a split across categories or a
transfer is left alone: what someone set by hand, or an earlier rule, stays.
The rules engine itself is pure (`rule_engine.apply_rule_actions`); these
actions write rows, so they run here, after it, in the paths that can wait for
the database: a new row, and a rule applied to history.
"""
import uuid
from decimal import Decimal
from typing import Iterable

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.group import Group, GroupMember
from app.models.transaction import Transaction
from app.schemas.transaction import TransactionPaybackInput, TransactionPaybackPayer
from app.schemas.transaction_split import TransactionSplitInput, TransactionSplitsInput
from app.services import own_share_service, settlement_service, split_service

# Marks the one group that holds the people you split with, found by this note
# and not by its name. The same value as `PEOPLE_GROUP_NOTE` in
# `frontend/src/hooks/use-people.ts`.
PEOPLE_GROUP_NOTE = "securo:people"

SPLIT_WITH_PERSON = "split_with_person"
RECEIVE_FROM_PERSON = "receive_from_person"
PERSON_OPS = frozenset({SPLIT_WITH_PERSON, RECEIVE_FROM_PERSON})


def _op(action) -> str | None:
    return action.get("op") if isinstance(action, dict) else getattr(action, "op", None)


def _value(action):
    return action.get("value") if isinstance(action, dict) else getattr(action, "value", None)


def _target(value) -> tuple[uuid.UUID, Decimal | None]:
    """The member and, when the value carries one, the person's percent of the
    row (strictly between 0 and 100; 100 reads as the whole row). Raises
    ValueError on anything else."""
    percent = None
    if isinstance(value, dict):
        raw = value.get("percent")
        value = value.get("member_id")
        if raw is not None:
            try:
                percent = Decimal(str(raw))
            except Exception:
                raise ValueError("Invalid action: percent must be a number")
            if not (Decimal("0") < percent <= Decimal("100")):
                raise ValueError("Invalid action: percent must be above 0 and at most 100")
            if percent == Decimal("100"):
                percent = None
    try:
        return uuid.UUID(str(value)), percent
    except (ValueError, AttributeError):
        raise ValueError("Person not found")


def person_actions(actions: Iterable) -> list[tuple[str, uuid.UUID, Decimal | None]]:
    """The person actions of a rule as (op, member id, percent or None for the
    whole row), in order; an action whose value is not an id is dropped."""
    found: list[tuple[str, uuid.UUID, Decimal | None]] = []
    for action in actions or []:
        op = _op(action)
        if op not in PERSON_OPS:
            continue
        try:
            member_id, percent = _target(_value(action))
        except ValueError:
            continue
        found.append((op, member_id, percent if op == SPLIT_WITH_PERSON else None))
    return found


async def people_group(session: AsyncSession, workspace_id: uuid.UUID) -> Group | None:
    return (
        await session.execute(
            select(Group)
            .where(
                Group.workspace_id == workspace_id,
                Group.notes == PEOPLE_GROUP_NOTE,
                Group.is_archived == False,  # noqa: E712
            )
            .order_by(Group.created_at)
            .limit(1)
        )
    ).scalar_one_or_none()


async def _members(session: AsyncSession, group_id: uuid.UUID) -> list[GroupMember]:
    return list(
        (await session.execute(select(GroupMember).where(GroupMember.group_id == group_id)))
        .scalars()
        .all()
    )


async def check_member(
    session: AsyncSession, workspace_id: uuid.UUID, value, op: str = SPLIT_WITH_PERSON
) -> None:
    """A rule's person must be someone of the people group, not the person
    themselves. Raises the message the rule form shows."""
    member_id, percent = _target(value)
    if percent is not None and op != SPLIT_WITH_PERSON:
        raise ValueError("Invalid action: only split_with_person takes a percent")
    group = await people_group(session, workspace_id)
    if group is None:
        raise ValueError("Person not found")
    member = next((m for m in await _members(session, group.id) if m.id == member_id), None)
    if member is None or member.is_self:
        raise ValueError("Person not found")


def eligible(tx: Transaction, op: str) -> bool:
    """Whether the action can write on this row at all, before asking whether
    it already has something."""
    if tx.transfer_pair_id is not None or tx.has_category_lines or tx.source == "settlement":
        return False
    return tx.type == ("debit" if op == SPLIT_WITH_PERSON else "credit")


async def apply(
    session: AsyncSession,
    tx: Transaction,
    actions: Iterable,
    *,
    taken: frozenset[uuid.UUID] | None = None,
) -> bool:
    """Write a rule's person actions on one row; True when something was written.

    `taken` is the workspace's rows that already carry a split, a payback or a
    reimbursement (`own_share_service.rows_with_others_share`); a caller going
    over many rows reads it once. A caller with one new row leaves it out and
    the row is read for itself. Commits nothing.
    """
    wanted = [(op, member, pct) for op, member, pct in person_actions(actions) if eligible(tx, op)]
    if not wanted:
        return False
    if taken is None:
        taken = await own_share_service.rows_with_others_share(session, tx.workspace_id)
    if tx.id in taken:
        return False
    group = await people_group(session, tx.workspace_id)
    if group is None:
        return False
    members = {m.id: m for m in await _members(session, group.id)}
    self_member = next((m for m in members.values() if m.is_self), None)

    for op, member_id, percent in wanted:
        member = members.get(member_id)
        if member is None or member.is_self:
            continue
        if op == SPLIT_WITH_PERSON:
            if percent is None:
                parts = [TransactionSplitInput(group_member_id=member.id, share_pct=Decimal("100"))]
            elif self_member is None:
                continue
            else:
                parts = [
                    TransactionSplitInput(group_member_id=self_member.id, share_pct=Decimal("100") - percent),
                    TransactionSplitInput(group_member_id=member.id, share_pct=percent),
                ]
            await split_service.replace_splits(
                session, tx, TransactionSplitsInput(share_type="percent", splits=parts), tx.user_id
            )
            return True
        if self_member is None:
            continue
        await settlement_service.replace_receiver_settlements(
            session,
            tx,
            TransactionPaybackInput(
                group_id=group.id,
                to_member_id=self_member.id,
                payers=[TransactionPaybackPayer(member_id=member.id, amount=tx.amount)],
            ),
            tx.workspace_id,
            tx.user_id,
        )
        return True
    return False
