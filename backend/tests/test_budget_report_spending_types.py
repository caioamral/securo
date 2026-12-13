"""Budget vs. actual by spending type (ADR 0123): each spending line says its
category's type, and each month adds the lines up by type."""
from decimal import Decimal

import pytest

from app.services.budget_report_service import build_budget_report
from tests.test_cash_plan import MONTH, TODAY, _budget, _card_tx, _category, _tx, _workspace


@pytest.mark.asyncio
async def test_a_month_adds_its_spending_up_by_type(session):
    user_id, ws, checking, _, card = await _workspace(session)
    rent = _category(user_id, ws, "Rent")
    groceries = _category(user_id, ws, "Groceries")
    games = _category(user_id, ws, "Games")
    other = _category(user_id, ws, "Other")
    salary = _category(user_id, ws, "Salary")
    rent.spending_type, groceries.spending_type, games.spending_type = "fixed", "essential_variable", "cuttable"
    salary.spending_type = "fixed"  # a type on an income category is not read
    session.add_all([rent, groceries, games, other, salary])
    session.add_all([
        _budget(user_id, ws, rent, "2000.00"), _budget(user_id, ws, groceries, "900.00"),
        _budget(user_id, ws, salary, "5000.00"),
    ])
    session.add_all([
        _tx(user_id, ws, checking, "PAY", "5000.00", MONTH, type="credit", category_id=salary.id),
        _tx(user_id, ws, checking, "RENT", "2000.00", MONTH, category_id=rent.id),
        _card_tx(user_id, ws, card, "MARKET", "350.00", MONTH, category_id=groceries.id),
        _card_tx(user_id, ws, card, "GAME", "120.00", MONTH, category_id=games.id),
        _tx(user_id, ws, checking, "MISC", "40.00", MONTH, category_id=other.id),
    ])
    await session.commit()

    [month] = (await build_budget_report(session, ws.id, reference_date=TODAY)).months

    by_name = {line.category_name: line for line in month.lines}
    assert by_name["Rent"].spending_type == "fixed"
    assert by_name["Games"].spending_type == "cuttable"
    assert by_name["Salary"].spending_type is None
    subtotals = {s.spending_type: (s.planned, s.actual, s.unbudgeted) for s in month.by_spending_type}
    assert subtotals == {
        "fixed": (Decimal("2000.00"), Decimal("2000.00"), Decimal("0")),
        "essential_variable": (Decimal("900.00"), Decimal("350.00"), Decimal("0")),
        "cuttable": (Decimal("0"), Decimal("0"), Decimal("120.00")),
        "untyped": (Decimal("0"), Decimal("0"), Decimal("40.00")),
    }
    assert [s.spending_type for s in month.by_spending_type] == ["fixed", "essential_variable", "cuttable", "untyped"]
    assert sum(s.planned for s in month.by_spending_type) == month.planned_outflow
    assert sum(s.actual for s in month.by_spending_type) == month.actual_outflow
    assert sum(s.unbudgeted for s in month.by_spending_type) == month.unbudgeted_outflow
