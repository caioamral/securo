"""MCP proposals: link a recurring bill, budget scope, next card bill, close the month."""
import uuid
from datetime import date, timedelta
from decimal import Decimal

import pytest
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

import mcp_server.tools  # noqa: F401
from app.core.app_clock import app_today
from app.models.account import Account
from app.models.budget import Budget
from app.models.category import Category
from app.models.month_close import MonthClose
from app.models.recurring_transaction import RecurringTransaction
from app.models.transaction import Transaction
from app.services.credit_card_service import compute_effective_date
from mcp_server.auth import CallContext
from mcp_server.registry import REGISTRY

pytestmark = pytest.mark.asyncio

NAMES = [
    "propose_link_recurring_transaction",
    "propose_unlink_recurring_transaction",
    "propose_move_to_next_bill",
    "propose_close_month",
]


@pytest_asyncio.fixture
async def ctx(test_user, test_workspace) -> CallContext:
    return CallContext(user_id=test_user.id, workspace_id=test_workspace.id, conversation_id=uuid.uuid4())


@pytest_asyncio.fixture
async def external(test_user, test_workspace) -> CallContext:
    return CallContext(user_id=test_user.id, workspace_id=test_workspace.id, external=True, role="owner")


@pytest_asyncio.fixture
async def checking(session: AsyncSession, test_user, test_workspace) -> Account:
    account = Account(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id,
        name="Conta", type="checking", balance=Decimal("0"), currency="BRL",
    )
    session.add(account)
    await session.commit()
    return account


@pytest_asyncio.fixture
async def food(session: AsyncSession, test_user, test_workspace) -> Category:
    category = Category(id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, name="Mercado")
    session.add(category)
    await session.commit()
    return category


def _budget(user, workspace, category, amount, month, *, recurring):
    return Budget(
        id=uuid.uuid4(), user_id=user.id, workspace_id=workspace.id, category_id=category.id,
        amount=Decimal(amount), currency="BRL", month=month, is_recurring=recurring,
    )


def test_proposals_are_registered_as_proposals():
    for name in NAMES:
        assert REGISTRY[name].is_proposal, name
        assert "propose" in REGISTRY[name].tags


async def test_link_and_unlink_a_recurring_bill(session, ctx, external, test_user, test_workspace, checking):
    bill = RecurringTransaction(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, account_id=checking.id,
        description="Academia", amount=Decimal("100.00"), currency="BRL", type="debit",
        frequency="monthly", day_of_month=5, start_date=date(2026, 1, 5),
        next_occurrence=date(2026, 10, 5), is_active=True,
    )
    tx = Transaction(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, account_id=checking.id,
        description="PAG ACADEMIA", amount=Decimal("100.00"), currency="BRL", date=date(2026, 10, 6),
        type="debit", source="manual",
    )
    session.add_all([bill, tx])
    await session.commit()
    link = REGISTRY["propose_link_recurring_transaction"].handler
    args = dict(recurring_id=str(bill.id), transaction_id=str(tx.id), occurrence_date="2026-10-05")

    preview = await link(session=session, ctx=ctx, **args)
    assert preview["kind"] == "link_recurring_transaction" and "applied" not in preview
    await session.refresh(tx)
    assert tx.recurring_transaction_id is None

    applied = await link(session=session, ctx=external, apply=True, **args)
    assert applied["applied"] is True
    await session.refresh(tx)
    assert tx.recurring_transaction_id == bill.id
    listed = await REGISTRY["list_transactions"].handler(session=session, ctx=ctx)
    assert next(r for r in listed["items"] if r["id"] == str(tx.id))["recurring_transaction_id"] == str(bill.id)

    again = await link(session=session, ctx=ctx, **args)
    assert "error" in again

    unlink = REGISTRY["propose_unlink_recurring_transaction"].handler
    assert (await unlink(session=session, ctx=ctx, transaction_id=str(tx.id)))["kind"] == "unlink_recurring_transaction"
    assert (await unlink(session=session, ctx=external, transaction_id=str(tx.id), apply=True))["applied"] is True
    await session.refresh(tx)
    assert tx.recurring_transaction_id is None
    assert "error" in await unlink(session=session, ctx=ctx, transaction_id=str(tx.id))


