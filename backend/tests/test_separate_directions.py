"""A category that shows what came in and what went out apart (ADR 0107).

Someone else's purchases on the user's card and the transfers that pay them
back sit in one category. Its budgets plan each side, and the budget views
show both sides whole, while any other category keeps one side, with a
refund taken off its spending.
"""
import uuid
from datetime import timedelta
from decimal import Decimal

import pytest
from sqlalchemy import delete

from app.models.budget import Budget
from app.models.recurring_transaction import RecurringTransaction
from app.models.user import User
from app.schemas.budget import BudgetCreate
from app.schemas.category import CategoryUpdate
from app.schemas.forecast import FlowDirectionEnum
from app.services import budget_service, category_service
from app.services.budget_report_service import build_budget_report, build_category_detail
from app.services.cash_plan_service import build_cash_plan
from app.services.loan_schedule import add_months
from tests.test_cash_plan import MONTH, TODAY, _budget, _card_tx, _category, _tx, _workspace


def _side_budget(user_id, ws, category, amount, direction, month=MONTH):
    budget = _budget(user_id, ws, category, amount, month=month)
    budget.direction = direction
    return budget


def _viewer_in_reais(user_id):
    """The budgets page reads in the viewer's currency, and a user with none reads in the
    default (USD): these amounts would then hold only while no test left a dollar rate behind."""
    return User(
        id=user_id, email=f"{user_id}@example.com", hashed_password="x", preferences={"currency_display": "BRL"}
    )


async def _shay(session):
    """A category for someone's purchases on the card and her payments back,
    where more went out than came in over the last months."""
    user_id, ws, checking, _, card = await _workspace(session)
    shay = _category(user_id, ws, "Shay")
    shay.separate_directions = True
    session.add(shay)
    for n in (2, 3, 4):
        session.add(_card_tx(user_id, ws, card, f"CLINIC {n}", "1100.00", TODAY - timedelta(days=n * 30), category_id=shay.id))
    session.add(_tx(user_id, ws, checking, "PIX SHAY OLD", "500.00", TODAY - timedelta(days=40), type="credit", category_id=shay.id))
    return user_id, ws, checking, card, shay


@pytest.mark.asyncio
async def test_the_budget_report_shows_both_sides_whole(session):
    user_id, ws, checking, card, shay = await _shay(session)
    clothes = _category(user_id, ws, "Clothes")
    session.add(clothes)
    session.add(_side_budget(user_id, ws, shay, "2547.00", "inflow"))
    session.add(_tx(user_id, ws, checking, "PIX SHAY", "2547.00", MONTH, type="credit", category_id=shay.id))
    session.add(_card_tx(user_id, ws, card, "DRESS 12/12", "583.32", MONTH, category_id=shay.id))
    # A refund in any other category still comes off its spending.
    session.add(_card_tx(user_id, ws, card, "STORE", "300.00", MONTH, category_id=clothes.id))
    session.add(_card_tx(user_id, ws, card, "STORE REFUND", "100.00", MONTH, type="credit", category_id=clothes.id))
    await session.commit()

    report = await build_budget_report(session, ws.id, reference_date=TODAY)

    [month] = report.months
    shay_lines = {line.direction: line for line in month.lines if line.category_id == shay.id}
    received = shay_lines[FlowDirectionEnum.INFLOW]
    assert (received.planned, received.actual) == (Decimal("2547.00"), Decimal("2547.00"))
    assert received.separate_directions
    spent = shay_lines[FlowDirectionEnum.OUTFLOW]
    assert (spent.planned, spent.actual, spent.actual_card) == (None, Decimal("583.32"), Decimal("583.32"))
    assert month.actual_inflow == Decimal("2547.00")
    assert month.unbudgeted_outflow >= Decimal("583.32")

    [clothing] = [line for line in month.lines if line.category_id == clothes.id]
    assert clothing.actual == Decimal("200.00")
    assert not clothing.separate_directions


