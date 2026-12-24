"""A hand-kept loan's past, before its opening balance, in the net worth (ADR 0227)."""

import uuid
from datetime import date, timedelta
from decimal import Decimal
from unittest.mock import patch

import pytest

from app.models.account import Account
from app.models.transaction import Transaction
from app.services import dashboard_service
from app.services.dashboard_service import _account_balance_at, _account_balances_at, _balance_at, get_summary
from app.services.loan_schedule import build_schedule
from app.services.report_service import get_net_worth_report

D = Decimal
TODAY = date(2026, 6, 20)
OPENED = date(2026, 6, 12)
FIRST_PAYMENT = date(2026, 1, 10)
TERMS = {
    "loan_original_amount": D("12000"), "loan_interest_rate": D("1"), "loan_rate_period": "monthly",
    "loan_term_months": 24, "loan_first_payment_date": FIRST_PAYMENT, "loan_amortization": "sac",
}
# SAC: 500 a month. After the installments of January to June, 9000 is left.
ON_SCHEDULE = D("9000")


@pytest.fixture(autouse=True)
def _today():
    with (
        patch("app.services.dashboard_service.app_today", return_value=TODAY),
        patch("app.services.report_service.app_today", return_value=TODAY),
    ):
        yield


async def _loan(session, user, workspace, *, owed=ON_SCHEDULE + 100, opened=OPENED, **extra) -> Account:
    loan = Account(
        id=uuid.uuid4(), user_id=user.id, workspace_id=workspace.id, name="Loan", type="loan",
        balance=D("0"), currency="BRL", **{**TERMS, **extra},
    )
    session.add(loan)
    await session.flush()
    if owed:
        await _row(session, user, workspace, loan, owed, "debit" if owed > 0 else "credit", opened, "opening_balance")
    await session.commit()
    return loan


async def _row(session, user, workspace, account, amount, kind, day, source="manual"):
    session.add(Transaction(
        id=uuid.uuid4(), user_id=user.id, workspace_id=workspace.id, account_id=account.id, description="row",
        amount=abs(amount), currency="BRL", date=day, type=kind, source=source, status="posted",
        amount_primary=abs(amount), fx_rate_used=D("1"),
    ))
    await session.commit()


async def _both(session, loan, days) -> list[float]:
    """The balances from the batch, checked against the single read."""
    batch = await _account_balances_at(session, [loan], days)
    values = [batch[(loan.id, day)] for day in days]
    assert values == [await _account_balance_at(session, loan, day) for day in days]
    return values


@pytest.mark.asyncio
async def test_earlier_days_owe_what_the_contract_says_plus_the_gap(session, test_user, test_workspace):
    """Opened owing 100 more than the contract: every earlier day keeps those 100."""
    loan = await _loan(session, test_user, test_workspace)
    days = [
        date(2025, 12, 9),  # before the contract
        date(2025, 12, 10),  # a month before the first installment
        date(2026, 1, 10),  # an installment counts from the day after it is due
        date(2026, 1, 11),
        date(2026, 6, 11),
        OPENED,
        TODAY,
        TODAY + timedelta(days=30),
    ]
    assert await _both(session, loan, days) == [0, -12100, -12100, -11600, -9100, -9100, -9100, -9100]


@pytest.mark.asyncio
async def test_a_readjustment_counts_from_its_own_day(session, test_user, test_workspace):
    loan = await _loan(
        session, test_user, test_workspace, owed=D("9900"),
        loan_readjustments=[{"date": "2026-04-05", "percent": "10"}],
    )
    # 10500 owed after three installments, corrected by 10% on 5 April.
    assert await _both(session, loan, [date(2026, 4, 4), date(2026, 4, 5)]) == [-10500, -11550]


@pytest.mark.asyncio
@pytest.mark.parametrize("extra", [
    {"loan_interest_rate": None},
    {"loan_first_payment_date": None},
    {"owed": D("0")},
    {"owed": D("-50")},
    # Added before the first installment: there is no past to fill.
    {"loan_first_payment_date": date(2026, 7, 1)},
])
async def test_a_loan_the_contract_cannot_answer_for_stays_as_it_was(session, test_user, test_workspace, extra):
    loan = await _loan(session, test_user, test_workspace, **extra)
    assert await _both(session, loan, [date(2026, 3, 1), date(2026, 6, 11)]) == [0, 0]


@pytest.mark.asyncio
async def test_a_ledger_that_starts_before_the_opening_balance_tells_its_own_past(session, test_user, test_workspace):
    loan = await _loan(session, test_user, test_workspace)
    await _row(session, test_user, test_workspace, loan, D("300"), "debit", date(2026, 5, 1))
    assert await _both(session, loan, [date(2026, 4, 1), date(2026, 5, 2)]) == [0, -300]


@pytest.mark.asyncio
async def test_a_connected_loan_follows_its_bank(session, test_user, test_workspace, test_connection):
    loan = await _loan(session, test_user, test_workspace, connection_id=test_connection.id)
    loan.balance = D("9100")
    await session.commit()
    assert await _both(session, loan, [date(2026, 3, 1)]) == [0]


@pytest.mark.asyncio
async def test_net_worth_and_dashboard_agree_and_cash_walks_do_not_change(session, test_user, test_workspace):
    loan = await _loan(session, test_user, test_workspace)
    report = await get_net_worth_report(session, test_workspace.id, test_user.id, months=4, interval="monthly")
    liabilities = [point.breakdowns["liabilities"] for point in report.trend]
    # The debt falls 500 a month up to the opening balance, with no jump on its day.
    assert liabilities[-4:] == [10600, 10100, 9600, 9100]

    summary = await get_summary(session, test_workspace.id, test_user.id, date(2026, 5, 1))
    assert summary.total_balance["BRL"] == -9600
    # A walk over the ledger starts from the ledger: the opening balance's row is
    # still ahead of it, and the debt would count twice.
    assert await _balance_at(session, test_workspace.id, date(2026, 5, 31), primary_currency_hint="BRL") == 0
    assert loan.balance == 0


@pytest.mark.asyncio
async def test_no_query_without_such_a_loan_and_one_schedule_per_loan(session, test_user, test_workspace):
    loan = await _loan(session, test_user, test_workspace)
    days = [TODAY - timedelta(days=n) for n in range(200)]
    with patch("app.services.loan_history.build_schedule", side_effect=build_schedule) as build:
        await _account_balances_at(session, [loan], days)
    assert build.call_count == 1
    checking = Account(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, name="Cash", type="checking",
        balance=D("0"), currency="BRL",
    )
    with patch.object(session, "execute", side_effect=AssertionError("no loan to ask about")):
        assert await dashboard_service.loans_before_opening(session, [checking], days[-1], TODAY) == {}