async def test_budget_change_for_this_month_only_leaves_the_series_running(
    session, ctx, external, test_user, test_workspace, food
):
    series = _budget(test_user, test_workspace, food, "800.00", date(2026, 1, 1), recurring=True)
    session.add(series)
    await session.commit()
    handler = REGISTRY["propose_update_budget"].handler

    missing = await handler(session=session, ctx=ctx, budget_id=str(series.id), amount=1200, scope="this_month_only")
    assert "month is required" in missing["error"]
    before = await handler(session=session, ctx=ctx, budget_id=str(series.id), amount=1200, scope="this_month_only", month="2025-12-01")
    assert "before the budget starts" in before["error"]

    preview = await handler(
        session=session, ctx=ctx, budget_id=str(series.id), amount=1200, scope="this_month_only", month="2026-10-15"
    )
    assert preview["changes"]["scope"] == "this_month_only"
    assert preview["changes"]["month"] == "2026-10-01"
    assert preview["changes"]["override_id"] is None

    applied = await handler(
        session=session, ctx=external, apply=True, budget_id=str(series.id), amount=1200,
        scope="this_month_only", month="2026-10-15",
    )
    assert applied["applied"] is True
    rows = (await session.execute(select(Budget).where(Budget.category_id == food.id))).scalars().all()
    by_recurring = {r.is_recurring: r for r in rows}
    assert by_recurring[True].amount == Decimal("800.00")
    assert by_recurring[False].amount == Decimal("1200.00") and by_recurring[False].month == date(2026, 10, 1)

    # Asked again, the one-off is edited rather than duplicated.
    again = await handler(
        session=session, ctx=external, apply=True, budget_id=str(series.id), amount=1500,
        scope="this_month_only", month="2026-10-01",
    )
    assert again["applied"] is True
    rows = (await session.execute(select(Budget).where(Budget.category_id == food.id))).scalars().all()
    assert len(rows) == 2


async def test_budget_change_from_a_month_on_keeps_earlier_months(
    session, external, test_user, test_workspace, food
):
    series = _budget(test_user, test_workspace, food, "800.00", date(2026, 1, 1), recurring=True)
    session.add(series)
    await session.commit()
    result = await REGISTRY["propose_update_budget"].handler(
        session=session, ctx=external, apply=True, budget_id=str(series.id), amount=1000,
        scope="from_month_on", month="2026-06-01",
    )
    assert result["applied"] is True
    rows = {
        r.month: r.amount
        for r in (await session.execute(select(Budget).where(Budget.category_id == food.id))).scalars()
    }
    assert rows == {date(2026, 1, 1): Decimal("800.00"), date(2026, 6, 1): Decimal("1000.00")}


async def test_budget_scope_default_is_unchanged(session, ctx, test_user, test_workspace, food):
    series = _budget(test_user, test_workspace, food, "800.00", date(2026, 1, 1), recurring=True)
    session.add(series)
    await session.commit()
    preview = await REGISTRY["propose_update_budget"].handler(
        session=session, ctx=ctx, budget_id=str(series.id), amount=900
    )
    assert preview["changes"] == {"amount": 900.0, "currency": preview["changes"]["currency"]}
    bad = await REGISTRY["propose_update_budget"].handler(
        session=session, ctx=ctx, budget_id=str(series.id), amount=900, scope="x"
    )
    assert "error" in bad


async def test_move_to_next_bill_previews_then_moves(session, ctx, external, test_user, test_workspace):
    card = Account(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, name="Cartão",
        type="credit_card", balance=Decimal("0"), currency="BRL", statement_close_day=3, payment_due_day=10,
    )
    session.add(card)
    purchases = []
    for description, day in (("CORTE", date(2026, 10, 31)), ("DEPOIS", date(2026, 11, 1))):
        tx = Transaction(
            id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, account_id=card.id,
            description=description, amount=Decimal("20.00"), currency="BRL", date=day,
            type="debit", source="manual", effective_date=compute_effective_date(day, 3, 10),
        )
        purchases.append(tx)
    session.add_all(purchases)
    await session.commit()
    handler = REGISTRY["propose_move_to_next_bill"].handler

    preview = await handler(session=session, ctx=ctx, transaction_id=str(purchases[0].id))
    assert preview["purchases_moved"] == 2 and preview["to_bill_due_date"] == "2026-12-10"
    await session.refresh(purchases[0])
    assert purchases[0].effective_bill_date is None

    applied = await handler(session=session, ctx=external, apply=True, transaction_id=str(purchases[0].id))
    assert applied["applied"] is True and applied["purchases_moved"] == 2
    await session.refresh(purchases[0])
    assert purchases[0].effective_bill_date == date(2026, 12, 10)

    assert "error" in await handler(session=session, ctx=ctx, transaction_id=str(uuid.uuid4()))


