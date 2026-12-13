"""The cash plan reads rows already registered with a day ahead.

A debit scheduled for later, or a transfer booked ahead, is money that will
leave the accounts: the plan counts it on its own day, or on its competence
date when one was set. A row a recurring transaction generated is counted by
the record, not twice.
"""
import uuid
from datetime import timedelta
from decimal import Decimal

import pytest

from app.core.app_clock import app_today
from app.models.recurring_transaction import RecurringTransaction
from app.services.cash_plan_service import build_cash_plan
from tests.test_card_recurring import _tx
from tests.test_cash_plan import _workspace

TODAY = app_today()


def _pending(*args, **kwargs):
    tx = _tx(*args, **kwargs)
    tx.status = "pending"
    return tx


def _ahead(plan, day):
    return next(row for row in plan.daily if row.date == day)


@pytest.mark.asyncio
async def test_a_debit_registered_for_a_later_day_leaves_the_accounts_on_that_day(session):
    user_id, ws, checking, _, _ = await _workspace(session)
    session.add(_tx(user_id, ws, checking, "Saldo", "5000.00", TODAY - timedelta(days=3), type="credit"))
    later = TODAY + timedelta(days=5)
    session.add(_pending(user_id, ws, checking, "Notebook", "1800.00", later))
    await session.commit()

    plan = await build_cash_plan(session, ws.id, reference_date=TODAY, with_daily=True)

    assert _ahead(plan, later).outflow == Decimal("1800.00")
    assert _ahead(plan, later - timedelta(days=1)).outflow == Decimal("0.00")


@pytest.mark.asyncio
async def test_the_competence_date_moves_the_day_the_row_counts(session):
    user_id, ws, checking, _, _ = await _workspace(session)
    session.add(_tx(user_id, ws, checking, "Saldo", "5000.00", TODAY - timedelta(days=3), type="credit"))
    booked = TODAY + timedelta(days=5)
    competence = TODAY + timedelta(days=9)
    session.add(
        _pending(user_id, ws, checking, "Seguro", "900.00", booked, reporting_date_override=competence)
    )
    await session.commit()

    plan = await build_cash_plan(session, ws.id, reference_date=TODAY, with_daily=True)

    assert _ahead(plan, booked).outflow < Decimal("900.00")
    assert _ahead(plan, competence).outflow >= Decimal("900.00")


@pytest.mark.asyncio
async def test_a_row_a_recurring_transaction_generated_is_not_counted_twice(session):
    user_id, ws, checking, _, _ = await _workspace(session)
    session.add(_tx(user_id, ws, checking, "Saldo", "5000.00", TODAY - timedelta(days=3), type="credit"))
    day = TODAY + timedelta(days=5)
    rule = RecurringTransaction(
        id=uuid.uuid4(), user_id=user_id, workspace_id=ws.id, account_id=checking.id,
        description="Aluguel", amount=Decimal("1200.00"), currency="BRL", type="debit",
        frequency="monthly", start_date=day, next_occurrence=day, is_active=True,
    )
    session.add(rule)
    await session.flush()
    session.add(_pending(user_id, ws, checking, "Aluguel", "1200.00", day, recurring_transaction_id=rule.id))
    await session.commit()

    plan = await build_cash_plan(session, ws.id, reference_date=TODAY, with_daily=True)

    assert Decimal("1200.00") <= _ahead(plan, day).outflow < Decimal("2400.00")
