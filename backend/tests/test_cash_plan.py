"""The cash plan: liquid money day by day and month by month, card bills on their due dates."""
import uuid
from datetime import date, timedelta
from decimal import Decimal

import pytest
from httpx import AsyncClient

from app.core.app_clock import app_today
from app.models.account import Account
from app.models.workspace import Workspace
from app.schemas.forecast import CashPlanEventKind, FlowDirectionEnum
from app.services.cash_plan_service import TYPICAL_WINDOW_DAYS, build_cash_plan
from app.services.credit_card_service import close_date_for_bill, compute_effective_date
from app.services.loan_schedule import add_months
from tests.test_card_recurring import _tx

TODAY = app_today()
CLOSE_DAY, DUE_DAY = 3, 10


async def _workspace(session, *, cycle=True):
    user_id = uuid.uuid4()
    ws = Workspace(id=uuid.uuid4(), name="Cash WS", default_currency="BRL")
    checking = Account(
        id=uuid.uuid4(), user_id=user_id, workspace_id=ws.id, name="Checking",
        type="checking", balance=Decimal("0"), currency="BRL",
    )
    savings = Account(
        id=uuid.uuid4(), user_id=user_id, workspace_id=ws.id, name="Savings",
        type="savings", balance=Decimal("0"), currency="BRL",
    )
    card = Account(
        id=uuid.uuid4(), user_id=user_id, workspace_id=ws.id, name="Card",
        type="credit_card", balance=Decimal("0"), currency="BRL",
        statement_close_day=CLOSE_DAY if cycle else None,
        payment_due_day=DUE_DAY if cycle else None,
    )
    session.add_all([ws, checking, savings, card])
    await session.flush()
    return user_id, ws, checking, savings, card


def _card_tx(user_id, ws, card, description, amount, charged_on, **kw):
    tx = _tx(user_id, ws, card, description, amount, charged_on, **kw)
    if card.statement_close_day:
        tx.effective_date = compute_effective_date(charged_on, CLOSE_DAY, DUE_DAY)
    return tx


@pytest.mark.asyncio
async def test_the_money_available_leaves_card_debt_out(session):
    user_id, ws, checking, savings, card = await _workspace(session)
    session.add(_tx(user_id, ws, checking, "Salário", "5000.00", TODAY - timedelta(days=3), type="credit"))
    session.add(_tx(user_id, ws, savings, "Reserva", "2000.00", TODAY - timedelta(days=3), type="credit"))
    session.add(_card_tx(user_id, ws, card, "LOJA", "1000.00", TODAY - timedelta(days=2)))
    await session.commit()

    plan = await build_cash_plan(session, ws.id, reference_date=TODAY)

    assert plan.available_now == Decimal("7000.00")
    assert plan.card_debt == Decimal("-1000.00")
    # Today's point of the month's history is the money there now.
    today_point = next(d for d in plan.days if d.date == TODAY)
    assert today_point.actual and today_point.balance == Decimal("7000.00")


@pytest.mark.asyncio
async def test_a_future_bill_adds_installments_subscriptions_and_typical_spending(session):
    user_id, ws, checking, _, card = await _workspace(session)
    # An installment purchase, 2 of 6 charged: the rest are projected.
    session.add(_card_tx(user_id, ws, card, "MAGAZINE 1/6", "300.00", add_months(TODAY, -1) - timedelta(days=1)))
    session.add(_card_tx(user_id, ws, card, "MAGAZINE 2/6", "300.00", TODAY - timedelta(days=1)))
    # A subscription billed every month.
    for n in range(1, 5):
        session.add(_card_tx(user_id, ws, card, "NETFLIX.COM", "44.90", add_months(TODAY, -n) + timedelta(days=1)))
    # Everyday spending, 900 in the window.
    for n in range(1, 4):
        session.add(_card_tx(user_id, ws, card, f"PADARIA {n}", "300.00", TODAY - timedelta(days=10 * n)))
    await session.commit()

    plan = await build_cash_plan(session, ws.id, reference_date=TODAY)

    # A bill whose whole cycle is still ahead.
    due = add_months(compute_effective_date(TODAY, CLOSE_DAY, DUE_DAY), 2)
    [bill] = [b for b in plan.bills if b.due_date == due]
    assert bill.estimated and not bill.cycle_assumed
    assert bill.posted == Decimal("0.00")
    assert bill.installments == Decimal("300.00")  # one installment, never counted twice
    assert bill.subscriptions == Decimal("44.90")
    first, close = close_date_for_bill(add_months(due, -1), CLOSE_DAY), close_date_for_bill(due, CLOSE_DAY)
    expected_typical = (Decimal("900") / TYPICAL_WINDOW_DAYS * (close - first).days).quantize(Decimal("0.01"))
    assert bill.typical == expected_typical
    assert bill.amount == bill.installments + bill.subscriptions + bill.typical
    # The bill reaches the accounts on its due date, as one outflow.
    bill_events = [e for e in plan.agenda if e.kind == CashPlanEventKind.BILL]
    assert all(e.direction == FlowDirectionEnum.OUTFLOW for e in bill_events)


