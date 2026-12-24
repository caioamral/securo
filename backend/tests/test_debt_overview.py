"""Everything owed, in one view (ADR 0126)."""
import uuid
from datetime import timedelta
from decimal import Decimal

import pytest
from httpx import AsyncClient

from app.core.app_clock import app_today
from app.models.account import Account
from app.models.transaction import Transaction
from app.services import loan_schedule
from app.services.debt_overview_service import build_debt_overview
from app.services.loan_schedule import add_months
from tests.test_card_recurring import _tx
from tests.test_cash_plan import _workspace
from tests.test_income_consumption import _category

TODAY = app_today()


def _loan(user_id, ws, name="Car", **terms):
    return Account(
        id=uuid.uuid4(), user_id=user_id, workspace_id=ws.id, name=name, type="loan",
        balance=Decimal("0"), currency="BRL", **terms,
    )


def _contract(principal="12000.00", rate="1", term=12, method="price", first=None):
    return dict(
        loan_kind="auto",
        loan_original_amount=Decimal(principal),
        loan_interest_rate=Decimal(rate),
        loan_rate_period="monthly",
        loan_term_months=term,
        loan_first_payment_date=first or add_months(TODAY, 1),
        loan_amortization=method,
    )


def _owe(user_id, ws, loan, amount, on=None, description="Contrato"):
    """The debt as a manual loan account holds it: a debit that leaves it below zero."""
    return _tx(user_id, ws, loan, description, amount, on or TODAY - timedelta(days=10))


@pytest.mark.asyncio
async def test_a_loan_reads_its_contract(session):
    user_id, ws, *_ = await _workspace(session)
    loan = _loan(user_id, ws, **_contract())
    session.add(loan)
    session.add(_owe(user_id, ws, loan, "12000.00"))
    await session.commit()

    result = await build_debt_overview(session, ws.id)

    [item] = result.with_interest
    assert item.kind == "loan" and item.balance == Decimal("12000.00")
    rows = loan_schedule.build_schedule(
        principal=Decimal("12000"), rate_percent=Decimal("1"), rate_period="monthly",
        term_months=12, first_payment_date=add_months(TODAY, 1), method="price",
    )
    assert item.monthly_payment == rows[0].payment
    # Nothing paid ahead: the interest left is the contract's.
    assert item.interest_remaining == sum((r.interest for r in rows), Decimal("0"))
    assert item.interest_next_12m == item.interest_remaining
    assert item.payoff_date == rows[-1].due_date
    assert item.progress == Decimal("0")
    assert result.summary.total_debt == Decimal("12000.00")
    assert result.summary.monthly_cost == item.monthly_payment
    assert result.summary.debt_free_on == rows[-1].due_date


@pytest.mark.asyncio
async def test_a_loan_ahead_of_schedule_owes_less_interest(session):
    user_id, ws, *_ = await _workspace(session)
    loan = _loan(user_id, ws, **_contract(method="sac"))
    session.add(loan)
    session.add(_owe(user_id, ws, loan, "6000.00"))
    await session.commit()

    [item] = (await build_debt_overview(session, ws.id)).with_interest
    full = loan_schedule.build_schedule(
        principal=Decimal("12000"), rate_percent=Decimal("1"), rate_period="monthly",
        term_months=12, first_payment_date=add_months(TODAY, 1), method="sac",
    )
    assert item.interest_remaining is not None
    assert Decimal("0") < item.interest_remaining < sum((r.interest for r in full), Decimal("0"))
    assert item.progress == Decimal("0.5000")


