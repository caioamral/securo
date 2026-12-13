"""A tighter budget suggestion (ADR 0123): the cut comes out of the cuttable
categories' averages first, down to zero, then the reducible ones', down to
half; never the fixed or essential ones, nor what is already scheduled."""
import uuid
from datetime import date, datetime, timezone
from decimal import Decimal

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.budget import Budget
from app.models.category import Category
from app.models.recurring_transaction import RecurringTransaction
from app.models.transaction import Transaction
from app.schemas.budget import BudgetSuggestion
from app.services.budget_cut_service import apply_cut
from app.services.budget_service import get_budget_suggestions

TARGET = date(2025, 6, 1)  # the window is March, April and May 2025


def _s(name, kind, variable, *, scheduled="0", existing=False):
    variable, scheduled = Decimal(variable), Decimal(scheduled)
    return BudgetSuggestion(
        category_id=uuid.uuid4(), category_name=name, category_icon="x", category_color="#000000",
        suggested_amount=variable + scheduled, total_spent=variable * 3, months_with_data=3,
        variable_amount=variable, recurring_amount=scheduled, spending_type=kind, existing_budget=existing,
    )


def test_cuttable_goes_first_and_reducible_only_after():
    games, streaming = _s("Jogos", "cuttable", "300"), _s("Bares", "cuttable", "100")
    food = _s("Delivery", "reducible", "800")
    rent = _s("Aluguel", "fixed", "2000")
    groceries = _s("Mercado", "essential_variable", "1200")
    cut = apply_cut([games, streaming, food, rent, groceries], Decimal("200"))
    assert cut is not None

    assert cut.reached == Decimal("200.00") and cut.short == 0
    assert (cut.from_cuttable, cut.from_reducible) == (Decimal("200.00"), Decimal("0"))
    # Shared in proportion to the averages: 300 and 100.
    assert (games.cut_amount, streaming.cut_amount) == (Decimal("150.00"), Decimal("50.00"))
    assert games.suggested_amount == Decimal("150.00")
    assert food.cut_amount == rent.cut_amount == groceries.cut_amount == 0


def test_reducible_loses_at_most_half_and_what_is_short_is_said():
    bars = _s("Bares", "cuttable", "100", scheduled="40")
    food, clothes = _s("Delivery", "reducible", "600"), _s("Roupas", "reducible", "200")
    rent = _s("Aluguel", "fixed", "2000", scheduled="2000")
    cut = apply_cut([bars, food, clothes, rent], Decimal("1000"))
    assert cut is not None

    assert bars.cut_amount == Decimal("100.00")  # its average goes to zero, its scheduled 40 stays
    assert bars.suggested_amount == Decimal("40.00")
    assert (food.cut_amount, clothes.cut_amount) == (Decimal("300.00"), Decimal("100.00"))
    assert cut.reached == Decimal("500.00") and cut.short == Decimal("500.00")
    assert [c.category_name for c in cut.commitments] == ["Bares"]  # never the fixed rent
    assert cut.commitments[0].amount == Decimal("40")


def test_cents_add_up_and_existing_budgets_and_untyped_are_left_alone():
    parts = [_s(f"C{i}", "cuttable", "33.33") for i in range(3)]
    budgeted = _s("Já orçada", "cuttable", "500", existing=True)
    untyped = _s("Outros", None, "500")
    cut = apply_cut([*parts, budgeted, untyped], Decimal("50"))
    assert cut is not None

    assert sum(p.cut_amount for p in parts) == Decimal("50.00") == cut.reached
    assert budgeted.cut_amount == untyped.cut_amount == 0
    assert apply_cut(parts, None) is None and apply_cut(parts, Decimal("0")) is None


