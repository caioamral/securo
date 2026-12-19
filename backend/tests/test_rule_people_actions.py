"""Rule actions that put a row's money with a person (ADR 0174)."""
import re
import uuid
from datetime import date, datetime, timezone
from decimal import Decimal

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

import mcp_server.tools  # noqa: F401
from app.models.account import Account
from app.models.group import Group, GroupMember
from app.models.group_settlement import GroupSettlement
from app.models.rule import Rule
from app.models.transaction import Transaction
from app.models.transaction_split import TransactionSplit
from app.services.own_share_service import my_share_fractions
from app.services.rule_engine import apply_rule_actions
from app.services.rule_people_service import PEOPLE_GROUP_NOTE
from app.services.rule_service import (
    apply_rules_to_transaction,
    apply_single_rule,
    preview_rule,
    validate_rule_definition,
)
from mcp_server.auth import CallContext
from mcp_server.registry import REGISTRY

CONDITION = [{"field": "description", "op": "contains", "value": "ALEXANDRINA"}]


async def _world(session: AsyncSession, test_user, test_workspace):
    account = Account(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, name="Conta",
        type="checking", balance=Decimal("0"), currency="BRL",
    )
    group = Group(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, name="Pessoas",
        notes=PEOPLE_GROUP_NOTE, default_currency="BRL",
    )
    session.add_all([account, group])
    await session.flush()
    me = GroupMember(id=uuid.uuid4(), group_id=group.id, workspace_id=test_workspace.id, name="Eu", is_self=True)
    shay = GroupMember(id=uuid.uuid4(), group_id=group.id, workspace_id=test_workspace.id, name="Shay")
    session.add_all([me, shay])
    await session.flush()
    return account, group, me, shay


def _tx(test_user, test_workspace, account, description, kind="debit", amount="200.00", day=10):
    return Transaction(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, account_id=account.id,
        description=description, amount=Decimal(amount), currency="BRL", date=date(2026, 11, day),
        type=kind, source="manual", status="posted", created_at=datetime.now(timezone.utc),
    )


def _rule(test_user, test_workspace, op, member, name="Pessoa"):
    return Rule(
        user_id=test_user.id, workspace_id=test_workspace.id, name=name, conditions_op="and",
        conditions=CONDITION, actions=[{"op": op, "value": str(member.id)}], priority=0, is_active=True,
    )


async def _count(session, model, column, tx_id):
    return (await session.execute(select(func.count()).select_from(model).where(column == tx_id))).scalar_one()


def test_the_pure_engine_leaves_person_actions_to_the_service():
    tx = Transaction(description="ALEXANDRINA", amount=Decimal("10"), type="debit", transfer_pair_id=None)
    apply_rule_actions([{"op": "split_with_person", "value": str(uuid.uuid4())}], tx, False)
    assert tx.category_id is None


async def test_validation_takes_only_a_person_of_the_people_group(session, test_user, test_workspace):
    _, _, me, shay = await _world(session, test_user, test_workspace)
    await validate_rule_definition(
        session, test_workspace.id, CONDITION, [{"op": "split_with_person", "value": str(shay.id)}]
    )
    for value in (str(me.id), str(uuid.uuid4()), "nobody", None):
        with pytest.raises(ValueError, match="Person not found"):
            await validate_rule_definition(
                session, test_workspace.id, CONDITION, [{"op": "split_with_person", "value": value}]
            )


async def test_validation_refuses_a_person_when_there_is_no_people_group(session, test_workspace):
    with pytest.raises(ValueError, match="Person not found"):
        await validate_rule_definition(
            session, test_workspace.id, CONDITION,
            [{"op": "receive_from_person", "value": str(uuid.uuid4())}],
        )


async def test_a_new_expense_is_split_all_to_the_person(session, test_user, test_workspace):
    account, _, _, shay = await _world(session, test_user, test_workspace)
    session.add(_rule(test_user, test_workspace, "split_with_person", shay))
    tx = _tx(test_user, test_workspace, account, "ALEXANDRINA ESTETICA")
    session.add(tx)
    await session.flush()

    await apply_rules_to_transaction(session, test_user.id, tx)

    split = (await session.execute(select(TransactionSplit).where(TransactionSplit.transaction_id == tx.id))).scalar_one()
    assert split.group_member_id == shay.id and split.share_amount == Decimal("200.00")
    assert (await my_share_fractions(session, [tx], test_workspace.id))[tx.id] == Decimal("0")


