"""Budget suggestions count card subscriptions once (ADR 0108).

The transactions a subscription was detected from leave the average and its
monthly price is added, and only what nothing else already claimed.
"""
import random
import uuid
from datetime import date, datetime, timezone
from decimal import Decimal

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.recurring_transaction import RecurringTransaction
from app.models.transaction import Transaction
from app.services.budget_service import get_budget_suggestions

# The window is the three closed months before TARGET. The clock is frozen: a
# subscription counts as running for 45 days after its last charge, so a test
# built on the real date broke on the 21st of any month after a 30-day month.
TODAY = date(2026, 12, 15)
TARGET = TODAY.replace(day=1)


@pytest.fixture(autouse=True)
def _frozen_today(monkeypatch):
    monkeypatch.setattr("app.services.budget_service.app_today", lambda: TODAY)
    monkeypatch.setattr("app.services.card_recurring_service.app_today", lambda: TODAY)


def _back(months: int, day: int = 5) -> date:
    year, month = TARGET.year, TARGET.month - months
    while month < 1:
        year, month = year - 1, month + 12
    return date(year, month, day)


async def _card(session: AsyncSession, test_user, name: str = "Card") -> Account:
    account = Account(
        id=uuid.uuid4(), user_id=test_user.id, name=name, type="credit_card", balance=Decimal("0"), currency="BRL"
    )
    session.add(account)
    await session.commit()
    return account


def _row(test_user, account, category, amount, day, description="NETFLIX.COM", recurring=None):
    return Transaction(
        id=uuid.uuid4(), user_id=test_user.id, account_id=account.id, category_id=category.id,
        description=description, amount=Decimal(str(amount)), amount_primary=Decimal(str(amount)),
        currency="BRL", date=day, effective_date=day, type="debit", source="sync", status="posted",
        recurring_transaction_id=recurring.id if recurring else None, created_at=datetime.now(timezone.utc),
    )


def _netflix(test_user, card, category, recurring=None, months=range(1, 5), amount="44.90"):
    return [_row(test_user, card, category, amount, _back(m), recurring=recurring) for m in months]


async def _suggest(session, test_user, test_workspace):
    return await get_budget_suggestions(session, test_workspace.id, test_user.id, TARGET, 3)


def _of(response, category):
    return next(s for s in response.suggestions if s.category_id == category.id)


@pytest.mark.asyncio
async def test_a_card_subscription_is_counted_once_at_its_price(
    session: AsyncSession, test_user, test_workspace, test_categories
):
    card = await _card(session, test_user)
    fun = test_categories[0]
    session.add_all([*_netflix(test_user, card, fun), _row(test_user, card, fun, 90, _back(2, 20), "CINEMA")])
    await session.commit()

    suggestion = _of(await _suggest(session, test_user, test_workspace), fun)

    assert suggestion.subscriptions_amount == Decimal("44.90")
    assert suggestion.subscriptions_count == 1
    assert suggestion.has_subscription_history is True
    assert suggestion.variable_amount == Decimal("30.00")  # only the 90 of cinema, over 3 months
    assert suggestion.suggested_amount == Decimal("74.90")  # not 44.90 + (134.70 + 90) / 3


@pytest.mark.asyncio
async def test_a_new_subscription_does_not_wait_for_the_average(
    session: AsyncSession, test_user, test_workspace, test_categories
):
    """Billed for the first time recently, it weighs its full price, not a third."""
    card = await _card(session, test_user)
    fun = test_categories[0]
    session.add_all(_netflix(test_user, card, fun, months=range(1, 5)))
    await session.commit()

    suggestion = _of(await _suggest(session, test_user, test_workspace), fun)

    assert suggestion.suggested_amount == Decimal("44.90")


@pytest.mark.asyncio
async def test_a_habit_stays_in_the_average(
    session: AsyncSession, test_user, test_workspace, test_categories
):
    """Frequent purchases of different amounts are not a subscription."""
    card = await _card(session, test_user)
    food = test_categories[0]
    rng = random.Random(7)
    rows = [
        _row(test_user, card, food, f"{rng.uniform(10, 60):.2f}", _back(m, d), "PADARIA DO ZE")
        for m in (1, 2, 3) for d in (3, 9, 15, 22)
    ]
    session.add_all(rows)
    await session.commit()
    spent = sum((Decimal(str(r.amount)) for r in rows), Decimal("0"))

    suggestion = _of(await _suggest(session, test_user, test_workspace), food)

    assert suggestion.subscriptions_amount == Decimal("0")
    assert suggestion.variable_amount == (spent / 3).quantize(Decimal("0.01"))