@pytest.mark.asyncio
@pytest.mark.parametrize("method", ["price", "sac"])
async def test_a_readjusted_loan_reads_the_interest_its_own_screen_shows(session, method):
    """A yearly index raised the balance and the payment: the interest left, the
    next 12 months' and what was paid come from the readjusted contract."""
    from app.services.account_service import get_loan_schedule

    first = add_months(TODAY, -5)
    readjusted_on = add_months(TODAY, -2)
    terms = _contract(term=36, method=method, first=first)
    user_id, ws, *_ = await _workspace(session)
    loan = _loan(user_id, ws, **terms, loan_readjustments=[{"date": readjusted_on.isoformat(), "percent": "10"}])
    rows = loan_schedule.build_schedule(
        principal=Decimal("12000"), rate_percent=Decimal("1"), rate_period="monthly", term_months=36,
        first_payment_date=first, method=method,
        readjustments=[loan_schedule.Readjustment(date=readjusted_on, percent=Decimal("10"))],
    )
    due = [row for row in rows if row.due_date < TODAY]
    session.add(loan)
    session.add(_owe(user_id, ws, loan, str(due[-1].balance)))
    await session.commit()

    [item] = (await build_debt_overview(session, ws.id)).with_interest
    left = [row for row in rows if row.due_date >= TODAY]
    # On schedule, so what is left is the contract's own rows, to the cent.
    assert item.interest_remaining == sum((row.interest for row in left), Decimal("0"))
    assert item.interest_next_12m == sum((row.interest for row in left[:12]), Decimal("0"))
    assert item.interest_paid_12m == sum((row.interest for row in rows if row.due_date <= TODAY), Decimal("0"))
    screen = await get_loan_schedule(session, loan.id, ws.id)
    assert screen is not None and item.interest_remaining is not None
    assert float(item.interest_remaining) == screen["projected_remaining_interest"]


@pytest.mark.asyncio
async def test_a_payment_below_the_interest_still_answers(session):
    """The balance grew past what the payment covers: no payoff to project, and
    the overview still answers instead of failing."""
    user_id, ws, *_ = await _workspace(session)
    loan = _loan(user_id, ws, **_contract(term=360))
    session.add(loan)
    session.add(_owe(user_id, ws, loan, "90000.00"))
    await session.commit()

    [item] = (await build_debt_overview(session, ws.id)).with_interest
    assert item.interest_remaining == Decimal("0")
    assert item.payoff_date is not None


@pytest.mark.asyncio
async def test_a_loan_without_terms_says_what_is_missing(session):
    user_id, ws, *_ = await _workspace(session)
    loan = _loan(user_id, ws)
    session.add(loan)
    session.add(_owe(user_id, ws, loan, "5000.00"))
    await session.commit()

    [item] = (await build_debt_overview(session, ws.id)).with_interest
    assert "loan_interest_rate" in item.missing_terms
    assert item.monthly_payment is None and item.payoff_date is None
    assert (await build_debt_overview(session, ws.id)).summary.debt_free_on_partial


@pytest.mark.asyncio
async def test_an_informal_loan_costs_no_interest_and_shows_since_when(session):
    user_id, ws, checking, *_ = await _workspace(session)
    dad = _loan(user_id, ws, name="Pai", loan_kind="other", loan_interest_rate=Decimal("0"))
    session.add(dad)
    taken = TODAY - timedelta(days=12)
    session.add(_owe(user_id, ws, dad, "3000.00", on=taken))
    session.add(_tx(user_id, ws, dad, "Devolução", "1000.00", TODAY - timedelta(days=2), type="credit"))
    await session.commit()

    result = await build_debt_overview(session, ws.id)

    assert result.with_interest == []
    [item] = result.without_interest
    assert item.kind == "loan" and item.balance == Decimal("2000.00")
    assert item.missing_terms == [] and item.interest_next_12m == Decimal("0.00")
    assert item.open_since == taken
    assert result.summary.total_debt == Decimal("0") and result.summary.total_commitments == Decimal("2000.00")


