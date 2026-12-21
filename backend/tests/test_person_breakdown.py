"""What makes up a person's balance and what is still to come (ADR 0207)."""
import uuid
from datetime import date, datetime, timezone
from decimal import Decimal

from sqlalchemy import select

from app.models.account import Account
from app.models.group import GroupMember
from app.models.group_settlement import GroupSettlement
from app.models.transaction import Transaction
from app.schemas.transaction_split import TransactionSplitInput, TransactionSplitsInput
from app.services import split_service
from app.services.person_breakdown_service import build_people_breakdown
from tests.test_rule_people_actions import _tx, _world

TODAY = date(2026, 12, 15)


async def _split(session, test_user, tx, member, pct):
    await session.flush()
    await split_service.replace_splits(
        session, tx,
        TransactionSplitsInput(
            share_type="percent", splits=[TransactionSplitInput(group_member_id=member.id, share_pct=Decimal(pct))]
        ),
        test_user.id,
    )


def _parcel(test_user, test_workspace, card, number, total, charged, amount="100.00"):
    return Transaction(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, account_id=card.id,
        description=f"CHRONOS {number:02d}/{total:02d}", amount=Decimal(amount), amount_primary=Decimal(amount),
        currency="BRL", date=charged, effective_date=charged, type="debit", source="sync", status="posted",
        installment_number=number, total_installments=total, installment_total_amount=Decimal(amount) * total,
        installment_purchase_date=date(2026, 5, 3), created_at=datetime.now(timezone.utc),
    )


async def test_no_people_group_is_an_empty_answer(session, test_user, test_workspace):
    out = await build_people_breakdown(session, test_workspace.id, test_user.id, TODAY)
    assert out.people == []


async def test_the_newest_rows_explain_the_balance_and_the_rest_is_other(session, test_user, test_workspace):
    account, _, _, shay = await _world(session, test_user, test_workspace)
    old = _tx(test_user, test_workspace, account, "Antiga", amount="500.00", day=2)
    new = _tx(test_user, test_workspace, account, "Nova", amount="200.00", day=20)
    session.add_all([old, new])
    await _split(session, test_user, old, shay, "100")
    await _split(session, test_user, new, shay, "100")
    # Part of the old one was already paid: 300 of the 700 is left, the new row 200 plus 100 of the old.
    group_id = shay.group_id
    me = (await session.execute(
        select(GroupMember).where(GroupMember.group_id == group_id, GroupMember.is_self.is_(True))
    )).scalar_one()
    session.add(GroupSettlement(
        id=uuid.uuid4(), group_id=group_id, workspace_id=test_workspace.id, from_member_id=shay.id,
        to_member_id=me.id, amount=Decimal("400.00"), currency="BRL", date=date(2026, 12, 1),
    ))
    await session.flush()

    out = await build_people_breakdown(session, test_workspace.id, test_user.id, TODAY)

    [person] = out.people
    assert person.balance == Decimal("300.00")
    assert [(i.description, i.amount, i.partial) for i in person.items] == [("Nova", Decimal("200.00"), False), ("Antiga", Decimal("100.00"), True)]
    assert sum(i.amount_default for i in person.items) == person.balance
    assert person.bills == [] and person.path == []


async def test_installments_still_to_come_land_one_per_bill_and_move_the_balance(session, test_user, test_workspace):
    account, _, _, shay = await _world(session, test_user, test_workspace)
    card = Account(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, name="Visa", type="credit_card",
        balance=Decimal("0"), currency="BRL", statement_close_day=28, payment_due_day=10,
    )
    session.add(card)
    await session.flush()
    for n, charged in ((6, date(2026, 10, 3)), (7, date(2026, 11, 3))):
        tx = _parcel(test_user, test_workspace, card, n, 8, charged)
        session.add(tx)
        await _split(session, test_user, tx, shay, "100")
    await session.flush()

    out = await build_people_breakdown(session, test_workspace.id, test_user.id, TODAY)

    [person] = out.people
    assert person.balance == Decimal("200.00")
    assert [(b.account_name, len(b.items)) for b in person.bills][0][0] == "Visa"
    numbers = [i.number for b in person.bills for i in b.items]
    assert numbers == [8]
    assert all(len(b.items) == 1 for b in person.bills)  # never two on one bill
    assert person.path[0].balance == person.balance + person.bills[0].total_default
