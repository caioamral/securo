"""A transaction split across categories counts part by part in the planning
screens, as it does in the dashboard and the reports (ADR 0017).

Budget vs. actual, Income × Consumption and the cash plan's history read
the rows with a single category only, so a split row vanished from them.
"""
from decimal import Decimal

import pytest

from app.schemas.transaction_category_line import (
    TransactionCategoryLineInput as Line,
    TransactionCategoryLinesInput as Lines,
)
from app.services import category_line_service
from app.services.budget_report_service import build_budget_report
from app.services.income_consumption_service import build_income_consumption
from tests.test_cash_plan import MONTH, TODAY, _category, _tx, _workspace


async def _split(session, tx, *parts):
    await category_line_service.replace_lines(
        session, tx,
        Lines(share_type="exact", lines=[Line(category_id=c.id, amount=Decimal(a)) for c, a in parts]),
    )
    await session.commit()


@pytest.mark.asyncio
async def test_budget_report_counts_each_part_of_a_split_row(session):
    user_id, ws, checking, _, _ = await _workspace(session)
    groceries = _category(user_id, ws, "Groceries")
    household = _category(user_id, ws, "Household")
    session.add_all([groceries, household])
    tx = _tx(user_id, ws, checking, "MARKET", "200.00", MONTH)
    session.add(tx)
    await session.flush()
    await _split(session, tx, (groceries, "120.00"), (household, "80.00"))

    report = await build_budget_report(session, ws.id, reference_date=TODAY)

    by_name = {line.category_name: line for line in report.months[0].lines}
    assert by_name["Groceries"].actual == Decimal("120.00")
    assert by_name["Household"].actual == Decimal("80.00")


@pytest.mark.asyncio
async def test_a_loan_repaid_with_interest_shows_the_interest_as_income_and_the_rest_as_a_move(session):
    user_id, ws, checking, _, _ = await _workspace(session)
    loan = _category(user_id, ws, "Loan to someone")
    loan.treat_as_transfer = True
    loan.separate_directions = True
    interest = _category(user_id, ws, "Yield")
    session.add_all([loan, interest])
    tx = _tx(user_id, ws, checking, "PIX RECEBIDO", "3482.02", MONTH, type="credit")
    session.add(tx)
    await session.flush()
    await _split(session, tx, (loan, "3333.33"), (interest, "148.69"))

    report = await build_budget_report(session, ws.id, reference_date=TODAY)

    lines = {(line.category_name, line.direction.value): line.actual for line in report.months[0].lines}
    assert lines[("Yield", "inflow")] == Decimal("148.69")
    assert lines[("Loan to someone", "inflow")] == Decimal("3333.33")


@pytest.mark.asyncio
async def test_income_consumption_counts_the_consumed_part_of_a_split_row(session):
    user_id, ws, checking, _, _ = await _workspace(session)
    groceries = _category(user_id, ws, "Groceries")
    household = _category(user_id, ws, "Household")
    salary = _category(user_id, ws, "Salary")
    session.add_all([groceries, household, salary])
    session.add(_tx(user_id, ws, checking, "PAY", "1000.00", MONTH, type="credit", category_id=salary.id))
    tx = _tx(user_id, ws, checking, "MARKET", "200.00", MONTH)
    session.add(tx)
    await session.flush()
    await _split(session, tx, (groceries, "120.00"), (household, "80.00"))

    result = await build_income_consumption(session, ws.id, month=MONTH, reference_date=TODAY)

    shown = next(m for m in result.months if m.month == MONTH)
    assert shown.income == Decimal("1000.00")
    assert shown.consumption == Decimal("200.00")
