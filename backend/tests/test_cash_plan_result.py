"""The month's result, the part of it from transfers, and the balance of every
day, on the Cash screen (ADR 0218)."""
import uuid
from datetime import timedelta
from decimal import Decimal

import pytest

from app.core.app_clock import app_today
from app.models.category import Category
from app.services.cash_plan_history_service import build_cash_plan_history
from app.services.cash_plan_service import _month_end, build_cash_plan
from app.services.loan_schedule import add_months
from tests.test_card_recurring import _tx
from tests.test_cash_plan import _workspace

TODAY = app_today()
THIS_MONTH = TODAY.replace(day=1)
LAST_MONTH = add_months(THIS_MONTH, -1)
NEXT_MONTH = add_months(THIS_MONTH, 1)


async def _world(session):
    """Money last month, this month and next month, with a redemption from and a
    deposit into an investment category."""
    user_id, ws, checking, _, _ = await _workspace(session)
    invest = Category(
        id=uuid.uuid4(), user_id=user_id, workspace_id=ws.id, name="Investimentos",
        icon="piggy-bank", color="#000000", treat_as_transfer=True,
    )
    session.add(invest)
    await session.flush()

    def row(name, amount, day, kind="debit", **kw):
        session.add(_tx(user_id, ws, checking, name, amount, day, type=kind, **kw))

    row("Saldo", "3000.00", LAST_MONTH.replace(day=2), "credit")
    row("Aluguel", "1800.00", LAST_MONTH.replace(day=10))
    row("Salário", "5000.00", THIS_MONTH, "credit")
    row("Mercado", "700.00", THIS_MONTH)
    row("Resgate CDB", "2000.00", THIS_MONTH, "credit", category_id=invest.id)
    row("Aplicação CDB", "900.00", NEXT_MONTH.replace(day=5), category_id=invest.id)
    await session.commit()
    return ws


@pytest.mark.asyncio
async def test_each_months_result_is_how_much_the_money_in_the_accounts_changes(session):
    ws = await _world(session)
    history = await build_cash_plan_history(session, ws.id, months=1, reference_date=TODAY)
    plan = await build_cash_plan(session, ws.id, months=3, reference_date=TODAY)

    past = history.months[0]
    assert past.result == past.inflow - past.outflow == past.balance - past.start
    ends = [past.balance] + [m.balance for m in plan.months]
    for previous, month in zip(ends, plan.months):
        assert month.result == month.balance - previous


@pytest.mark.asyncio
async def test_what_came_from_or_went_to_investments_is_told_apart(session):
    ws = await _world(session)
    plan = await build_cash_plan(session, ws.id, months=3, reference_date=TODAY)

    this_month, next_month, after = plan.months
    assert this_month.moved == Decimal("2000.00")
    assert next_month.moved == Decimal("-900.00")
    assert after.moved == Decimal("0.00")


@pytest.mark.asyncio
async def test_the_balance_of_every_day_ends_each_month_at_its_balance(session):
    ws = await _world(session)
    history = await build_cash_plan_history(session, ws.id, months=2, reference_date=TODAY)
    plan = await build_cash_plan(session, ws.id, months=4, reference_date=TODAY)

    first = add_months(THIS_MONTH, -2)
    assert len(history.balances) == (THIS_MONTH - first).days
    for month in history.months:
        assert history.balances[(_month_end(month.month) - first).days] == month.balance

    start = _month_end(TODAY) + timedelta(days=1)
    horizon = _month_end(add_months(THIS_MONTH, 3))
    assert len(plan.balances_ahead) == (horizon - start).days + 1
    for month in plan.months[1:]:
        assert plan.balances_ahead[(_month_end(month.month) - start).days] == month.balance