@pytest.mark.asyncio
async def test_a_subscription_a_registered_schedule_stands_for_is_not_counted_twice(
    session: AsyncSession, test_user, test_workspace, test_categories
):
    """Linked to a registered recurring transaction, it counts once, as a schedule."""
    card = await _card(session, test_user)
    fun = test_categories[0]
    schedule = RecurringTransaction(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, account_id=card.id,
        category_id=fun.id, description="NETFLIX.COM", amount=Decimal("44.90"), currency="BRL", type="debit",
        frequency="monthly", day_of_month=5, start_date=_back(6), is_active=True, next_occurrence=_back(6),
    )
    session.add(schedule)
    await session.flush()
    session.add_all(_netflix(test_user, card, fun, recurring=schedule))
    await session.commit()

    suggestion = _of(await _suggest(session, test_user, test_workspace), fun)

    assert suggestion.recurring_amount == Decimal("44.90")
    assert suggestion.subscriptions_amount == Decimal("0")
    assert suggestion.suggested_amount == Decimal("44.90")  # once, not twice


@pytest.mark.asyncio
async def test_a_schedule_for_the_same_brand_keeps_the_subscription_out_even_unlinked(
    session: AsyncSession, test_user, test_workspace, test_categories
):
    """The charges are not linked and their amount is far from the schedule's:
    the subscription still adds nothing, and what it was read from stays."""
    card = await _card(session, test_user)
    fun = test_categories[0]
    session.add(RecurringTransaction(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, account_id=card.id,
        category_id=fun.id, description="NETFLIX ENTRETENIMENTO", amount=Decimal("200.00"), currency="BRL",
        type="debit", frequency="monthly", day_of_month=5, start_date=_back(6), is_active=True,
        next_occurrence=_back(6),
    ))
    session.add_all(_netflix(test_user, card, fun))
    await session.commit()

    suggestion = _of(await _suggest(session, test_user, test_workspace), fun)

    assert suggestion.subscriptions_amount == Decimal("0")
    assert suggestion.variable_amount == (Decimal("44.90") * 3 / 3).quantize(Decimal("0.01"))
    assert suggestion.suggested_amount == Decimal("244.90")  # 200 scheduled + the average of what stayed


@pytest.mark.asyncio
async def test_installments_and_subscriptions_leave_the_average_once_each(
    session: AsyncSession, test_user, test_workspace, test_categories
):
    card = await _card(session, test_user)
    fun = test_categories[0]
    installments = [
        Transaction(
            id=uuid.uuid4(), user_id=test_user.id, account_id=card.id, category_id=fun.id,
            description=f"LOJA X {n}/6", amount=Decimal("100.00"), amount_primary=Decimal("100.00"),
            currency="BRL", date=_back(m, 9), effective_date=_back(m, 9), type="debit", source="sync",
            status="posted", installment_number=n, total_installments=6, created_at=datetime.now(timezone.utc),
        )
        for n, m in ((1, 3), (2, 2), (3, 1))
    ]
    session.add_all([*installments, *_netflix(test_user, card, fun)])
    await session.commit()

    suggestion = _of(await _suggest(session, test_user, test_workspace), fun)

    # The three paid installments leave the average, the three remaining are due
    # on the next months, the subscription is counted once.
    assert suggestion.subscriptions_amount == Decimal("44.90")
    assert suggestion.variable_amount == Decimal("0.00")
    assert suggestion.suggested_amount == suggestion.installments_amount + Decimal("44.90")


@pytest.mark.asyncio
async def test_a_category_less_subscription_changes_nothing(
    session: AsyncSession, test_user, test_workspace, test_categories
):
    card = await _card(session, test_user)
    fun = test_categories[0]
    session.add_all([
        *[
            Transaction(
                id=uuid.uuid4(), user_id=test_user.id, account_id=card.id, category_id=None,
                description="NETFLIX.COM", amount=Decimal("44.90"), amount_primary=Decimal("44.90"),
                currency="BRL", date=_back(m), effective_date=_back(m), type="debit", source="sync",
                status="posted", created_at=datetime.now(timezone.utc),
            )
            for m in range(1, 5)
        ],
        _row(test_user, card, fun, 60, _back(1, 20), "LIVRARIA"),
    ])
    await session.commit()

    response = await _suggest(session, test_user, test_workspace)

    assert [s.category_id for s in response.suggestions] == [fun.id]
    assert _of(response, fun).subscriptions_amount == Decimal("0")
    assert _of(response, fun).variable_amount == Decimal("20.00")


@pytest.mark.asyncio
async def test_charges_linked_to_a_schedule_with_another_name_are_not_counted_twice(
    session: AsyncSession, test_user, test_workspace, test_categories
):
    """The schedule is called something else, so no brand matches: the link alone
    tells that its payments are already out of the average."""
    card = await _card(session, test_user)
    fun = test_categories[0]
    schedule = RecurringTransaction(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, account_id=card.id,
        category_id=fun.id, description="Streaming da casa", amount=Decimal("44.90"), currency="BRL",
        type="debit", frequency="monthly", day_of_month=5, start_date=_back(6), is_active=True,
        next_occurrence=_back(6),
    )
    session.add(schedule)
    await session.flush()
    session.add_all(_netflix(test_user, card, fun, recurring=schedule))
    await session.commit()

    suggestion = _of(await _suggest(session, test_user, test_workspace), fun)

    assert suggestion.recurring_amount == Decimal("44.90")
    assert suggestion.subscriptions_amount == Decimal("0")
    assert suggestion.suggested_amount == Decimal("44.90")
