"""A card purchase already made counts as done while the bank still reports
it as pending (ADR 0131).

One world read by every screen that totals what was spent: a posted card
purchase (200), a card purchase already made and still pending (100), a card
installment scheduled for after today (7, pending by design), a debit the bank
scheduled on the checking account (30, pending) and a recurring placeholder
on the card (40, pending, invented from a schedule). Only the first two are
done: 300. The rest stays forecast, and nothing is counted twice.
"""
import uuid
from datetime import date, timedelta
from decimal import Decimal

import pytest

from app.models.account import Account
from app.models.category import Category
from app.models.transaction import Transaction
from app.services import (
    budget_service,
    category_statement_service,
    dashboard_service,
    report_service,
)
from app.services._query_filters import counts_as_done_value
from app.services.budget_report_service import build_budget_report, build_category_detail
from app.services.income_consumption_service import build_income_consumption

TODAY = date(2026, 12, 9)
MONTH = TODAY.replace(day=1)
DONE = Decimal("300.00")


def _tx(user_id, ws_id, account, description, amount, when, *, status="posted", source="sync", **kw):
    return Transaction(
        id=uuid.uuid4(),
        user_id=user_id,
        workspace_id=ws_id,
        account_id=account.id,
        description=description,
        amount=Decimal(amount),
        amount_primary=Decimal(amount),
        currency="BRL",
        date=when,
        effective_date=when,
        type=kw.pop("type", "debit"),
        source=source,
        status=status,
        **kw,
    )


@pytest.fixture
def frozen_today(monkeypatch):
    for module in (
        "app.services.dashboard_service",
        "app.services.budget_service",
        "app.services.report_service",
        "app.services.category_statement_service",
        "app.services._query_filters",
        "app.services.budget_report_service",
        "app.services.income_consumption_service",
        "app.services.cash_plan_service",
    ):
        monkeypatch.setattr(f"{module}.app_today", lambda: TODAY, raising=False)
    return TODAY


async def _world(session, user_id, ws_id):
    checking = Account(
        id=uuid.uuid4(), user_id=user_id, workspace_id=ws_id, name="Checking",
        type="checking", balance=Decimal("0"), currency="BRL",
    )
    card = Account(
        id=uuid.uuid4(), user_id=user_id, workspace_id=ws_id, name="Card",
        type="credit_card", balance=Decimal("0"), currency="BRL",
    )
    groceries = Category(id=uuid.uuid4(), user_id=user_id, workspace_id=ws_id, name="Groceries")
    salary = Category(id=uuid.uuid4(), user_id=user_id, workspace_id=ws_id, name="Salary", is_income=True)
    session.add_all([checking, card, groceries, salary])
    await session.flush()
    session.add_all(
        [
            _tx(user_id, ws_id, checking, "ACME", "1000.00", MONTH + timedelta(days=1), type="credit", category_id=salary.id),
            _tx(user_id, ws_id, card, "MARKET POSTED", "200.00", MONTH + timedelta(days=2), category_id=groceries.id),
            _tx(user_id, ws_id, card, "MARKET PENDING", "100.00", TODAY, status="pending", category_id=groceries.id),
            _tx(
                user_id, ws_id, card, "MARKET 02/02", "7.00", TODAY + timedelta(days=5),
                status="pending", category_id=groceries.id,
            ),
            _tx(user_id, ws_id, checking, "SCHEDULED", "30.00", TODAY, status="pending", category_id=groceries.id),
            _tx(
                user_id, ws_id, card, "PLACEHOLDER", "40.00", TODAY,
                status="pending", source="recurring", category_id=groceries.id,
            ),
        ]
    )
    await session.commit()
    return checking, card, groceries


def test_the_python_rule_matches_the_sql_one():
    card_purchase = Transaction(status="pending", source="sync", date=TODAY)
    assert counts_as_done_value(card_purchase, "credit_card", TODAY)
    assert not counts_as_done_value(card_purchase, "checking", TODAY)
    assert not counts_as_done_value(card_purchase, "credit_card", TODAY - timedelta(days=1))
    placeholder = Transaction(status="pending", source="recurring", date=TODAY)
    assert not counts_as_done_value(placeholder, "credit_card", TODAY)
    assert counts_as_done_value(Transaction(status="posted", source="sync", date=TODAY), "checking", TODAY)


@pytest.mark.asyncio
async def test_the_dashboard_counts_the_pending_card_purchase_once(session, test_user, test_workspace, frozen_today):
    await _world(session, test_user.id, test_workspace.id)

    summary = await dashboard_service.get_summary(session, test_workspace.id, test_user.id, month=MONTH)

    assert summary.monthly_expenses == pytest.approx(float(DONE))
    # The forecast adds the other three pending rows, never the card purchase again.
    assert summary.projected_expenses == pytest.approx(float(DONE) + 7 + 30 + 40)

    [groceries] = await dashboard_service.get_spending_by_category(
        session, test_workspace.id, test_user.id, month=MONTH
    )
    assert groceries.total == pytest.approx(float(DONE))
    assert groceries.projected_total == pytest.approx(float(DONE) + 7 + 30 + 40)

    trend = await dashboard_service.get_monthly_trend(session, test_workspace.id, test_user.id, months=1)
    assert trend[-1].expenses == pytest.approx(float(DONE) + 7 + 30 + 40)


