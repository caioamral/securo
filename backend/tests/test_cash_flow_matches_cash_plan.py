"""The Cash flow report and the Cash plan are one projection of the money ahead.

Day by day, the report's balance from tomorrow on is the cash plan's, with the
same starting cash, registered rows, recurring transactions and typical flows.
"""
from datetime import timedelta

from app.core.app_clock import app_today
from app.models.recurring_transaction import RecurringTransaction
from app.services.cash_plan_service import build_cash_plan
from app.services.report_service import get_cash_flow_report
from tests.test_report_service_coverage import _add_txn, _make_account


async def test_the_report_balance_is_the_cash_plan_balance_day_by_day(session, test_user, test_workspace):
    today = app_today()
    account = await _make_account(session, test_user.id, "Conta")
    await _add_txn(session, test_user.id, account.id, 5000, "credit", today - timedelta(days=5), source="opening_balance")
    await _add_txn(session, test_user.id, account.id, 1800, "debit", today + timedelta(days=9))
    session.add(RecurringTransaction(
        id=__import__("uuid").uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, account_id=account.id,
        description="Internet", amount=100, currency="BRL", type="debit", frequency="monthly",
        start_date=today + timedelta(days=3), next_occurrence=today + timedelta(days=3), is_active=True,
    ))
    await session.commit()

    report = await get_cash_flow_report(
        session, test_workspace.id, test_user.id, months=3, interval="daily", currency="BRL",
    )
    plan = await build_cash_plan(session, test_workspace.id, months=4, reference_date=today, with_daily=True)

    trend = {point.date: point.value for point in report.trend}
    checked = 0
    for row in plan.daily:
        label = row.date.isoformat()
        if label in trend:
            assert trend[label] == float(row.balance), label
            checked += 1
    assert checked > 60
    start = next(b for b in report.summary.breakdowns if b.key == "startingBalance")
    assert start.value == float(plan.available_now)


async def test_money_already_in_with_a_competence_date_ahead_does_not_move_the_balance(
    session, test_user, test_workspace
):
    today = app_today()
    account = await _make_account(session, test_user.id, "Conta")
    await _add_txn(session, test_user.id, account.id, 5000, "credit", today - timedelta(days=5), source="opening_balance")
    paid = await _add_txn(session, test_user.id, account.id, 3000, "credit", today)
    paid.reporting_date_override = today + timedelta(days=12)
    await session.commit()

    report = await get_cash_flow_report(
        session, test_workspace.id, test_user.id, months=3, interval="daily", currency="BRL",
    )
    plan = await build_cash_plan(session, test_workspace.id, months=4, reference_date=today, with_daily=True)

    trend = {point.date: point.value for point in report.trend}
    for row in plan.daily:
        if row.date.isoformat() in trend:
            assert trend[row.date.isoformat()] == float(row.balance), row.date
    assert plan.available_now == 8000
    assert next(r for r in plan.daily if r.date == paid.reporting_date_override).inflow == 0