@pytest.mark.asyncio
async def test_a_loan_paid_off_is_not_listed(session):
    user_id, ws, *_ = await _workspace(session)
    dad = _loan(user_id, ws, name="Pai", loan_kind="other", loan_interest_rate=Decimal("0"))
    session.add(dad)
    session.add(_owe(user_id, ws, dad, "3000.00", on=TODAY - timedelta(days=20)))
    session.add(_tx(user_id, ws, dad, "Devolução", "3000.00", TODAY - timedelta(days=5), type="credit"))
    await session.commit()

    result = await build_debt_overview(session, ws.id)
    assert result.with_interest == [] and result.without_interest == []


@pytest.mark.asyncio
async def test_a_card_bill_is_a_commitment_and_interest_makes_it_revolving(session):
    user_id, ws, _, _, card = await _workspace(session)
    session.add(_tx(user_id, ws, card, "MERCADO", "800.00", TODAY - timedelta(days=3)))
    await session.commit()

    result = await build_debt_overview(session, ws.id)
    [bill] = result.without_interest
    assert bill.kind == "card_bill" and bill.balance == Decimal("800.00")
    assert result.summary.total_debt == Decimal("0")

    session.add(_tx(user_id, ws, card, "JUROS ROTATIVO", "45.00", TODAY - timedelta(days=5)))
    await session.commit()

    result = await build_debt_overview(session, ws.id)
    [revolving] = result.with_interest
    assert revolving.kind == "revolving" and revolving.balance == Decimal("845.00")
    assert revolving.interest_paid_12m == Decimal("45.00")
    assert revolving.interest_next_12m == Decimal("180.00")  # 45 in 3 months, over a year
    assert result.summary.interest_next_12m_estimated
    assert result.without_interest == []


@pytest.mark.asyncio
async def test_iof_alone_on_a_card_is_not_revolving(session):
    user_id, ws, _, _, card = await _workspace(session)
    session.add(_tx(user_id, ws, card, "IOF COMPRA EXTERIOR", "12.00", TODAY - timedelta(days=3)))
    await session.commit()

    result = await build_debt_overview(session, ws.id)
    assert result.with_interest == []
    assert [i.kind for i in result.without_interest] == ["card_bill"]


@pytest.mark.asyncio
async def test_a_checking_account_below_zero_is_overdraft(session):
    user_id, ws, checking, *_ = await _workspace(session)
    session.add(_tx(user_id, ws, checking, "Salário", "1000.00", TODAY - timedelta(days=30), type="credit"))
    session.add(_tx(user_id, ws, checking, "Aluguel", "1500.00", TODAY - timedelta(days=8)))
    session.add(_tx(user_id, ws, checking, "JUROS CHEQUE ESPECIAL", "30.00", TODAY - timedelta(days=1)))
    await session.commit()

    [item] = (await build_debt_overview(session, ws.id)).with_interest
    assert item.kind == "overdraft" and item.balance == Decimal("530.00")
    assert item.interest_paid_12m == Decimal("30.00")
    assert item.open_since == TODAY - timedelta(days=8)


@pytest.mark.asyncio
async def test_a_positive_checking_account_owes_nothing(session):
    user_id, ws, checking, *_ = await _workspace(session)
    session.add(_tx(user_id, ws, checking, "Salário", "1000.00", TODAY - timedelta(days=3), type="credit"))
    await session.commit()

    result = await build_debt_overview(session, ws.id)
    assert result.with_interest == [] and result.without_interest == []
    assert result.summary.grand_total == Decimal("0")


@pytest.mark.asyncio
async def test_installments_count_only_what_is_not_on_the_card_yet(session):
    user_id, ws, _, _, card = await _workspace(session)
    series = uuid.uuid4()
    first = TODAY - timedelta(days=5)
    for n in range(1, 4):
        session.add(_tx(
            user_id, ws, card, f"LOJA {n:02d}/03", "100.00", add_months(first, n - 1),
            installment_number=n, total_installments=3, installment_series_id=series,
        ))
    await session.commit()

    result = await build_debt_overview(session, ws.id)

    bill = next(i for i in result.without_interest if i.kind == "card_bill")
    parcels = next(i for i in result.without_interest if i.kind == "installments")
    assert bill.balance == Decimal("100.00")  # the first installment, already charged
    assert parcels.balance == Decimal("200.00")  # the two still to come
    assert result.summary.total_commitments == Decimal("300.00")


