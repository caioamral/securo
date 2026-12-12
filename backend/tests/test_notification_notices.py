"""The notices of ADR 0111: a bill coming due, a large expense, a month to
close, and next month without a budget."""
import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.app_clock import app_today
from app.models.account import Account
from app.models.budget import Budget
from app.models.month_close import MonthClose
from app.models.notification import Notification
from app.models.recurring_transaction import RecurringTransaction
from app.models.transaction import Transaction
from app.models.user import User
from app.models.workspace import Workspace
from app.schemas.card_bills import CardBillCard, CardBillsResponse, CardBillSummary
from app.services import card_bill_report_service, notification_service
from app.services.loan_schedule import add_months

pytestmark = pytest.mark.asyncio


async def _open(session: AsyncSession, kind: str, user_id: uuid.UUID | None = None) -> list[Notification]:
    query = select(Notification).where(Notification.resolved_at.is_(None), Notification.kind == kind)
    if user_id is not None:
        query = query.where(Notification.user_id == user_id)
    return list((await session.execute(query.execution_options(populate_existing=True))).scalars())


async def _evaluate(session: AsyncSession, workspace: Workspace) -> None:
    await notification_service.evaluate_workspace(session, workspace.id)


def _recurring(user: User, workspace: Workspace, account: Account, due: date, **extra) -> RecurringTransaction:
    values = {
        "user_id": user.id, "workspace_id": workspace.id, "account_id": account.id, "description": "Aluguel",
        "amount": Decimal("2500"), "currency": "BRL", "type": "debit", "frequency": "monthly",
        "start_date": due, "next_occurrence": due, "is_active": True, "auto_generate": True,
        "weekend_adjustment": "none",
    }
    return RecurringTransaction(**{**values, **extra})


# --- Bills coming due -------------------------------------------------------


async def test_a_bill_due_in_the_next_days_is_told_once_and_ends_when_it_moves_on(
    session: AsyncSession, test_user: User, test_workspace: Workspace, test_account: Account
):
    bill = _recurring(test_user, test_workspace, test_account, app_today() + timedelta(days=2))
    session.add(bill)
    await session.commit()
    await _evaluate(session, test_workspace)
    [row] = await _open(session, "bill_due", test_user.id)
    assert row.data == {
        "source": "recurring", "recurring_id": str(bill.id), "name": "Aluguel",
        "date": (app_today() + timedelta(days=2)).isoformat(), "amount": "2500.00", "currency": "BRL",
    }
    told_at = row.notified_at
    await _evaluate(session, test_workspace)
    [again] = await _open(session, "bill_due", test_user.id)
    assert again.notified_at == told_at

    # Generated: the next one is a month away.
    bill.next_occurrence = add_months(bill.next_occurrence, 1)
    await session.commit()
    await _evaluate(session, test_workspace)
    assert await _open(session, "bill_due") == []


@pytest.mark.parametrize(
    "days,extra",
    [
        (5, {}),
        (-1, {}),
        (1, {"type": "credit"}),
        (1, {"is_active": False}),
    ],
)
async def test_bills_far_off_past_or_not_outflows_are_not_told(
    session: AsyncSession, test_user: User, test_workspace: Workspace, test_account: Account, days, extra
):
    session.add(_recurring(test_user, test_workspace, test_account, app_today() + timedelta(days=days), **extra))
    await session.commit()
    await _evaluate(session, test_workspace)
    assert await _open(session, "bill_due") == []


async def test_a_recurring_charge_on_a_card_waits_for_the_card_bill(
    session: AsyncSession, test_user: User, test_workspace: Workspace, monkeypatch
):
    card = Account(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, name="Nubank",
        type="credit_card", balance=Decimal("0"), currency="BRL",
    )
    session.add(card)
    session.add(_recurring(test_user, test_workspace, card, app_today() + timedelta(days=1), description="Netflix"))
    await session.commit()
    due = app_today() + timedelta(days=3)

    async def bills(session, workspace_id, account_id=None, due_date=None, reference_date=None):
        summary = CardBillSummary(
            due_date=due, close_date=due - timedelta(days=7), status="closed",
            charged_total=Decimal("1800"), upcoming_total=Decimal("0"), projected_total=Decimal("1800"),
        )
        return CardBillsResponse(
            workspace_id=workspace_id, currency="BRL", unconverted_currencies=[],
            cards=[CardBillCard(account_id=card.id, name="Nubank", currency="BRL", assumed_cycle=False, bills=[summary])],
        )

    monkeypatch.setattr(card_bill_report_service, "build_card_bills", bills)
    await _evaluate(session, test_workspace)
    [row] = await _open(session, "bill_due", test_user.id)
    assert row.data["source"] == "card" and row.data["account_id"] == str(card.id)
    assert row.data["amount"] == "1800.00" and row.data["date"] == due.isoformat()


