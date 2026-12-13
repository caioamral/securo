"""The cash plan looking back: the months before this one (ADR 0138)."""
from datetime import timedelta
from decimal import Decimal

import pytest

from app.core.app_clock import app_today
from app.services.cash_plan_history_service import build_cash_plan_history
from app.services.cash_plan_service import build_cash_plan
from app.services.loan_schedule import add_months
from tests.test_card_recurring import _tx
from tests.test_cash_plan import _workspace

TODAY = app_today()
THIS_MONTH = TODAY.replace(day=1)


async def _world(session):
    user_id, ws, checking, savings, card = await _workspace(session)
    last = add_months(THIS_MONTH, -1)
    before = add_months(THIS_MONTH, -2)
    session.add(_tx(user_id, ws, checking, "Saldo", "1000.00", before.replace(day=3), type="credit"))
    session.add(_tx(user_id, ws, checking, "Salário", "5000.00", last.replace(day=5), type="credit"))
    session.add(_tx(user_id, ws, checking, "Aluguel", "1800.00", last.replace(day=10), type="debit"))
    session.add(_tx(user_id, ws, checking, "Mercado", "400.00", before.replace(day=20), type="debit"))
    await session.commit()
    return ws


@pytest.mark.asyncio
async def test_each_month_back_has_what_came_in_and_went_out_and_where_it_ended(session):
    ws = await _world(session)
    history = await build_cash_plan_history(session, ws.id, months=2, reference_date=TODAY)

    before, last = history.months
    assert before.month == add_months(THIS_MONTH, -2)
    assert last.month == add_months(THIS_MONTH, -1)
    assert last.inflow == Decimal("5000.00")
    assert last.outflow == Decimal("1800.00")
    assert last.start + last.inflow - last.outflow == last.balance
    assert before.balance == last.start
    assert before.outflow == Decimal("400.00")


@pytest.mark.asyncio
async def test_the_last_month_ends_where_the_month_under_way_starts(session):
    ws = await _world(session)
    history = await build_cash_plan_history(session, ws.id, months=2, reference_date=TODAY)
    plan = await build_cash_plan(session, ws.id, months=1, reference_date=TODAY)

    # Nothing moved yet this month, so today's money is last month's end.
    assert history.months[-1].balance == plan.available_now


@pytest.mark.asyncio
async def test_a_move_between_own_accounts_is_neither_in_nor_out(session):
    user_id, ws, checking, savings, _ = await _workspace(session)
    last = add_months(THIS_MONTH, -1)
    session.add(_tx(user_id, ws, checking, "Saldo", "1000.00", last.replace(day=2), type="credit"))
    await session.commit()
    history = await build_cash_plan_history(session, ws.id, months=1, reference_date=TODAY)
    assert history.months[0].outflow == Decimal("0.00")


@pytest.mark.asyncio
async def test_daily_balances_cover_the_days_back_when_asked(session):
    ws = await _world(session)
    history = await build_cash_plan_history(session, ws.id, months=2, reference_date=TODAY, with_daily=True)
    days = {d.date: d for d in history.daily}
    assert min(days) == add_months(THIS_MONTH, -2)
    assert max(days) == THIS_MONTH - timedelta(days=1)
    rent = days[add_months(THIS_MONTH, -1).replace(day=10)]
    assert rent.outflow == Decimal("1800.00")


@pytest.mark.asyncio
async def test_the_route_answers_and_limits_the_months(client, auth_headers):
    ok = await client.get("/api/forecast/cash-plan/history?months=3", headers=auth_headers)
    assert ok.status_code == 200
    assert len(ok.json()["months"]) == 3
    assert (await client.get("/api/forecast/cash-plan/history?months=37", headers=auth_headers)).status_code == 422
    assert (await client.get("/api/forecast/cash-plan?months=36", headers=auth_headers)).status_code == 200
    assert (await client.get("/api/forecast/cash-plan?months=37", headers=auth_headers)).status_code == 422


@pytest.mark.asyncio
async def test_a_36_month_plan_and_history_stay_fast(session):
    import time

    ws = await _world(session)
    started = time.perf_counter()
    plan = await build_cash_plan(session, ws.id, months=36, reference_date=TODAY)
    history = await build_cash_plan_history(session, ws.id, months=36, reference_date=TODAY)
    elapsed = time.perf_counter() - started

    assert len(plan.months) == 36 and len(history.months) == 36
    assert elapsed < 10