@pytest.mark.asyncio
async def test_budget_vs_actual_counts_the_pending_card_purchase_once(session, test_user, test_workspace, frozen_today):
    _, _, groceries = await _world(session, test_user.id, test_workspace.id)

    rows = await budget_service.get_budget_vs_actual(session, test_workspace.id, test_user.id, month=MONTH)

    row = next(r for r in rows if r.category_id == groceries.id)
    assert row.actual_amount == DONE
    assert row.projected_amount == DONE + 7 + 30 + 40


@pytest.mark.asyncio
async def test_the_income_and_expenses_report_counts_it(session, test_user, test_workspace, frozen_today):
    await _world(session, test_user.id, test_workspace.id)

    report = await report_service.get_income_expenses_report(
        session, test_workspace.id, test_user.id, months=1, currency="BRL",
        start_date=MONTH, end_date=TODAY, include_forecasts=True,
    )

    totals = {b.key: b.value for b in report.summary.breakdowns}
    assert totals["expenses"] == pytest.approx(float(DONE))
    # The forecast is apart and holds the other pending rows only.
    assert totals["projectedExpenses"] == pytest.approx(7 + 30 + 40)


@pytest.mark.asyncio
async def test_the_category_statement_counts_it(session, test_user, test_workspace, frozen_today):
    _, _, groceries = await _world(session, test_user.id, test_workspace.id)

    statement = await category_statement_service.get_category_statement(
        session, test_workspace.id, test_user.id, MONTH, months=1, primary_currency="BRL"
    )

    def rows(items):
        for row in items:
            yield row
            yield from rows(row.children)

    [row] = [r for r in rows(statement.expenses.rows) if str(groceries.id) in r.category_ids and r.kind == "category"]
    assert row.values == [pytest.approx(-float(DONE))]


@pytest.mark.asyncio
async def test_the_budget_report_and_income_consumption_count_it(session, test_user, test_workspace, frozen_today):
    _, card, groceries = await _world(session, test_user.id, test_workspace.id)

    report = await build_budget_report(session, test_workspace.id, month=MONTH, reference_date=TODAY)
    [month] = report.months
    line = next(x for x in month.lines if x.category_id == groceries.id)
    assert line.actual == DONE
    assert line.actual_card == DONE

    detail = await build_category_detail(
        session, test_workspace.id, groceries.id, month=MONTH, reference_date=TODAY
    )
    assert sorted(t.description for t in detail.transactions) == ["MARKET PENDING", "MARKET POSTED"]

    consumption = await build_income_consumption(
        session, test_workspace.id, month=MONTH, reference_date=TODAY
    )
    current = next(m for m in consumption.months if m.month == MONTH)
    assert current.consumption == DONE


@pytest.mark.asyncio
async def test_the_mcp_aggregate_counts_what_the_screens_count(session, test_user, test_workspace, frozen_today, monkeypatch):
    import mcp_server.tools  # noqa: F401
    from mcp_server.auth import CallContext
    from mcp_server.registry import REGISTRY

    monkeypatch.setattr("mcp_server.tools.aggregate.app_today", lambda: TODAY)
    await _world(session, test_user.id, test_workspace.id)
    ctx = CallContext(user_id=test_user.id, workspace_id=test_workspace.id)
    aggregate = REGISTRY["aggregate"].handler

    async def spent(**kw):
        result = await aggregate(
            session=session, ctx=ctx, tx_type="expense", from_date=str(MONTH), to_date=str(TODAY), **kw
        )
        return sum(Decimal(str(r["value"])) for r in result["items"])

    assert await spent() == DONE
    assert await spent(status="posted") == Decimal("200.00")
    assert await spent(status="all") == DONE + 30 + 40


@pytest.mark.asyncio
async def test_a_split_card_purchase_still_pending_counts_only_the_owners_share(
    session, test_user, test_workspace, frozen_today
):
    """The share-only rule reaches a card purchase that counts as done while it
    is pending, as it does one that has posted: 100 split equally with a
    friend is 50 spent, in the dashboard summary and in the category totals."""
    from app.schemas.group import GroupCreate, GroupMemberCreate
    from app.schemas.transaction_split import TransactionSplitInput, TransactionSplitsInput
    from app.services import group_service, split_service

    _, card, groceries = await _world(session, test_user.id, test_workspace.id)
    group = await group_service.create_group(
        session, test_workspace.id, test_user.id, GroupCreate(name="People", default_currency="BRL")
    )
    members = []
    for i, name in enumerate(("Me", "Friend")):
        member = await group_service.create_member(
            session, group.id, test_workspace.id, GroupMemberCreate(name=name, is_self=(i == 0))
        )
        assert member is not None
        members.append(member)
    pending = _tx(
        test_user.id, test_workspace.id, card, "SPLIT PENDING", "100.00", TODAY,
        status="pending", category_id=groceries.id,
    )
    session.add(pending)
    await session.commit()
    await split_service.replace_splits(
        session,
        pending,
        TransactionSplitsInput(
            share_type="equal",
            splits=[TransactionSplitInput(group_member_id=m.id) for m in members],
        ),
        test_user.id,
    )
    await session.commit()

    summary = await dashboard_service.get_summary(session, test_workspace.id, test_user.id, month=MONTH)
    # The done world is 300; the split purchase adds its half, not the 100 it cost.
    assert summary.monthly_expenses == pytest.approx(float(DONE) + 50)
    assert summary.monthly_expenses_primary == pytest.approx(float(DONE) + 50)

    [groceries_total] = await dashboard_service.get_spending_by_category(
        session, test_workspace.id, test_user.id, month=MONTH
    )
    assert groceries_total.total == pytest.approx(float(DONE) + 50)