# --- Large expenses ---------------------------------------------------------


def _expense(user: User, workspace: Workspace, account: Account, amount: str, day: date, **extra) -> Transaction:
    values = {
        "id": uuid.uuid4(), "user_id": user.id, "workspace_id": workspace.id, "account_id": account.id,
        "description": "Mercado", "amount": Decimal(amount), "amount_primary": Decimal(amount), "currency": "BRL",
        "date": day, "effective_date": day, "type": "debit", "source": "manual", "status": "posted",
        "created_at": datetime.now(timezone.utc) - timedelta(days=20),
    }
    return Transaction(**{**values, **extra})


async def _history(session: AsyncSession, user: User, workspace: Workspace, account: Account, count: int = 30) -> None:
    for n in range(count):
        session.add(_expense(user, workspace, account, str(40 + n), app_today() - timedelta(days=5 + n)))
    await session.commit()


async def test_a_large_expense_just_arrived_is_told_once_to_who_sees_it(
    session: AsyncSession, test_user: User, test_workspace: Workspace, test_account: Account, viewer_auth_headers
):
    await _history(session, test_user, test_workspace, test_account)
    big = _expense(
        test_user, test_workspace, test_account, "3200", app_today(), description="Loja",
        created_at=datetime.now(timezone.utc),
    )
    session.add(big)
    await session.commit()
    await _evaluate(session, test_workspace)
    rows = await _open(session, "large_transaction")
    # A viewer sees the money too.
    assert len(rows) == 2
    mine = next(row for row in rows if row.user_id == test_user.id)
    assert mine.data == {
        "transaction_id": str(big.id), "name": "Loja", "date": app_today().isoformat(),
        "amount": "3200.00", "currency": "BRL",
    }
    await _evaluate(session, test_workspace)
    assert len(await _open(session, "large_transaction")) == 2


async def test_what_is_not_a_large_expense_just_arrived_is_not_told(
    session: AsyncSession, test_user: User, test_workspace: Workspace, test_account: Account
):
    await _history(session, test_user, test_workspace, test_account)
    now = datetime.now(timezone.utc)
    session.add_all(
        [
            # An old statement imported today.
            _expense(test_user, test_workspace, test_account, "3200", app_today() - timedelta(days=30), created_at=now),
            # Money in.
            _expense(test_user, test_workspace, test_account, "3200", app_today(), type="credit", created_at=now),
            # A transfer between accounts.
            _expense(test_user, test_workspace, test_account, "3200", app_today(), transfer_pair_id=uuid.uuid4(), created_at=now),
            # Ordinary.
            _expense(test_user, test_workspace, test_account, "45", app_today(), created_at=now),
        ]
    )
    await session.commit()
    await _evaluate(session, test_workspace)
    assert await _open(session, "large_transaction") == []


async def test_without_enough_history_nothing_is_large(
    session: AsyncSession, test_user: User, test_workspace: Workspace, test_account: Account
):
    await _history(session, test_user, test_workspace, test_account, count=5)
    session.add(_expense(test_user, test_workspace, test_account, "3200", app_today(), created_at=datetime.now(timezone.utc)))
    await session.commit()
    await _evaluate(session, test_workspace)
    assert await _open(session, "large_transaction") == []


# --- Month to close ---------------------------------------------------------


async def test_the_month_with_a_budget_is_told_until_it_is_closed(
    session: AsyncSession, test_user: User, test_workspace: Workspace, test_categories
):
    last = add_months(app_today().replace(day=1), -1)
    session.add(
        Budget(
            user_id=test_user.id, workspace_id=test_workspace.id, category_id=test_categories[0].id,
            amount=Decimal("500"), month=last, currency="BRL",
        )
    )
    await session.commit()
    await _evaluate(session, test_workspace)
    [row] = await _open(session, "month_close_pending", test_user.id)
    assert row.data == {"month": last.isoformat()}

    session.add(MonthClose(workspace_id=test_workspace.id, month=last, closed_by=test_user.id))
    await session.commit()
    await _evaluate(session, test_workspace)
    assert await _open(session, "month_close_pending") == []


