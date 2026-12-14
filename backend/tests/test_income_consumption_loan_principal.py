"""The principal paid down on a loan counts in what was set aside (ADR 0128)."""
import uuid
from datetime import date
from decimal import Decimal

import pytest

from app.models.account import Account
from app.models.mortgage_payment_allocation import MortgagePaymentAllocation
from app.services.income_consumption_service import build_income_consumption
from tests.test_card_recurring import _tx
from tests.test_income_consumption_spending_types import NOV, TODAY, ZERO, _cat, _month, _world

pytestmark = pytest.mark.asyncio


async def _loan(session, user_id, ws, name="Financiamento") -> Account:
    loan = Account(
        id=uuid.uuid4(), user_id=user_id, workspace_id=ws.id, name=name,
        type="loan", balance=Decimal("0"), currency="BRL",
    )
    session.add(loan)
    await session.flush()
    return loan


def _split(ws, payment, loan, principal, interest) -> MortgagePaymentAllocation:
    return MortgagePaymentAllocation(
        workspace_id=ws.id, payment_transaction_id=payment.id, loan_account_id=loan.id,
        principal_amount=Decimal(principal), interest_amount=Decimal(interest),
    )


async def test_the_principal_counts_as_saved_and_the_payment_stays_consumption(session):
    user_id, ws, checking, savings, card, cats = await _world(session)
    housing = _cat(user_id, ws, "Financiamento", spending_type="fixed")
    session.add(housing)
    loan = await _loan(session, user_id, ws)
    payment = _tx(user_id, ws, checking, "PRESTACAO", "2500.00", date(2026, 11, 15), category_id=housing.id)
    session.add(payment)
    await session.flush()
    session.add(_split(ws, payment, loan, "900.00", "1600.00"))
    await session.commit()

    report = await build_income_consumption(session, ws.id, reference_date=TODAY)
    nov = _month(report, NOV)
    # The payment is still spent: 5500 of the world plus 2500, all of it fixed.
    assert nov.consumption == Decimal("8000.00")
    assert nov.by_spending_type.fixed == Decimal("5500.00")
    # 900 of it paid the debt down.
    assert nov.saved == Decimal("900.00")
    saved = report.saved
    assert saved is not None
    assert saved.into_loans == Decimal("900.00")
    assert saved.into_assets == ZERO


async def test_a_payment_split_across_two_loans_adds_both_principals(session):
    user_id, ws, checking, savings, card, cats = await _world(session)
    first = await _loan(session, user_id, ws, "Casa")
    second = await _loan(session, user_id, ws, "Carro")
    payment = _tx(user_id, ws, checking, "PRESTACOES", "3000.00", date(2026, 11, 15))
    session.add(payment)
    await session.flush()
    session.add_all([
        _split(ws, payment, first, "700.00", "1300.00"),
        _split(ws, payment, second, "600.00", "400.00"),
    ])
    await session.commit()

    report = await build_income_consumption(session, ws.id, reference_date=TODAY)
    assert _month(report, NOV).saved == Decimal("1300.00")
    assert report.saved is not None
    assert report.saved.into_loans == Decimal("1300.00")


async def test_only_interest_is_not_saved(session):
    user_id, ws, checking, savings, card, cats = await _world(session)
    loan = await _loan(session, user_id, ws)
    payment = _tx(user_id, ws, checking, "JUROS", "400.00", date(2026, 11, 15))
    session.add(payment)
    await session.flush()
    session.add(_split(ws, payment, loan, "0.00", "400.00"))
    await session.commit()

    report = await build_income_consumption(session, ws.id, reference_date=TODAY)
    assert _month(report, NOV).saved == ZERO
    assert report.saved is None or report.saved.into_loans == ZERO


async def test_another_workspace_principal_is_not_read(session):
    user_id, ws, checking, savings, card, cats = await _world(session)
    _, other_ws, other_checking, *_ = await _world(session)
    loan = await _loan(session, user_id, other_ws)
    payment = _tx(user_id, other_ws, other_checking, "PRESTACAO", "1000.00", date(2026, 11, 15))
    session.add(payment)
    await session.flush()
    session.add(_split(other_ws, payment, loan, "500.00", "500.00"))
    await session.commit()

    mine = await build_income_consumption(session, ws.id, reference_date=TODAY)
    assert _month(mine, NOV).saved == ZERO
    theirs = await build_income_consumption(session, other_ws.id, reference_date=TODAY)
    assert _month(theirs, NOV).saved == Decimal("500.00")


async def test_the_share_of_what_was_left_counts_the_principal_on_both_sides(session):
    """The principal is consumption (out of the net) and saved: over the net alone
    the share passed 100% (ADR 0130)."""
    user_id, ws, checking, savings, card, cats = await _world(session)
    loan = await _loan(session, user_id, ws)
    payment = _tx(user_id, ws, checking, "PRESTACAO", "4800.00", date(2026, 11, 15))
    session.add(payment)
    await session.flush()
    session.add(_split(ws, payment, loan, "4500.00", "300.00"))
    await session.commit()

    report = await build_income_consumption(session, ws.id, reference_date=TODAY)
    nov = _month(report, NOV)
    assert report.saved is not None
    # saved 4500 over a net of 2200 would be 205%; over 2200 + 4500 it is 67%.
    assert nov.net > 0 and report.saved.into_loans == Decimal("4500.00")
    assert report.saved.share_of_net == (nov.saved / (nov.net + report.saved.into_loans)).quantize(Decimal("0.0001"))
    assert report.saved.share_of_net is not None
    assert report.saved.share_of_net <= 1


async def test_without_a_loan_the_share_is_unchanged(session):
    user_id, ws, checking, savings, card, cats = await _world(session)
    report = await build_income_consumption(session, ws.id, reference_date=TODAY)
    nov = _month(report, NOV)
    assert report.saved is not None and report.saved.into_loans == ZERO
    if nov.net > 0 and report.saved.share_of_net is not None:
        assert report.saved.share_of_net == (nov.saved / nov.net).quantize(Decimal("0.0001"))
