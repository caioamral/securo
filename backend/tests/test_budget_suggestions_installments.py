"""Budget suggestions count installments from what is scheduled (ADR 0102).

The average over the last months leaves the installments out; the ones that
fall due in the month come from the purchases' own schedule, on the card.
"""
import uuid
from datetime import date, datetime, timezone
from decimal import Decimal

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction
from app.services.budget_service import get_budget_suggestions

TARGET = date(2025, 6, 1)


async def _account(session: AsyncSession, test_user, name: str, kind: str) -> Account:
    account = Account(
        id=uuid.uuid4(), user_id=test_user.id, name=name, type=kind, balance=Decimal("0"), currency="BRL"
    )
    session.add(account)
    await session.commit()
    return account


def _row(test_user, account, category, amount, day, description, number=None, total=None):
    return Transaction(
        id=uuid.uuid4(),
        user_id=test_user.id,
        account_id=account.id,
        category_id=category.id,
        description=description,
        amount=Decimal(str(amount)),
        currency="BRL",
        date=day,
        type="debit",
        source="manual",
        installment_number=number,
        total_installments=total,
        created_at=datetime.now(timezone.utc),
    )


async def _suggest(session, test_user, test_workspace):
    return await get_budget_suggestions(session, test_workspace.id, test_user.id, TARGET, 3)


def _of(response, category):
    return next(s for s in response.suggestions if s.category_id == category.id)


@pytest.mark.asyncio
async def test_an_installment_due_in_the_month_is_added_to_the_average_of_the_rest(
    session: AsyncSession, test_user, test_workspace, test_categories
):
    card = await _account(session, test_user, "Card", "credit_card")
    home = test_categories[0]
    session.add_all([
        # A sofa in 6x: 1 and 2 charged, 3 falls due in June.
        _row(test_user, card, home, 250, date(2025, 4, 10), "SOFA STORE 01/06", 1, 6),
        _row(test_user, card, home, 250, date(2025, 5, 10), "SOFA STORE 02/06", 2, 6),
        # The usual spending: 120 in two of the three months.
        _row(test_user, card, home, 60, date(2025, 3, 5), "HARDWARE"),
        _row(test_user, card, home, 60, date(2025, 5, 20), "HARDWARE"),
    ])
    await session.commit()

    suggestion = _of(await _suggest(session, test_user, test_workspace), home)

    assert suggestion.installments_amount == Decimal("250.00")
    assert suggestion.installments_card_amount == Decimal("250.00")
    assert suggestion.installments_count == 1
    assert suggestion.variable_amount == Decimal("40.00")  # 120 over 3 months, not 620
    assert suggestion.suggested_amount == Decimal("290.00")
    assert suggestion.has_installment_history is True


@pytest.mark.asyncio
async def test_an_installment_that_has_ended_leaves_the_average(
    session: AsyncSession, test_user, test_workspace, test_categories
):
    card = await _account(session, test_user, "Card", "credit_card")
    gadgets = test_categories[1]
    session.add_all([
        # A phone in 2x, both paid before June.
        _row(test_user, card, gadgets, 300, date(2025, 4, 10), "PHONE 01/02", 1, 2),
        _row(test_user, card, gadgets, 300, date(2025, 5, 10), "PHONE 02/02", 2, 2),
        _row(test_user, card, gadgets, 90, date(2025, 5, 12), "CABLE"),
    ])
    await session.commit()

    suggestion = _of(await _suggest(session, test_user, test_workspace), gadgets)

    assert suggestion.installments_amount == Decimal("0.00")
    assert suggestion.installments_card_amount == Decimal("0.00")
    assert suggestion.variable_amount == Decimal("30.00")  # 90 over 3 months
    assert suggestion.suggested_amount == Decimal("30.00")


@pytest.mark.asyncio
async def test_an_installment_alone_makes_a_suggestion_and_one_off_a_checking_account_is_not_card(
    session: AsyncSession, test_user, test_workspace, test_categories
):
    checking = await _account(session, test_user, "Checking", "checking")
    school = test_categories[2]
    session.add_all([
        _row(test_user, checking, school, 400, date(2025, 5, 5), "COURSE 01/04", 1, 4),
    ])
    await session.commit()

    suggestion = _of(await _suggest(session, test_user, test_workspace), school)

    assert suggestion.variable_amount == Decimal("0.00")
    assert suggestion.installments_amount == Decimal("400.00")
    assert suggestion.installments_card_amount == Decimal("0.00")  # paid from an account
    assert suggestion.suggested_amount == Decimal("400.00")


@pytest.mark.asyncio
async def test_a_category_without_installments_keeps_the_plain_average(
    session: AsyncSession, test_user, test_workspace, test_categories
):
    checking = await _account(session, test_user, "Checking", "checking")
    food = test_categories[0]
    session.add_all([_row(test_user, checking, food, 300, date(2025, 5, 8), "MARKET")])
    await session.commit()

    suggestion = _of(await _suggest(session, test_user, test_workspace), food)

    assert suggestion.suggested_amount == Decimal("100.00")
    assert suggestion.installments_amount == Decimal("0.00")
    assert suggestion.has_installment_history is False