async def test_a_month_without_a_budget_has_nothing_to_close(session: AsyncSession, test_workspace: Workspace):
    await _evaluate(session, test_workspace)
    assert await _open(session, "month_close_pending") == []


# --- Next month without a budget --------------------------------------------


def _budget(user: User, workspace: Workspace, category_id: uuid.UUID, month: date, **extra) -> Budget:
    return Budget(
        user_id=user.id, workspace_id=workspace.id, category_id=category_id, amount=Decimal("500"),
        month=month, currency="BRL", **extra,
    )


@pytest.fixture
def end_of_month(monkeypatch) -> date:
    today = add_months(app_today().replace(day=1), 1) - timedelta(days=3)
    monkeypatch.setattr(notification_service, "app_today", lambda: today)
    return today


async def test_next_month_without_a_budget_is_told_at_the_end_of_the_month(
    session: AsyncSession, test_user: User, test_workspace: Workspace, test_categories, end_of_month: date
):
    month = end_of_month.replace(day=1)
    following = add_months(month, 1)
    session.add(_budget(test_user, test_workspace, test_categories[0].id, month))
    await session.commit()
    await _evaluate(session, test_workspace)
    [row] = await _open(session, "budget_missing", test_user.id)
    assert row.data == {"month": following.isoformat()}

    session.add(_budget(test_user, test_workspace, test_categories[0].id, following))
    await session.commit()
    await _evaluate(session, test_workspace)
    assert await _open(session, "budget_missing") == []


async def test_a_recurring_budget_already_covers_next_month(
    session: AsyncSession, test_user: User, test_workspace: Workspace, test_categories, end_of_month: date
):
    session.add(_budget(test_user, test_workspace, test_categories[0].id, end_of_month.replace(day=1), is_recurring=True))
    await session.commit()
    await _evaluate(session, test_workspace)
    assert await _open(session, "budget_missing") == []


async def test_early_in_the_month_a_missing_budget_is_not_told_yet(
    session: AsyncSession, test_user: User, test_workspace: Workspace, test_categories, monkeypatch
):
    today = app_today().replace(day=10)
    monkeypatch.setattr(notification_service, "app_today", lambda: today)
    session.add(_budget(test_user, test_workspace, test_categories[0].id, today.replace(day=1)))
    await session.commit()
    await _evaluate(session, test_workspace)
    assert await _open(session, "budget_missing") == []


async def test_a_budget_kept_by_side_counts_as_a_budget(
    session: AsyncSession, test_user: User, test_workspace: Workspace, test_categories, end_of_month: date
):
    """A category with money in and out apart is budgeted by side (ADR 0107):
    a month budgeted only that way has a budget, and is missing one when the
    next has none."""
    month = end_of_month.replace(day=1)
    following = add_months(month, 1)
    category = test_categories[0]
    category.separate_directions = True
    session.add(_budget(test_user, test_workspace, category.id, month, direction="outflow"))
    await session.commit()
    await _evaluate(session, test_workspace)
    [row] = await _open(session, "budget_missing", test_user.id)
    assert row.data == {"month": following.isoformat()}

    session.add(_budget(test_user, test_workspace, category.id, following, direction="inflow"))
    await session.commit()
    await _evaluate(session, test_workspace)
    assert await _open(session, "budget_missing") == []


async def test_a_budget_on_a_side_its_category_does_not_keep_is_not_one(
    session: AsyncSession, test_user: User, test_workspace: Workspace, test_categories, end_of_month: date
):
    """An `auto` budget left on a category that later kept its sides apart is
    not shown on the budgets page, so next month is still without one."""
    month = end_of_month.replace(day=1)
    following = add_months(month, 1)
    category = test_categories[0]
    category.separate_directions = True
    session.add(_budget(test_user, test_workspace, category.id, month, direction="outflow"))
    session.add(_budget(test_user, test_workspace, category.id, following))
    await session.commit()
    await _evaluate(session, test_workspace)
    [row] = await _open(session, "budget_missing", test_user.id)
    assert row.data == {"month": following.isoformat()}