@pytest.mark.asyncio
async def test_the_monthly_cost_is_listed_item_by_item_and_adds_up(session):
    """A loan's payment and next month's installment of a purchase, each
    named, and together exactly the summary's monthly cost."""
    user_id, ws, _, _, card = await _workspace(session)
    loan = _loan(user_id, ws, **_contract())
    session.add(loan)
    session.add(_owe(user_id, ws, loan, "12000.00"))
    series = uuid.uuid4()
    first = TODAY - timedelta(days=5)
    for n in range(1, 4):
        session.add(_tx(
            user_id, ws, card, f"LOJA {n:02d}/03", "100.00", add_months(first, n - 1),
            installment_number=n, total_installments=3, installment_series_id=series,
        ))
    await session.commit()

    result = await build_debt_overview(session, ws.id)

    groups = [p.group for p in result.monthly_cost_parts]
    order = {"loans": 0, "contracts": 1, "installments": 2}
    assert groups == sorted(groups, key=order.__getitem__)
    loans = [p for p in result.monthly_cost_parts if p.group == "loans"]
    parcels = [p for p in result.monthly_cost_parts if p.group == "installments"]
    assert len(loans) == 1 and loans[0].account_id == loan.id
    assert parcels and all(p.amount > 0 for p in parcels)
    assert sum((p.amount for p in result.monthly_cost_parts), Decimal("0")) == result.summary.monthly_cost


@pytest.mark.asyncio
async def test_a_connected_card_balance_does_not_count_its_installments_twice(session):
    """The bank's balance of a connected card is the limit used, future
    installments included: they come off the card's line."""
    from datetime import datetime, timezone

    from app.models.bank_connection import BankConnection

    user_id, ws, _, _, card = await _workspace(session)
    conn = BankConnection(
        id=uuid.uuid4(), user_id=user_id, workspace_id=ws.id, provider="test", external_id="ext-debts",
        institution_name="Banco", credentials={}, status="active",
        created_at=datetime.now(timezone.utc),
    )
    session.add(conn)
    await session.flush()
    card.connection_id = conn.id
    # The bank says 1100 is used: another 100 purchase, the first installment of a
    # 10x purchase (100) and its nine still to come (900).
    card.balance = Decimal("1100.00")
    series = uuid.uuid4()
    first = TODAY - timedelta(days=5)
    session.add(_tx(
        user_id, ws, card, "LOJA 01/10", "100.00", first,
        installment_number=1, total_installments=10, installment_series_id=series,
    ))
    await session.commit()

    result = await build_debt_overview(session, ws.id)

    parcels = next(i for i in result.without_interest if i.kind == "installments")
    bill = next(i for i in result.without_interest if i.kind == "card_bill")
    assert parcels.balance == Decimal("900.00")  # nine installments still to come
    assert bill.balance == Decimal("200.00")  # 1100 used, less the 900 listed apart
    assert result.summary.total_commitments == Decimal("1100.00")


@pytest.mark.asyncio
async def test_income_share_reads_the_closed_months(session):
    user_id, ws, checking, *_ = await _workspace(session)
    loan = _loan(user_id, ws, **_contract())
    session.add(loan)
    session.add(_owe(user_id, ws, loan, "12000.00"))
    salary = _category(user_id, ws, "Salary")
    session.add(salary)
    month = TODAY.replace(day=1)
    # The last three closed months count (10000 each); older ones and the month
    # being lived do not.
    for k, pay in ((1, "10000.00"), (2, "10000.00"), (3, "10000.00"), (4, "4000.00"), (5, "4000.00"),
                   (6, "4000.00"), (7, "90000.00"), (0, "90000.00")):
        on = add_months(month, -k).replace(day=5)
        if on > TODAY:
            on = month
        session.add(_tx(user_id, ws, checking, "ACME", pay, on, type="credit", category_id=salary.id))
    await session.commit()

    result = await build_debt_overview(session, ws.id)
    assert result.summary.average_income == Decimal("10000.00")
    assert result.summary.income_months == 3
    assert result.summary.income_share == (result.summary.monthly_cost / Decimal("10000")).quantize(Decimal("0.0001"))