async def test_a_new_credit_is_registered_as_the_person_paying_back(session, test_user, test_workspace):
    account, group, me, shay = await _world(session, test_user, test_workspace)
    session.add(_rule(test_user, test_workspace, "receive_from_person", shay))
    tx = _tx(test_user, test_workspace, account, "PIX ALEXANDRINA", kind="credit", amount="800.00")
    session.add(tx)
    await session.flush()

    await apply_rules_to_transaction(session, test_user.id, tx)

    settlement = (await session.execute(select(GroupSettlement).where(GroupSettlement.receiver_transaction_id == tx.id))).scalar_one()
    assert (settlement.from_member_id, settlement.to_member_id, settlement.amount) == (shay.id, me.id, Decimal("800.00"))


async def test_each_action_writes_only_on_its_own_kind_of_row(session, test_user, test_workspace):
    account, _, _, shay = await _world(session, test_user, test_workspace)
    session.add_all([
        _rule(test_user, test_workspace, "split_with_person", shay, "A"),
        _rule(test_user, test_workspace, "receive_from_person", shay, "B"),
    ])
    credit = _tx(test_user, test_workspace, account, "ALEXANDRINA REFUND", kind="credit")
    leg = _tx(test_user, test_workspace, account, "ALEXANDRINA TRANSFER")
    leg.transfer_pair_id = uuid.uuid4()
    session.add_all([credit, leg])
    await session.flush()

    await apply_rules_to_transaction(session, test_user.id, credit)
    await apply_rules_to_transaction(session, test_user.id, leg)

    assert await _count(session, TransactionSplit, TransactionSplit.transaction_id, credit.id) == 0
    assert await _count(session, GroupSettlement, GroupSettlement.receiver_transaction_id, credit.id) == 1
    assert await _count(session, TransactionSplit, TransactionSplit.transaction_id, leg.id) == 0


async def test_preview_and_saving_leave_a_row_split_by_hand_alone(session, test_user, test_workspace):
    account, group, me, shay = await _world(session, test_user, test_workspace)
    rule = _rule(test_user, test_workspace, "split_with_person", shay)
    plain = _tx(test_user, test_workspace, account, "ALEXANDRINA 1", day=10)
    by_hand = _tx(test_user, test_workspace, account, "ALEXANDRINA 2", day=11)
    refund = _tx(test_user, test_workspace, account, "ALEXANDRINA 3", kind="credit", day=12)
    other = _tx(test_user, test_workspace, account, "MERCADO", day=13)
    session.add_all([rule, plain, by_hand, refund, other])
    await session.flush()
    session.add_all([
        TransactionSplit(id=uuid.uuid4(), transaction_id=by_hand.id, workspace_id=test_workspace.id,
                         group_member_id=me.id, share_amount=Decimal("120.00")),
        TransactionSplit(id=uuid.uuid4(), transaction_id=by_hand.id, workspace_id=test_workspace.id,
                         group_member_id=shay.id, share_amount=Decimal("80.00")),
    ])
    await session.commit()

    preview = await preview_rule(session, test_workspace.id, "and", CONDITION, rule.actions)
    assert (preview.matched, preview.will_change) == (3, 1)

    assert await apply_single_rule(session, test_workspace.id, rule) == 1
    assert await _count(session, TransactionSplit, TransactionSplit.transaction_id, plain.id) == 1
    assert await _count(session, TransactionSplit, TransactionSplit.transaction_id, by_hand.id) == 2
    assert await _count(session, TransactionSplit, TransactionSplit.transaction_id, refund.id) == 0
    assert await _count(session, TransactionSplit, TransactionSplit.transaction_id, other.id) == 0
    # Saving it again changes nothing.
    assert await apply_single_rule(session, test_workspace.id, rule) == 0


