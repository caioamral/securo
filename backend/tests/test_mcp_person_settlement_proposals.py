"""propose_settle_with_person: closes the past with a person, leaving open what is due from a date (ADR 0183)."""
import uuid
from datetime import date, datetime, timezone
from decimal import Decimal

from sqlalchemy import select

import mcp_server.tools  # noqa: F401
from app.models.account import Account
from app.models.group import Group, GroupMember
from app.models.group_settlement import GroupSettlement
from app.models.transaction import Transaction
from app.models.transaction_split import TransactionSplit
from app.services import balance_service
from app.services.rule_people_service import PEOPLE_GROUP_NOTE
from mcp_server.auth import CallContext
from mcp_server.registry import REGISTRY


async def _world(session, test_user, test_workspace):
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


def _split(test_user, test_workspace, account, shay, amount, day, effective):
    tx = Transaction(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, account_id=account.id,
        description="X", amount=Decimal(amount), currency="BRL", date=day, effective_date=effective,
        type="debit", source="manual", status="posted", created_at=datetime.now(timezone.utc),
    )
    part = TransactionSplit(
        id=uuid.uuid4(), transaction_id=tx.id, workspace_id=test_workspace.id,
        group_member_id=shay.id, share_amount=Decimal(amount),
    )
    return tx, part


async def _setup(session, test_user, test_workspace):
    account, group, me, shay = await _world(session, test_user, test_workspace)
    old_tx, old_part = _split(test_user, test_workspace, account, shay, "300.00", date(2026, 11, 10), date(2026, 11, 10))
    new_tx, new_part = _split(test_user, test_workspace, account, shay, "200.00", date(2026, 12, 10), date(2027, 1, 5))
    session.add_all([old_tx, new_tx])
    await session.flush()
    session.add_all([old_part, new_part])
    # She paid 1,000 in all: 500 more than the 500 put on her.
    session.add(GroupSettlement(
        id=uuid.uuid4(), group_id=group.id, workspace_id=test_workspace.id, from_member_id=shay.id,
        to_member_id=me.id, amount=Decimal("1000.00"), currency="BRL", date=date(2026, 12, 8),
    ))
    await session.commit()
    ext = CallContext(user_id=test_user.id, workspace_id=test_workspace.id, external=True)
    return group, me, shay, ext


async def _balance(session, test_user, test_workspace, group, shay):
    result = await balance_service.compute_balances(session, group.id, test_workspace.id, test_user.id)
    assert result is not None
    return next((Decimal(str(ln["amount"])) for ln in result["lines"] if ln["member_id"] == shay.id), Decimal("0"))


async def test_settling_up_to_a_date_leaves_open_what_is_still_due(session, test_user, test_workspace):
    group, me, shay, ext = await _setup(session, test_user, test_workspace)
    assert await _balance(session, test_user, test_workspace, group, shay) == Decimal("-500.00")

    preview = await REGISTRY["propose_settle_with_person"].handler(
        session=session, ctx=ext, person="Shay", keep_from="2027-01-01",
    )
    # You owe her 500 once her 200 of January counts; to leave exactly the 200 open you pay her 700.
    assert preview["balance"]["amount"] == "-500.00"
    assert preview["stays_open"]["amount"] == "200.00"
    assert preview["settlement"]["amount"] == "700.00"
    assert preview["settlement"]["from"] == "you" and preview["settlement"]["creates_transaction"] is False
    assert await _balance(session, test_user, test_workspace, group, shay) == Decimal("-500.00")

    done = await REGISTRY["propose_settle_with_person"].handler(
        session=session, ctx=ext, person="Shay", keep_from="2027-01-01", apply=True,
    )
    assert done["applied"] is True
    assert await _balance(session, test_user, test_workspace, group, shay) == Decimal("200.00")
    saved = (await session.execute(select(GroupSettlement).where(GroupSettlement.id == uuid.UUID(done["settlement_id"])))).scalar_one()
    assert saved.transaction_id is None and saved.receiver_transaction_id is None and saved.from_member_id == me.id


async def test_a_fixed_amount_and_the_guards(session, test_user, test_workspace):
    group, _, shay, ext = await _setup(session, test_user, test_workspace)
    tool = REGISTRY["propose_settle_with_person"].handler

    assert "keep_from" in (await tool(session=session, ctx=ext, person="Shay"))["error"]
    assert "one of them" in (await tool(session=session, ctx=ext, person="Shay", keep_from="2027-01-01", amount=10))["error"]
    assert "not found" in (await tool(session=session, ctx=ext, person="Nobody", amount=10))["error"]
    assert "YYYY-MM-DD" in (await tool(session=session, ctx=ext, person="Shay", keep_from="soon"))["error"]

    fixed = await tool(session=session, ctx=ext, person="Shay", amount=100, apply=True)
    assert fixed["applied"] is True and fixed["settlement"]["amount"] == "100.00"
    assert await _balance(session, test_user, test_workspace, group, shay) == Decimal("-400.00")

    # After that 100 she is owed 400; to leave her 200 open you pay 600 more.
    again = await tool(session=session, ctx=ext, person="Shay", keep_from="2026-12-01")
    assert again["settlement"]["amount"] == "600.00"

    # A balance already where it should be has nothing to settle.
    await tool(session=session, ctx=ext, person="Shay", keep_from="2026-12-01", apply=True)
    assert "nothing to settle" in (await tool(session=session, ctx=ext, person="Shay", keep_from="2026-12-01"))["error"]