@pytest.mark.asyncio
async def test_a_closed_bill_is_what_the_card_holds_up_to_the_debt_owed(session):
    user_id, ws, checking, _, card = await _workspace(session)
    # Between the bill's close (the 3rd) and its due date (the 10th).
    today = date(2026, 11, 5)
    session.add(_tx(user_id, ws, checking, "Salário", "8000.00", date(2026, 10, 1), type="credit"))
    session.add(_card_tx(user_id, ws, card, "MERCADO", "1200.00", date(2026, 10, 25)))
    # Paid part of it already: only 700 is still owed on the card.
    session.add(_tx(user_id, ws, card, "PAGAMENTO RECEBIDO", "500.00", date(2026, 11, 4), type="credit"))
    await session.commit()

    plan = await build_cash_plan(session, ws.id, reference_date=today)

    [bill] = [b for b in plan.bills if b.due_date == date(2026, 11, 10)]
    assert not bill.estimated
    assert bill.posted == Decimal("1200.00")
    assert bill.amount == Decimal("700.00")
    assert bill.typical == bill.installments == bill.subscriptions == Decimal("0.00")


@pytest.mark.asyncio
async def test_a_card_without_cycle_days_is_billed_on_an_assumed_cycle(session):
    user_id, ws, _, _, card = await _workspace(session, cycle=False)
    session.add(_card_tx(user_id, ws, card, "LOJA", "100.00", TODAY - timedelta(days=1)))
    await session.commit()

    plan = await build_cash_plan(session, ws.id, reference_date=TODAY)

    assert plan.cards_without_cycle == ["Card"]
    assert plan.bills and all(b.cycle_assumed for b in plan.bills)


@pytest.mark.asyncio
async def test_a_monthly_paycheck_enters_the_months_ahead(session):
    user_id, ws, checking, _, _ = await _workspace(session)
    for n in range(1, 5):
        session.add(_tx(user_id, ws, checking, "ACME LTDA SALARIO", "10000.00", add_months(TODAY, -n), type="credit"))
    await session.commit()

    plan = await build_cash_plan(session, ws.id, reference_date=TODAY)

    later = plan.months[2]
    assert later.inflow == Decimal("10000.00")
    assert any(e.kind == CashPlanEventKind.INCOME for e in plan.agenda)


@pytest.mark.asyncio
async def test_income_without_a_regular_day_enters_as_a_daily_average(session):
    user_id, ws, checking, _, _ = await _workspace(session)
    # Profit shares from the same sender: every month, but never on the same day.
    for days_ago, amount in ((8, "36000.00"), (30, "33000.00"), (55, "30000.00")):
        session.add(_tx(user_id, ws, checking, "MY COMPANY LTDA", amount, TODAY - timedelta(days=days_ago), type="credit"))
    await session.commit()

    plan = await build_cash_plan(session, ws.id, reference_date=TODAY)

    expected = (Decimal("99000.00") / TYPICAL_WINDOW_DAYS).quantize(Decimal("0.01"))
    assert plan.daily_typical_income == expected
    later = plan.months[2]
    assert later.typical_income > Decimal("30000")
    assert later.inflow == later.typical_income


@pytest.mark.asyncio
async def test_a_detected_paycheck_is_not_counted_again_as_typical_income(session):
    user_id, ws, checking, _, _ = await _workspace(session)
    for n in range(1, 5):
        session.add(_tx(user_id, ws, checking, "ACME LTDA SALARIO", "10000.00", add_months(TODAY, -n), type="credit"))
    await session.commit()

    plan = await build_cash_plan(session, ws.id, reference_date=TODAY)

    assert plan.daily_typical_income == Decimal("0.00")


@pytest.mark.asyncio
async def test_paying_the_card_is_not_spending_from_the_accounts(session):
    user_id, ws, checking, _, _ = await _workspace(session)
    session.add(_tx(user_id, ws, checking, "Salário", "9000.00", TODAY - timedelta(days=60), type="credit"))
    session.add(_tx(user_id, ws, checking, "PAGAMENTO FATURA CARTAO", "900.00", TODAY - timedelta(days=20)))
    session.add(_tx(user_id, ws, checking, "FARMACIA", "90.00", TODAY - timedelta(days=20)))
    await session.commit()

    plan = await build_cash_plan(session, ws.id, reference_date=TODAY)

    # Only the pharmacy counts as the accounts' typical spending.
    assert plan.daily_typical_spending == (Decimal("90") / TYPICAL_WINDOW_DAYS).quantize(Decimal("0.01"))


@pytest.mark.asyncio
async def test_months_chain_their_balances(session):
    user_id, ws, checking, _, _ = await _workspace(session)
    session.add(_tx(user_id, ws, checking, "Salário", "3000.00", TODAY - timedelta(days=5), type="credit"))
    await session.commit()

    plan = await build_cash_plan(session, ws.id, months=3, reference_date=TODAY)

    assert len(plan.months) == 3 and plan.months[0].partial
    previous = plan.available_now
    for month in plan.months:
        assert month.balance == previous + month.inflow - month.outflow
        previous = month.balance
    assert plan.end_of_month == plan.months[0].balance


@pytest.mark.asyncio
async def test_the_route_reads_only_the_callers_workspace(client: AsyncClient, auth_headers, session):
    other_user, other_ws, other_checking, _, _ = await _workspace(session)
    session.add(_tx(other_user, other_ws, other_checking, "Salário", "99999.00", TODAY, type="credit"))
    await session.commit()

    response = await client.get("/api/forecast/cash-plan?months=2", headers=auth_headers)

    assert response.status_code == 200
    body = response.json()
    assert len(body["months"]) == 2
    assert Decimal(body["available_now"]) != Decimal("99999.00")