@pytest.mark.asyncio
async def test_a_side_opened_lists_only_its_own_transactions(session):
    user_id, ws, checking, card, shay = await _shay(session)
    session.add(_side_budget(user_id, ws, shay, "2547.00", "inflow"))
    session.add(_tx(user_id, ws, checking, "PIX SHAY", "2547.00", MONTH, type="credit", category_id=shay.id))
    session.add(_card_tx(user_id, ws, card, "DRESS", "583.32", MONTH, category_id=shay.id))
    await session.commit()

    received = await build_category_detail(
        session, ws.id, shay.id, reference_date=TODAY, direction=FlowDirectionEnum.INFLOW
    )
    assert received.direction == FlowDirectionEnum.INFLOW
    assert received.planned == Decimal("2547.00")
    assert [t.description for t in received.transactions] == ["PIX SHAY"]
    assert received.transactions[0].amount == Decimal("2547.00")

    spent = await build_category_detail(session, ws.id, shay.id, reference_date=TODAY)
    assert spent.direction == FlowDirectionEnum.OUTFLOW
    assert spent.planned is None
    assert [t.description for t in spent.transactions] == ["DRESS"]


@pytest.mark.asyncio
async def test_the_cash_plan_receives_what_the_inflow_budget_plans(session):
    # More went out than came in, so the category alone would read as spending.
    user_id, ws, _, _, shay = await _shay(session)
    session.add(_side_budget(user_id, ws, shay, "2547.00", "inflow"))
    session.add(_side_budget(user_id, ws, shay, "900.00", "outflow"))
    await session.commit()

    plan = await build_cash_plan(session, ws.id, reference_date=TODAY)

    later = plan.months[2]
    lines = {line.direction: line for line in later.budget_lines if line.category_id == shay.id}
    assert lines[FlowDirectionEnum.INFLOW].planned == Decimal("2547.00")
    assert lines[FlowDirectionEnum.OUTFLOW].planned == Decimal("900.00")
    assert later.budget_income == Decimal("2547.00")
    keys = [line.key for line in later.sheet if line.kind == "budget"]
    assert len(keys) == len(set(keys))


@pytest.mark.asyncio
async def test_the_budgets_page_gives_a_row_per_side(session):
    user_id, ws, checking, card, shay = await _shay(session)
    session.add(_viewer_in_reais(user_id))
    session.add(_side_budget(user_id, ws, shay, "2547.00", "inflow"))
    session.add(_tx(user_id, ws, checking, "PIX SHAY", "2547.00", MONTH, type="credit", category_id=shay.id))
    session.add(_tx(user_id, ws, checking, "CLINIC NOW", "1100.00", MONTH, category_id=shay.id))
    await session.commit()

    rows = await budget_service.get_budget_vs_actual(session, ws.id, user_id, month=MONTH)

    by_side = {row.direction: row for row in rows if row.category_id == shay.id}
    assert set(by_side) == {"inflow", "outflow"}
    assert (by_side["inflow"].budget_amount, by_side["inflow"].actual_amount) == (Decimal("2547.00"), Decimal("2547.00"))
    assert (by_side["outflow"].budget_amount, by_side["outflow"].actual_amount) == (None, Decimal("1100.00"))


@pytest.mark.asyncio
async def test_a_budget_names_its_side_only_in_such_a_category(session):
    user_id, ws, _, _, shay = await _shay(session)
    groceries = _category(user_id, ws, "Groceries")
    session.add(groceries)
    await session.commit()

    with pytest.raises(ValueError):
        await budget_service.create_budget(
            session, ws.id, user_id, BudgetCreate(category_id=shay.id, amount=Decimal("100"), month=MONTH)
        )
    with pytest.raises(ValueError):
        await budget_service.create_budget(
            session, ws.id, user_id,
            BudgetCreate(category_id=groceries.id, amount=Decimal("100"), month=MONTH, direction="inflow"),
        )
    received = await budget_service.create_budget(
        session, ws.id, user_id,
        BudgetCreate(category_id=shay.id, amount=Decimal("2547"), month=MONTH, direction="inflow", is_recurring=True),
    )
    paid = await budget_service.create_budget(
        session, ws.id, user_id,
        BudgetCreate(category_id=shay.id, amount=Decimal("900"), month=MONTH, direction="outflow", is_recurring=True),
    )
    assert (received.direction, paid.direction) == ("inflow", "outflow")
    listed = await budget_service.get_budgets(session, ws.id, MONTH)
    assert {(b.category_id, b.direction) for b in listed} == {(shay.id, "inflow"), (shay.id, "outflow")}
    resolved = await budget_service.resolved_budgets_by_side(session, ws.id, MONTH)
    assert resolved[(str(shay.id), "inflow")].amount == Decimal("2547")
    # A view that reads one side per category does not see them.
    assert str(shay.id) not in await budget_service.resolved_budgets(session, ws.id, MONTH)