async def test_close_month_previews_the_budget_changes_then_closes(
    session, ctx, external, test_user, test_workspace, food
):
    month = (app_today().replace(day=1) - timedelta(days=40)).replace(day=1)
    session.add(_budget(test_user, test_workspace, food, "1000.00", month, recurring=True))
    await session.commit()
    handler = REGISTRY["propose_close_month"].handler
    budgets = [{"category_id": str(food.id), "amount": 1200}]

    preview = await handler(session=session, ctx=ctx, month=month.isoformat(), budgets=budgets)
    assert preview["kind"] == "close_month" and preview["already_closed"] is False
    [change] = preview["budget_changes"]
    assert (change["category_name"], change["current_amount"], change["new_amount"]) == ("Mercado", 1000.0, 1200.0)
    assert (await session.execute(select(MonthClose))).first() is None

    applied = await handler(session=session, ctx=external, apply=True, month=month.isoformat(), budgets=budgets)
    assert applied["applied"] is True
    assert (await session.execute(select(MonthClose))).first() is not None
    next_month = (month + timedelta(days=32)).replace(day=1)
    override = await session.scalar(
        select(Budget).where(Budget.category_id == food.id, Budget.month == next_month, Budget.is_recurring.is_(False))
    )
    assert override is not None and override.amount == Decimal("1200.00")

    again = await handler(session=session, ctx=ctx, month=month.isoformat())
    assert again["already_closed"] is True and again["budget_changes"] == []


async def test_close_month_takes_each_side_of_a_category_with_separate_directions(
    session, ctx, external, test_user, test_workspace
):
    month = (app_today().replace(day=1) - timedelta(days=40)).replace(day=1)
    shay = Category(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, name="Shay", separate_directions=True
    )
    session.add(shay)
    for amount, direction in (("900.00", "outflow"), ("600.00", "inflow")):
        budget = _budget(test_user, test_workspace, shay, amount, month, recurring=True)
        budget.direction = direction
        session.add(budget)
    await session.commit()
    handler = REGISTRY["propose_close_month"].handler

    read = await REGISTRY["get_month_close"].handler(session=session, ctx=ctx, month=month.isoformat())
    assert {(row["category_name"], row["direction"]) for row in read["budgets"]} == {
        ("Shay", "outflow"), ("Shay", "inflow")
    }

    budgets = [{"category_id": str(shay.id), "direction": "outflow", "amount": 700}]
    preview = await handler(session=session, ctx=ctx, month=month.isoformat(), budgets=budgets)
    [change] = preview["budget_changes"]
    assert (change["direction"], change["current_amount"], change["new_amount"]) == ("outflow", 900.0, 700.0)

    applied = await handler(session=session, ctx=external, apply=True, month=month.isoformat(), budgets=budgets)
    assert applied["applied"] is True
    next_month = (month + timedelta(days=32)).replace(day=1)
    overrides = (await session.execute(
        select(Budget.direction, Budget.amount).where(Budget.category_id == shay.id, Budget.month == next_month)
    )).all()
    assert overrides == [("outflow", Decimal("700.00"))]

    # Without a side, a two-sided category is refused and nothing is written.
    refused = await handler(
        session=session, ctx=external, apply=True, month=month.isoformat(),
        budgets=[{"category_id": str(shay.id), "amount": 500}],
    )
    assert "error" in refused
    assert (await session.execute(
        select(Budget).where(Budget.category_id == shay.id, Budget.direction == "auto")
    )).first() is None


async def test_close_month_refuses_a_month_not_over(session, ctx):
    result = await REGISTRY["propose_close_month"].handler(session=session, ctx=ctx, month=app_today().isoformat())
    assert "error" in result
    bad = await REGISTRY["propose_close_month"].handler(
        session=session, ctx=ctx, month="2026-01-01", budgets=[{"category_id": "nope", "amount": 1}]
    )
    assert "error" in bad