@pytest.mark.asyncio
async def test_no_income_leaves_the_share_empty(session):
    user_id, ws, *_ = await _workspace(session)
    loan = _loan(user_id, ws, **_contract())
    session.add(loan)
    session.add(_owe(user_id, ws, loan, "12000.00"))
    await session.commit()

    assert (await build_debt_overview(session, ws.id)).summary.income_share is None


@pytest.mark.asyncio
async def test_another_workspace_is_not_read(session):
    user_id, ws, *_ = await _workspace(session)
    _, other, *_ = await _workspace(session)
    loan = _loan(user_id, other, **_contract())
    session.add(loan)
    session.add(_owe(user_id, other, loan, "12000.00"))
    await session.commit()

    result = await build_debt_overview(session, ws.id)
    assert result.with_interest == [] and result.without_interest == []


@pytest.mark.asyncio
async def test_the_route_answers_the_overview(client: AsyncClient, auth_headers, test_workspace, session):
    response = await client.get("/api/forecast/debts", headers=auth_headers)
    assert response.status_code == 200
    body = response.json()
    assert body["workspace_id"] == str(test_workspace.id)
    assert set(body["summary"]) >= {"total_debt", "monthly_cost", "income_share", "interest_next_12m"}


def test_remaining_interest_is_zero_without_a_rate():
    rows = loan_schedule.build_schedule(
        principal=Decimal("1200"), rate_percent=Decimal("0"), rate_period="monthly",
        term_months=12, first_payment_date=TODAY, method="price",
    )
    assert loan_schedule.remaining_interest(rows, Decimal("1200"), "price", Decimal("0")) == Decimal("0")


def test_remaining_interest_for_the_next_months_only():
    rows = loan_schedule.build_schedule(
        principal=Decimal("12000"), rate_percent=Decimal("1"), rate_period="monthly",
        term_months=24, first_payment_date=TODAY, method="price",
    )
    rate = loan_schedule.monthly_rate(Decimal("1"), "monthly")
    year = loan_schedule.remaining_interest(rows, Decimal("12000"), "price", rate, months=12)
    assert year == sum((r.interest for r in rows[:12]), Decimal("0"))


_ = Transaction  # keeps the model registered for the fixtures


@pytest.mark.asyncio
async def test_debts_read_the_same_income_as_income_consumption(session):
    """Debts reads only the closed months' income, through a lighter function;
    it gives what Income × Consumption shows for those months (ADR 0169)."""
    from app.services.income_consumption_service import build_income_consumption, closed_months_income

    user_id, ws, checking, *_ = await _workspace(session)
    salary = _category(user_id, ws, "Salary")
    session.add(salary)
    month = TODAY.replace(day=1)
    for k, pay in ((1, "9000.00"), (2, "10000.00"), (3, "11000.00"), (4, "4000.00")):
        on = add_months(month, -k).replace(day=5)
        session.add(_tx(user_id, ws, checking, "ACME", pay, on, type="credit", category_id=salary.id))
    await session.commit()

    figures, _ = await closed_months_income(session, ws.id, reference_date=TODAY, months=3)
    full = await build_income_consumption(session, ws.id, reference_date=TODAY)
    expected = [
        m.income for m in sorted(full.months, key=lambda m: m.month)
        if m.month < month and not m.before_history and not m.partial
    ][-3:]
    assert figures == expected
    assert len(figures) == 3