@pytest.mark.asyncio
async def test_turning_it_on_asks_the_side_of_the_budgets_already_there(session):
    user_id, ws, _, _, _ = await _workspace(session)
    shay = _category(user_id, ws, "Shay")
    session.add(shay)
    session.add(_budget(user_id, ws, shay, "2547.00"))
    await session.commit()

    with pytest.raises(category_service.CategoryVisibilityError):
        await category_service.update_category(session, shay.id, ws.id, CategoryUpdate(separate_directions=True))

    updated = await category_service.update_category(
        session, shay.id, ws.id,
        CategoryUpdate(separate_directions=True, existing_budgets_direction="inflow"),
    )
    assert updated is not None and updated.separate_directions
    rows = (await session.execute(Budget.__table__.select().where(Budget.category_id == shay.id))).all()
    assert [row.direction for row in rows] == ["inflow"]


@pytest.mark.asyncio
async def test_turning_it_off_keeps_a_single_side_and_refuses_two(session):
    user_id, ws, _, _, shay = await _shay(session)
    session.add(_side_budget(user_id, ws, shay, "2547.00", "inflow"))
    session.add(_side_budget(user_id, ws, shay, "900.00", "outflow"))
    await session.commit()

    with pytest.raises(category_service.CategoryVisibilityError):
        await category_service.update_category(session, shay.id, ws.id, CategoryUpdate(separate_directions=False))

    outflow = (
        await session.execute(
            Budget.__table__.select().where(Budget.category_id == shay.id, Budget.direction == "outflow")
        )
    ).one()
    await session.execute(delete(Budget).where(Budget.id == outflow.id))
    await session.commit()

    updated = await category_service.update_category(session, shay.id, ws.id, CategoryUpdate(separate_directions=False))
    assert updated is not None and not updated.separate_directions
    rows = (await session.execute(Budget.__table__.select().where(Budget.category_id == shay.id))).all()
    assert [row.direction for row in rows] == ["auto"]


@pytest.mark.asyncio
async def test_the_route_opens_a_side(client, auth_headers, test_workspace, test_user, session):
    shay = _category(test_user.id, test_workspace, "Shay")
    shay.separate_directions = True
    session.add(shay)
    await session.commit()

    response = await client.get(
        f"/api/forecast/budget-report/categories/{shay.id}", params={"direction": "inflow"}, headers=auth_headers
    )
    assert response.status_code == 200
    assert response.json()["direction"] == "inflow"
    created = await client.post(
        "/api/budgets",
        json={"category_id": str(shay.id), "amount": "2547", "month": str(MONTH), "direction": "inflow"},
        headers=auth_headers,
    )
    assert created.status_code in (200, 201), created.text
    assert created.json()["direction"] == "inflow"
    assert str(uuid.UUID(created.json()["id"]))


async def _investments(session):
    """A transfer-like category for money invested and one for money back,
    both planned in the budget."""
    user_id, ws, checking, savings, card = await _workspace(session)
    invested = _category(user_id, ws, "Investing")
    returned = _category(user_id, ws, "Redemptions")
    for category in (invested, returned):
        category.treat_as_transfer = True
        category.separate_directions = True
    session.add_all([invested, returned])
    return user_id, ws, checking, savings, invested, returned


