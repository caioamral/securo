"""Moving a recurring transaction's start date through the MCP (and the API's rule behind it)."""
import uuid
from datetime import date
from decimal import Decimal

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession

import mcp_server.tools  # noqa: F401
from app.models.account import Account
from app.models.recurring_transaction import RecurringTransaction
from mcp_server.auth import CallContext
from mcp_server.registry import REGISTRY

pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def account(session: AsyncSession, test_user, test_workspace) -> Account:
    acc = Account(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id,
        name="Conta", type="checking", balance=Decimal("0"), currency="BRL",
    )
    session.add(acc)
    await session.commit()
    return acc


async def _yearly(session, test_user, test_workspace, account, *, start, next_occurrence) -> RecurringTransaction:
    bill = RecurringTransaction(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id,
        account_id=account.id, description="ANUAL RESERVA", amount=Decimal("17159.91"),
        currency="BRL", type="debit", frequency="yearly", start_date=start,
        end_date=date(2035, 4, 30), next_occurrence=next_occurrence, is_active=True,
        auto_generate=False, amount_primary=Decimal("17159.91"), fx_rate_used=Decimal("1"),
    )
    session.add(bill)
    await session.commit()
    return bill


async def _update(session, ctx, bill, **fields):
    return await REGISTRY["propose_update_recurring_transaction"].handler(
        session=session, ctx=ctx, recurring_id=str(bill.id), **fields,
    )


async def test_an_earlier_start_date_moves_a_bill_nothing_was_generated_for(
    session, test_user, test_workspace, account
):
    start = date(2027, 4, 30)
    bill = await _yearly(session, test_user, test_workspace, account, start=start, next_occurrence=start)
    ext = CallContext(user_id=test_user.id, workspace_id=test_workspace.id, external=True)

    preview = await _update(session, ext, bill, start_date="2027-04-10")
    assert preview["changes"] == {"start_date": "2027-04-10"}
    assert preview["target"]["start_date"] == "2027-04-30"
    assert preview["target"]["next_occurrence"] == "2027-04-30"
    assert "applied" not in preview

    applied = await _update(session, ext, bill, start_date="2027-04-10", apply=True)
    assert applied["applied"] is True
    await session.refresh(bill)
    assert bill.start_date == date(2027, 4, 10)
    # Not 2028-04-10: nothing was generated, so the first charge is the new start.
    assert bill.next_occurrence == date(2027, 4, 10)


async def test_a_later_start_date_defers_the_bill(session, test_user, test_workspace, account):
    start = date(2027, 4, 10)
    bill = await _yearly(session, test_user, test_workspace, account, start=start, next_occurrence=start)
    ext = CallContext(user_id=test_user.id, workspace_id=test_workspace.id, external=True)
    await _update(session, ext, bill, start_date="2027-06-10", apply=True)
    await session.refresh(bill)
    assert bill.next_occurrence == date(2027, 6, 10)


async def test_the_pointer_never_goes_back_once_something_was_generated(
    session, test_user, test_workspace, account
):
    # The 2026 charge was generated: the pointer already sits on 2027-04-30.
    bill = await _yearly(
        session, test_user, test_workspace, account,
        start=date(2026, 4, 30), next_occurrence=date(2027, 4, 30),
    )
    ext = CallContext(user_id=test_user.id, workspace_id=test_workspace.id, external=True)
    await _update(session, ext, bill, start_date="2026-04-10", apply=True)
    await session.refresh(bill)
    assert bill.start_date == date(2026, 4, 10)
    # The 2027-04-10 occurrence is before the old pointer (2027-04-30), which the
    # rule treats as already handled: the pointer never moves behind it.
    assert bill.next_occurrence == date(2028, 4, 10)


async def test_a_bad_start_date_is_refused(session, test_user, test_workspace, account):
    start = date(2027, 4, 30)
    bill = await _yearly(session, test_user, test_workspace, account, start=start, next_occurrence=start)
    ext = CallContext(user_id=test_user.id, workspace_id=test_workspace.id, external=True)
    result = await _update(session, ext, bill, start_date="not-a-date", apply=True)
    assert "error" in result
    await session.refresh(bill)
    assert bill.start_date == start
