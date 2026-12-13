"""The cash flow report starts from the cash in the accounts, as the cash plan does.

A loan's balance is a debt paid over years, and a card's debt reaches the
accounts as its bill on the due date (a flow of the projection, not a lower
starting point). Summed into the starting balance, both put the whole line at a
few hundred thousand reais below zero in a workspace with a mortgage.
"""

from datetime import date

from tests.test_report_service_coverage import _add_txn, _make_account

from app.services.report_service import get_cash_flow_report


async def _hero_balance(report) -> float:
    today_label = date.today().isoformat()
    points = {p.date: p.value for p in report.trend}
    return points[today_label]


async def test_cash_flow_starts_from_cash_not_from_loans_or_cards(session, test_user, test_workspace):
    checking = await _make_account(session, test_user.id, "Conta", balance="5800.00")
    loan = await _make_account(session, test_user.id, "Financiamento", acc_type="loan", balance="-333000.00")
    card = await _make_account(session, test_user.id, "Cartão", acc_type="credit_card", balance="-20000.00")
    today = date.today()
    await _add_txn(session, test_user.id, checking.id, 5800, "credit", today, source="opening_balance")
    await _add_txn(session, test_user.id, loan.id, 333000, "debit", today, source="opening_balance")
    await _add_txn(session, test_user.id, card.id, 20000, "debit", today, source="opening_balance")

    report = await get_cash_flow_report(
        session, test_workspace.id, test_user.id, months=1, interval="daily", currency="BRL"
    )

    assert await _hero_balance(report) == 5800.0