@pytest.mark.asyncio
async def test_investments_are_a_section_of_their_own_in_the_budget_report(session):
    user_id, ws, checking, _, invested, returned = await _investments(session)
    salary = _category(user_id, ws, "Salary")
    session.add(salary)
    session.add(_side_budget(user_id, ws, invested, "5000.00", "outflow"))
    session.add(_tx(user_id, ws, checking, "PAY", "10000.00", MONTH, type="credit", category_id=salary.id))
    session.add(_tx(user_id, ws, checking, "APLICACAO CDB", "5000.00", MONTH, category_id=invested.id))
    session.add(_tx(user_id, ws, checking, "RESGATE LTN", "2000.00", MONTH, type="credit", category_id=returned.id))
    await session.commit()

    report = await build_budget_report(session, ws.id, reference_date=TODAY)

    [month] = report.months
    lines = {(line.category_name, line.direction): line for line in month.lines}
    applied = lines[("Investing", FlowDirectionEnum.OUTFLOW)]
    assert applied.investment and (applied.planned, applied.actual) == (Decimal("5000.00"), Decimal("5000.00"))
    back = lines[("Redemptions", FlowDirectionEnum.INFLOW)]
    assert back.investment and back.actual == Decimal("2000.00")
    # Neither is income nor spending.
    assert month.actual_outflow == Decimal("0")
    assert month.unbudgeted_outflow == Decimal("0")

    detail = await build_category_detail(
        session, ws.id, returned.id, reference_date=TODAY, direction=FlowDirectionEnum.INFLOW
    )
    assert [t.description for t in detail.transactions] == ["RESGATE LTN"]


@pytest.mark.asyncio
async def test_the_cash_plan_counts_a_dated_redemption_inside_its_budget(session):
    user_id, ws, checking, _, invested, returned = await _investments(session)
    salary = _category(user_id, ws, "Salary")
    session.add(salary)
    later = add_months(MONTH, 2)
    session.add(_side_budget(user_id, ws, returned, "20000.00", "inflow", month=later))
    session.add(_side_budget(user_id, ws, invested, "3000.00", "outflow"))
    session.add(_budget(user_id, ws, salary, "10000.00"))
    session.add(_tx(user_id, ws, checking, "PAY", "10000.00", TODAY - timedelta(days=30), type="credit", category_id=salary.id))
    session.add(
        RecurringTransaction(
            id=uuid.uuid4(), user_id=user_id, workspace_id=ws.id, account_id=checking.id, category_id=returned.id,
            description="Resgate LTN", amount=Decimal("20000.00"), currency="BRL", type="credit", frequency="yearly",
            start_date=later.replace(day=4), next_occurrence=later.replace(day=4), end_date=later.replace(day=4),
            is_active=True,
        )
    )
    await session.commit()

    plan = await build_cash_plan(session, ws.id, reference_date=TODAY)

    month = next(m for m in plan.months if m.month == later)
    lines = {(line.category_id, line.direction): line for line in month.budget_lines}
    redemption = lines[(returned.id, FlowDirectionEnum.INFLOW)]
    assert (redemption.planned, redemption.dated, redemption.remaining) == (
        Decimal("20000.00"), Decimal("20000.00"), Decimal("0.00")
    )
    assert lines[(invested.id, FlowDirectionEnum.OUTFLOW)].planned == Decimal("3000.00")
    # Money back from an investment does not stand in for income.
    assert month.budget_income == Decimal("10000.00")


@pytest.mark.asyncio
async def test_the_budgets_page_marks_investment_rows(session):
    user_id, ws, checking, savings, invested, _ = await _investments(session)
    session.add(_viewer_in_reais(user_id))
    session.add(_side_budget(user_id, ws, invested, "5000.00", "outflow"))
    session.add(_tx(user_id, ws, checking, "APLICACAO", "5000.00", MONTH, category_id=invested.id))
    await session.commit()

    rows = await budget_service.get_budget_vs_actual(session, ws.id, user_id, month=MONTH)

    [row] = [r for r in rows if r.category_id == invested.id]
    assert row.investment and row.direction == "outflow"
    assert (row.budget_amount, row.actual_amount) == (Decimal("5000.00"), Decimal("5000.00"))
