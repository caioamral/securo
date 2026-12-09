"""Budgeted against actual, split between the accounts and the cards (ADR 0081)."""
import uuid
from datetime import timedelta
from decimal import Decimal

import pytest
from httpx import AsyncClient

from app.models.recurring_transaction import RecurringTransaction
from app.schemas.forecast import FlowDirectionEnum
from app.services.budget_report_service import CategoryNotFound, build_budget_report, build_category_detail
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


def _recurring(user_id, ws, account, category, description, amount, day):
    return RecurringTransaction(
        id=uuid.uuid4(), user_id=user_id, workspace_id=ws.id, account_id=account.id, category_id=category.id,
        description=description, amount=Decimal(amount), currency="BRL", type="debit", frequency="monthly",
        day_of_month=day, start_date=add_months(MONTH, -1), next_occurrence=add_months(MONTH, 1).replace(day=day),
        is_active=True,
    )


@pytest.mark.asyncio
async def test_a_category_opens_to_the_budget_what_was_expected_and_what_was_done(session):
    user_id, ws, checking, _, card = await _workspace(session)
    home = _category(user_id, ws, "Home")
    session.add(home)
    session.add(_budget(user_id, ws, home, "1000.00", month=add_months(MONTH, -3), card="200.00"))
    rent = _recurring(user_id, ws, checking, home, "Rent", "700.00", 2)
    power = _recurring(user_id, ws, checking, home, "Power", "120.00", 10)
    internet = _recurring(user_id, ws, card, home, "Internet", "99.00", 20)
    session.add_all([rent, power, internet])
    await session.flush()
    paid_rent = _tx(user_id, ws, checking, "RENT JAN", "700.00", MONTH.replace(day=2), category_id=home.id,
                    recurring_transaction_id=rent.id)
    session.add(paid_rent)
    session.add(_card_tx(user_id, ws, card, "HARDWARE STORE", "350.00", MONTH.replace(day=5), category_id=home.id))
    # A refund takes from what was done.
    session.add(_card_tx(user_id, ws, card, "REFUND", "50.00", MONTH.replace(day=6), category_id=home.id, type="credit"))
    session.add(_tx(user_id, ws, checking, "RENT BEFORE", "700.00", add_months(MONTH, -1).replace(day=2), category_id=home.id))
    # Another month, another category: not part of it.
    session.add(_tx(user_id, ws, checking, "LATER", "10.00", add_months(MONTH, 1).replace(day=2), category_id=home.id))
    await session.commit()

    detail = await build_category_detail(session, ws.id, home.id, MONTH, reference_date=MONTH.replace(day=15))

    assert detail.direction == FlowDirectionEnum.OUTFLOW
    assert (detail.planned, detail.card_planned) == (Decimal("1000.00"), Decimal("200.00"))
    assert detail.budget_kind == "recurring" and detail.budget_since == add_months(MONTH, -3)
    assert (detail.actual_accounts, detail.actual_card, detail.actual) == (
        Decimal("700.00"), Decimal("300.00"), Decimal("1000.00"),
    )
    assert [(t.description, t.amount, t.on_card) for t in detail.transactions] == [
        ("RENT JAN", Decimal("700.00"), False),
        ("HARDWARE STORE", Decimal("350.00"), True),
        ("REFUND", Decimal("-50.00"), True),
    ]
    assert [(e.description, e.status, e.on_card) for e in detail.expected] == [
        ("Rent", "done", False),
        ("Power", "late", False),
        ("Internet", "upcoming", True),
    ]
    assert detail.expected[0].transaction_ids == [paid_rent.id]
    assert len(detail.history) == 6
    assert detail.history[-1].month == add_months(MONTH, -1)
    assert (detail.history[-1].planned, detail.history[-1].actual) == (Decimal("1000.00"), Decimal("700.00"))


@pytest.mark.asyncio
async def test_a_category_of_another_workspace_is_not_found(session):
    _, ws, *_ = await _workspace(session)
    with pytest.raises(CategoryNotFound):
        await build_category_detail(session, ws.id, uuid.uuid4(), MONTH)


@pytest.mark.asyncio
async def test_the_category_route_reads_the_callers_workspace(client: AsyncClient, auth_headers, test_categories):
    category = test_categories[0]
    response = await client.get(f"/api/forecast/budget-report/categories/{category.id}", headers=auth_headers)
    assert response.status_code == 200
    assert response.json()["category_name"] == category.name
    missing = await client.get(f"/api/forecast/budget-report/categories/{uuid.uuid4()}", headers=auth_headers)
    assert missing.status_code == 404