async def _world(session: AsyncSession, test_user, test_workspace):
    account = Account(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, name="Corrente", type="checking",
        balance=Decimal("0"), currency="BRL",
    )
    cats = {
        key: Category(id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, name=name,
                      icon="x", color="#000000", spending_type=kind)
        for key, name, kind in (
            ("rent", "Aluguel", "fixed"), ("games", "Jogos", "cuttable"), ("food", "Delivery", "reducible"),
            ("gym", "Academia", "cuttable"),
        )
    }
    session.add_all([account, *cats.values()])
    await session.flush()
    gym = RecurringTransaction(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, account_id=account.id,
        category_id=cats["gym"].id, description="ACADEMIA", amount=Decimal("120"), currency="BRL", type="debit",
        frequency="monthly", day_of_month=5, start_date=date(2025, 1, 5), is_active=True,
        next_occurrence=date(2025, 6, 5),
    )
    session.add(gym)

    def row(category, amount, day):
        return Transaction(
            id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, account_id=account.id,
            category_id=cats[category].id, description=category.upper(), amount=Decimal(amount), currency="BRL",
            date=day, type="debit", source="manual", status="posted", created_at=datetime.now(timezone.utc),
        )

    for m in (3, 4, 5):
        session.add_all([
            row("rent", "2000", date(2025, m, 5)), row("games", "90", date(2025, m, 10)),
            row("food", "600", date(2025, m, 12)),
        ])
    await session.commit()
    return cats


@pytest.mark.asyncio
async def test_suggestions_with_a_cut(session: AsyncSession, test_user, test_workspace):
    cats = await _world(session, test_user, test_workspace)
    response = await get_budget_suggestions(session, test_workspace.id, test_user.id, TARGET, 3, Decimal("250"))
    by_id = {s.category_id: s for s in response.suggestions}
    assert response.cut is not None

    assert by_id[cats["rent"].id].spending_type == "fixed"
    assert by_id[cats["rent"].id].suggested_amount == Decimal("2000.00")
    assert by_id[cats["games"].id].cut_amount == Decimal("90.00")
    assert by_id[cats["food"].id].cut_amount == Decimal("160.00")
    assert by_id[cats["food"].id].suggested_amount == Decimal("440.00")
    assert by_id[cats["gym"].id].suggested_amount == Decimal("120.00")  # scheduled, not cut
    assert response.cut.reached == Decimal("250.00") and response.cut.short == 0

    # Without a cut nothing changes.
    plain = await get_budget_suggestions(session, test_workspace.id, test_user.id, TARGET, 3)
    assert plain.cut is None
    assert {s.category_id: s.suggested_amount for s in plain.suggestions}[cats["food"].id] == Decimal("600.00")


@pytest.mark.asyncio
async def test_a_category_with_a_budget_keeps_it(session: AsyncSession, test_user, test_workspace):
    cats = await _world(session, test_user, test_workspace)
    session.add(Budget(
        user_id=test_user.id, workspace_id=test_workspace.id, category_id=cats["games"].id, amount=Decimal("50"),
        month=TARGET, currency="BRL", amount_primary=Decimal("50"),
    ))
    await session.commit()
    response = await get_budget_suggestions(session, test_workspace.id, test_user.id, TARGET, 3, Decimal("1000"))
    by_id = {s.category_id: s for s in response.suggestions}
    assert response.cut is not None
    assert by_id[cats["games"].id].cut_amount == 0
    assert by_id[cats["food"].id].cut_amount == Decimal("300.00")
    assert response.cut.short == Decimal("700.00")
    assert [c.category_name for c in response.cut.commitments] == ["Academia"]


@pytest.mark.asyncio
async def test_cut_through_the_api(client: AsyncClient, auth_headers, session, test_user, test_workspace):
    await _world(session, test_user, test_workspace)
    response = await client.get(
        "/api/budgets/suggestions", headers=auth_headers, params={"month": "2025-06-01", "months": 3, "cut": "100"}
    )
    assert response.status_code == 200
    assert response.json()["cut"]["reached"] == "100.00"
    bad = await client.get("/api/budgets/suggestions", headers=auth_headers, params={"cut": "0"})
    assert bad.status_code == 422
