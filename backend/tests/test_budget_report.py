"""Budgeted against actual, split between the accounts and the cards (ADR 0081)."""
from datetime import timedelta
from decimal import Decimal

import pytest
from httpx import AsyncClient

from app.schemas.forecast import FlowDirectionEnum
from app.services.budget_report_service import build_budget_report
from app.services.loan_schedule import add_months
from tests.test_cash_plan import MONTH, TODAY, _budget, _card_tx, _category, _tx, _workspace


@pytest.mark.asyncio
async def test_a_month_compares_the_budget_with_what_the_accounts_and_cards_did(session):
    user_id, ws, checking, _, card = await _workspace(session)
    groceries = _category(user_id, ws, "Groceries")
    salary = _category(user_id, ws, "Salary")
    dining = _category(user_id, ws, "Dining")
    session.add_all([groceries, salary, dining])
    session.add(_budget(user_id, ws, groceries, "900.00", card="600.00"))
    session.add(_budget(user_id, ws, salary, "5000.00"))
    session.add(_tx(user_id, ws, checking, "PAY", "5000.00", MONTH, type="credit", category_id=salary.id))
    session.add(_tx(user_id, ws, checking, "FAIR", "50.00", MONTH, category_id=groceries.id))
    session.add(_card_tx(user_id, ws, card, "MARKET", "100.00", MONTH, category_id=groceries.id))
    session.add(_card_tx(user_id, ws, card, "PIZZA", "80.00", MONTH, category_id=dining.id))
    # Paying the card is not spending.
    session.add(_tx(user_id, ws, checking, "PAGAMENTO FATURA", "700.00", MONTH))
    await session.commit()

    report = await build_budget_report(session, ws.id, reference_date=TODAY)

    [month] = report.months
    assert month.partial
    by_name = {line.category_name: line for line in month.lines}
    food = by_name["Groceries"]
    assert (food.planned, food.card_planned) == (Decimal("900.00"), Decimal("600.00"))
    assert (food.actual_accounts, food.actual_card, food.actual) == (Decimal("50.00"), Decimal("100.00"), Decimal("150.00"))
    assert by_name["Salary"].direction == FlowDirectionEnum.INFLOW
    assert by_name["Salary"].actual == Decimal("5000.00")
    # Spent with no budget: planned nothing.
    assert by_name["Dining"].planned is None and by_name["Dining"].actual_card == Decimal("80.00")
    assert month.planned_outflow == Decimal("900.00")
    assert month.actual_outflow == Decimal("150.00")
    assert month.unbudgeted_outflow == Decimal("80.00")
    assert month.actual_inflow == Decimal("5000.00")


@pytest.mark.asyncio
async def test_months_end_at_the_month_asked_and_say_how_categories_are_paid(session):
    user_id, ws, checking, _, card = await _workspace(session)
    food = _category(user_id, ws, "Food")
    session.add(food)
    for n in (20, 50):
        session.add(_card_tx(user_id, ws, card, f"M{n}", "75.00", TODAY - timedelta(days=n), category_id=food.id))
        session.add(_tx(user_id, ws, checking, f"F{n}", "25.00", TODAY - timedelta(days=n), category_id=food.id))
    await session.commit()

    report = await build_budget_report(session, ws.id, months=3, reference_date=TODAY)

    assert [m.month for m in report.months] == [add_months(MONTH, -2), add_months(MONTH, -1), MONTH]
    [mix] = report.payment_mix
    assert mix.category_id == food.id
    assert mix.card_share == Decimal("0.75")
    assert mix.card_monthly == Decimal("50.00")


@pytest.mark.asyncio
async def test_the_route_reads_the_callers_workspace(client: AsyncClient, auth_headers):
    response = await client.get("/api/forecast/budget-report", params={"months": 6}, headers=auth_headers)
    assert response.status_code == 200
    assert len(response.json()["months"]) == 6