async def test_the_assistant_proposes_a_rule_with_a_person(session, test_user, test_workspace):
    _, _, me, shay = await _world(session, test_user, test_workspace)
    await session.commit()
    assert "split_with_person" in REGISTRY["propose_create_rule"].description
    assert "percent" in REGISTRY["propose_create_rule"].description
    ext = CallContext(user_id=test_user.id, workspace_id=test_workspace.id, external=True)

    groups = await REGISTRY["list_groups"].handler(session=session, ctx=ext)
    assert [g["is_people_group"] for g in groups["items"]] == [True]

    with pytest.raises(ValueError, match="Person not found"):
        await REGISTRY["propose_create_rule"].handler(
            session=session, ctx=ext, name="Alexandrina", conditions_op="and", conditions=CONDITION,
            actions=[{"op": "split_with_person", "value": str(me.id)}], apply=True,
        )
    done = await REGISTRY["propose_create_rule"].handler(
        session=session, ctx=ext, name="Alexandrina", conditions_op="and", conditions=CONDITION,
        actions=[{"op": "split_with_person", "value": str(shay.id)}], apply=True,
    )
    assert done


async def test_a_rule_without_a_person_action_never_reads_the_people_tables(session, test_user, test_workspace):
    from sqlalchemy import event

    account, *_ = await _world(session, test_user, test_workspace)
    session.add(Rule(
        user_id=test_user.id, workspace_id=test_workspace.id, name="So nota", conditions_op="and",
        conditions=CONDITION, actions=[{"op": "append_notes", "value": "x"}], priority=0, is_active=True,
    ))
    tx = _tx(test_user, test_workspace, account, "ALEXANDRINA")
    session.add(tx)
    await session.flush()

    seen: list[str] = []
    engine = session.bind.sync_engine
    listener = lambda conn, cursor, statement, *args: seen.append(statement)  # noqa: E731
    event.listen(engine, "before_cursor_execute", listener)
    try:
        await apply_rules_to_transaction(session, test_user.id, tx)
    finally:
        event.remove(engine, "before_cursor_execute", listener)

    assert tx.notes == "x"
    people_tables = re.compile(r"\b(groups|group_members|transaction_splits|group_settlements)\b")
    assert not [q for q in seen if people_tables.search(q)]


async def test_a_rule_can_give_the_person_only_a_part_of_the_row(session, test_user, test_workspace):
    account, _, me, shay = await _world(session, test_user, test_workspace)
    rule = Rule(
        user_id=test_user.id, workspace_id=test_workspace.id, name="Um terco", conditions_op="and",
        conditions=CONDITION, priority=0, is_active=True,
        actions=[{"op": "split_with_person", "value": {"member_id": str(shay.id), "percent": 33.33}}],
    )
    session.add(rule)
    tx = _tx(test_user, test_workspace, account, "ALEXANDRINA SEGURO", amount="245.27")
    session.add(tx)
    await session.flush()

    await validate_rule_definition(session, test_workspace.id, CONDITION, rule.actions)
    await apply_rules_to_transaction(session, test_user.id, tx)

    rows = (await session.execute(select(TransactionSplit).where(TransactionSplit.transaction_id == tx.id))).scalars().all()
    by_member = {r.group_member_id: r.share_amount for r in rows}
    assert by_member[shay.id] == Decimal("81.75")
    assert by_member[me.id] == Decimal("163.52")
    assert (await my_share_fractions(session, [tx], test_workspace.id))[tx.id] > Decimal("0.6")


async def test_the_percent_is_validated(session, test_user, test_workspace):
    _, _, _, shay = await _world(session, test_user, test_workspace)
    for percent in (0, -5, 101, "abc"):
        with pytest.raises(ValueError, match="percent"):
            await validate_rule_definition(
                session, test_workspace.id, CONDITION,
                [{"op": "split_with_person", "value": {"member_id": str(shay.id), "percent": percent}}],
            )
    with pytest.raises(ValueError, match="only split_with_person"):
        await validate_rule_definition(
            session, test_workspace.id, CONDITION,
            [{"op": "receive_from_person", "value": {"member_id": str(shay.id), "percent": 50}}],
        )
    await validate_rule_definition(
        session, test_workspace.id, CONDITION,
        [{"op": "split_with_person", "value": {"member_id": str(shay.id), "percent": 100}}],
    )
