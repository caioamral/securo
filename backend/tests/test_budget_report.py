"""Budgeted against actual, split between the accounts and the cards (ADR 0081)."""
import uuid
from datetime import timedelta
from decimal import Decimal

import pytest
from httpx import AsyncClient

from app.models.recurring_transaction import RecurringTransaction
from app.schemas.forecast import FlowDirectionEnum
from app.services.budget_report_service import CategoryNotFound, build_budget_report, build_category_detail
from app.services.loan_schedule import add_months
from tests.test_cash_plan import MONTH, TODAY, _budget, _card_tx, _category, _tx, _workspace


@pytest.mark.asyncio
async def test_a_month_compares_the_budget_with_what_the_accounts_and_cards_did(session):
    user_id, ws, checking, _, card = await _workspace(session)
    groceries = _category(user_id, ws, "Groceries")
    salary = _category(user_id, ws, "Salary")
    dining = _category(user_id, ws, "Dining")
    session.add_all([groceries, salary, dining])
    session.add(_budget(user_id, ws, groceries, "900.00", card="600.00"))
    session.add(_budget(user_id, ws, salary, "5000.00"))
    session.add(_tx(user_id, ws, checking, "PAY", "5000.00", MONTH, type="credit", category_id=salary.id))
    session.add(_tx(user_id, ws, checking, "FAIR", "50.00", MONTH, category_id=groceries.id))
    session.add(_card_tx(user_id, ws, card, "MARKET", "100.00", MONTH, category_id=groceries.id))
    session.add(_card_tx(user_id, ws, card, "PIZZA", "80.00", MONTH, category_id=dining.id))
    # Paying the card is not spending.
    session.add(_tx(user_id, ws, checking, "PAGAMENTO FATURA", "700.00", MONTH))
    await session.commit()

    report = await build_budget_report(session, ws.id, reference_date=TODAY)

    [month] = report.months
    assert month.partial
    by_name = {line.category_name: line for line in month.lines}
    food = by_name["Groceries"]
    assert (food.planned, food.card_planned) == (Decimal("900.00"), Decimal("600.00"))
    assert (food.actual_accounts, food.actual_card, food.actual) == (Decimal("50.00"), Decimal("100.00"), Decimal("150.00"))
    assert by_name["Salary"].direction == FlowDirectionEnum.INFLOW
    assert by_name["Salary"].actual == Decimal("5000.00")
    # Spent with no budget: planned nothing.
    assert by_name["Dining"].planned is None and by_name["Dining"].actual_card == Decimal("80.00")
    assert month.planned_outflow == Decimal("900.00")
    assert month.actual_outflow == Decimal("150.00")
    assert month.unbudgeted_outflow == Decimal("80.00")
    assert month.actual_inflow == Decimal("5000.00")


@pytest.mark.asyncio
async def test_a_category_says_what_it_usually_comes_to(session):
    """ADR 0089: the mean of the closed months before, and nothing to project."""
    user_id, ws, checking, _, card = await _workspace(session)
    groceries = _category(user_id, ws, "Groceries")
    dining = _category(user_id, ws, "Dining")
    session.add_all([groceries, dining])
    session.add(_budget(user_id, ws, groceries, "900.00"))
    for back, amount in ((1, "300.00"), (2, "600.00"), (3, "900.00")):
        day = add_months(MONTH, -back)
        session.add(_tx(user_id, ws, checking, f"MARKET {back}", amount, day, category_id=groceries.id))
    session.add(_card_tx(user_id, ws, card, "PIZZA", "90.00", add_months(MONTH, -1), category_id=dining.id))
    session.add(_card_tx(user_id, ws, card, "PIZZA NOW", "50.00", MONTH, category_id=dining.id))
    await session.commit()

    report = await build_budget_report(session, ws.id, reference_date=TODAY)

    by_name = {line.category_name: line for line in report.months[0].lines}
    assert by_name["Groceries"].average == Decimal("600.00")
    # Over three months, one of them with movement: 90 / 3.
    assert by_name["Dining"].average == Decimal("30.00")
    assert not hasattr(by_name["Dining"], "projected")


@pytest.mark.asyncio
async def test_months_end_at_the_month_asked_and_say_how_categories_are_paid(session):
    user_id, ws, checking, _, card = await _workspace(session)
    food = _category(user_id, ws, "Food")
    session.add(food)
    for n in (20, 50):
        session.add(_card_tx(user_id, ws, card, f"M{n}", "75.00", TODAY - timedelta(days=n), category_id=food.id))
        session.add(_tx(user_id, ws, checking, f"F{n}", "25.00", TODAY - timedelta(days=n), category_id=food.id))
    await session.commit()

    report = await build_budget_report(session, ws.id, months=3, reference_date=TODAY)

    assert [m.month for m in report.months] == [add_months(MONTH, -2), add_months(MONTH, -1), MONTH]
    [mix] = report.payment_mix
    assert mix.category_id == food.id
    assert mix.card_share == Decimal("0.75")
    assert mix.card_monthly == Decimal("50.00")


@pytest.mark.asyncio
async def test_the_route_reads_the_callers_workspace(client: AsyncClient, auth_headers):
    response = await client.get("/api/forecast/budget-report", params={"months": 6}, headers=auth_headers)
    assert response.status_code == 200
    assert len(response.json()["months"]) == 6


def _recurring(user_id, ws, account, category, description, amount, day):
    return RecurringTransaction(
        id=uuid.uuid4(), user_id=user_id, workspace_id=ws.id, account_id=account.id, category_id=category.id,
        description=description, amount=Decimal(amount), currency="BRL", type="debit", frequency="monthly",
        day_of_month=day, start_date=add_months(MONTH, -1), next_occurrence=add_months(MONTH, 1).replace(day=day),
        is_active=True,
    )


@pytest.mark.asyncio
async def test_a_category_opens_to_the_budget_what_was_expected_and_what_was_done(session):
    user_id, ws, checking, _, card = await _workspace(session)
    home = _category(user_id, ws, "Home")
    session.add(home)
    session.add(_budget(user_id, ws, home, "1000.00", month=add_months(MONTH, -3), card="200.00"))
    rent = _recurring(user_id, ws, checking, home, "Rent", "700.00", 2)
    power = _recurring(user_id, ws, checking, home, "Power", "120.00", 10)
    internet = _recurring(user_id, ws, card, home, "Internet", "99.00", 20)
    session.add_all([rent, power, internet])
    await session.flush()
    paid_rent = _tx(user_id, ws, checking, "RENT JAN", "700.00", MONTH.replace(day=2), category_id=home.id,
                    recurring_transaction_id=rent.id)
    session.add(paid_rent)
    session.add(_card_tx(user_id, ws, card, "HARDWARE STORE", "350.00", MONTH.replace(day=5), category_id=home.id))
    # A refund takes from what was done.
    session.add(_card_tx(user_id, ws, card, "REFUND", "50.00", MONTH.replace(day=6), category_id=home.id, type="credit"))
    session.add(_tx(user_id, ws, checking, "RENT BEFORE", "700.00", add_months(MONTH, -1).replace(day=2), category_id=home.id))
    # Another month, another category: not part of it.
    session.add(_tx(user_id, ws, checking, "LATER", "10.00", add_months(MONTH, 1).replace(day=2), category_id=home.id))
    await session.commit()

    detail = await build_category_detail(session, ws.id, home.id, MONTH, reference_date=MONTH.replace(day=15))

    assert detail.direction == FlowDirectionEnum.OUTFLOW
    assert (detail.planned, detail.card_planned) == (Decimal("1000.00"), Decimal("200.00"))
    assert detail.budget_kind == "recurring" and detail.budget_since == add_months(MONTH, -3)
    assert (detail.actual_accounts, detail.actual_card, detail.actual) == (
        Decimal("700.00"), Decimal("300.00"), Decimal("1000.00"),
    )
    assert [(t.description, t.amount, t.on_card) for t in detail.transactions] == [
        ("RENT JAN", Decimal("700.00"), False),
        ("HARDWARE STORE", Decimal("350.00"), True),
        ("REFUND", Decimal("-50.00"), True),
    ]
    # A card purchase says which bill pays it; an account row has none.
    assert [t.bill_date for t in detail.transactions][0] is None
    assert detail.transactions[1].bill_date is not None and detail.transactions[1].bill_date > MONTH.replace(day=5)
    assert [(e.description, e.status, e.on_card) for e in detail.expected] == [
        ("Rent", "done", False),
        ("Power", "late", False),
        ("Internet", "upcoming", True),
    ]
    assert detail.expected[0].transaction_ids == [paid_rent.id]
    assert len(detail.history) == 6
    assert detail.history[-1].month == add_months(MONTH, -1)
    assert (detail.history[-1].planned, detail.history[-1].actual) == (Decimal("1000.00"), Decimal("700.00"))


@pytest.mark.asyncio
async def test_a_transaction_counts_in_the_reporting_period_the_user_set(session):
    user_id, ws, checking, _, _ = await _workspace(session)
    salary = _category(user_id, ws, "Salary")
    session.add(salary)
    before = add_months(MONTH, -1)
    # Paid on the last day of the month before, but the user says it is this month's.
    early = _tx(user_id, ws, checking, "SALARY", "5000.00", before.replace(day=28), category_id=salary.id, type="credit")
    early.reporting_date_override = MONTH.replace(day=1)
    session.add(early)
    session.add(_tx(user_id, ws, checking, "SALARY", "4800.00", add_months(MONTH, -2).replace(day=28),
                    category_id=salary.id, type="credit"))
    await session.commit()

    report = await build_budget_report(session, ws.id, month=MONTH, months=2, reference_date=MONTH.replace(day=15))
    actual = {m.month: next((line.actual for line in m.lines if line.category_id == salary.id), None)
              for m in report.months}
    assert actual == {before: None, MONTH: Decimal("5000.00")}

    detail = await build_category_detail(session, ws.id, salary.id, MONTH, reference_date=MONTH.replace(day=15))
    assert [(t.date, t.reporting_date) for t in detail.transactions] == [(before.replace(day=28), MONTH.replace(day=1))]
    assert detail.actual == Decimal("5000.00")


@pytest.mark.asyncio
async def test_a_category_of_another_workspace_is_not_found(session):
    _, ws, *_ = await _workspace(session)
    with pytest.raises(CategoryNotFound):
        await build_category_detail(session, ws.id, uuid.uuid4(), MONTH)


@pytest.mark.asyncio
async def test_the_category_route_reads_the_callers_workspace(client: AsyncClient, auth_headers, test_categories):
    category = test_categories[0]
    response = await client.get(f"/api/forecast/budget-report/categories/{category.id}", headers=auth_headers)
    assert response.status_code == 200
    assert response.json()["category_name"] == category.name
    missing = await client.get(f"/api/forecast/budget-report/categories/{uuid.uuid4()}", headers=auth_headers)
    assert missing.status_code == 404


@pytest.mark.asyncio
async def test_an_expected_recurring_with_no_link_is_paired_with_the_transaction_that_likely_paid_it(session):
    user_id, ws, checking, _, _ = await _workspace(session)
    homes = _category(user_id, ws, "Homes")
    session.add(homes)
    session.add(_budget(user_id, ws, homes, "9000.00"))
    first, second = (
        _recurring(user_id, ws, checking, homes, "HS Consorcios 1", "615.00", 7),
        _recurring(user_id, ws, checking, homes, "HS Consorcios 2", "615.00", 9),
    )
    tower = _recurring(user_id, ws, checking, homes, "Parcela White Tower", "1800.00", 7)
    reserve = _recurring(user_id, ws, checking, homes, "Parcela Reserva", "2200.00", 10)
    alagoas = _recurring(user_id, ws, checking, homes, "Parcela Alagoas", "4870.00", 22)
    session.add_all([first, second, tower, reserve, alagoas])
    day = MONTH.replace(day=7)
    paid = [
        _tx(user_id, ws, checking, "HS ADMINISTRADORA DE CONSORCIOS", "615.00", day, category_id=homes.id)
        for _ in range(2)
    ]
    pix = _tx(user_id, ws, checking, "Pix enviado Lg Empreendimentos", "1776.48", day, category_id=homes.id)
    other = _tx(user_id, ws, checking, "ISOALAVANCA", "750.00", day, category_id=homes.id)
    scheduled = _tx(user_id, ws, checking, "FINANC IMOBILIARIO", "4855.16", MONTH.replace(day=22), category_id=homes.id)
    scheduled.status = "pending"
    session.add_all([*paid, pix, other, scheduled])
    await session.commit()

    detail = await build_category_detail(session, ws.id, homes.id, MONTH, reference_date=MONTH.replace(day=9))

    by_name = {e.description: e for e in detail.expected}
    guesses = {name: item.guess for name, item in by_name.items() if item.guess is not None}
    assert {by_name["HS Consorcios 1"].status, by_name["HS Consorcios 2"].status} == {"probable"}
    hs_guesses = {guesses["HS Consorcios 1"].transaction_id, guesses["HS Consorcios 2"].transaction_id}
    assert hs_guesses == {tx.id for tx in paid}
    assert by_name["Parcela White Tower"].status == "probable"
    assert guesses["Parcela White Tower"].transaction_id == pix.id
    assert guesses["Parcela White Tower"].amount == Decimal("1776.48")
    # Pending at the bank: scheduled, and not counted as done.
    assert by_name["Parcela Alagoas"].status == "scheduled"
    assert guesses["Parcela Alagoas"].transaction_id == scheduled.id
    assert guesses["Parcela Alagoas"].pending
    assert by_name["Parcela Reserva"].status == "upcoming" and by_name["Parcela Reserva"].guess is None
    assert detail.actual == Decimal("3756.48")


@pytest.mark.asyncio
async def test_a_transaction_far_in_amount_or_date_is_not_guessed(session):
    user_id, ws, checking, _, _ = await _workspace(session)
    homes = _category(user_id, ws, "Homes")
    session.add(homes)
    rent = _recurring(user_id, ws, checking, homes, "Rent", "1000.00", 5)
    session.add(rent)
    session.add(_tx(user_id, ws, checking, "RENT", "1100.00", MONTH.replace(day=5), category_id=homes.id))
    session.add(_tx(user_id, ws, checking, "RENT", "1000.00", MONTH.replace(day=25), category_id=homes.id))
    await session.commit()

    detail = await build_category_detail(session, ws.id, homes.id, MONTH, reference_date=MONTH.replace(day=28))

    [item] = detail.expected
    assert (item.status, item.guess) == ("late", None)


@pytest.mark.asyncio
async def test_linking_by_hand_turns_the_guess_into_a_link(client: AsyncClient, auth_headers, test_account, test_transactions, session):
    source = test_transactions[0]
    payload = {
        "description": "Gym", "amount": 50, "currency": "BRL", "type": "debit", "frequency": "monthly",
        "start_date": str(source.date), "account_id": str(test_account.id),
    }
    created = await client.post("/api/recurring-transactions", json=payload, headers=auth_headers)
    assert created.status_code == 201
    recurring = created.json()
    next_before = recurring["next_occurrence"]

    linked = await client.post(
        f"/api/recurring-transactions/{recurring['id']}/link",
        json={"transaction_id": str(source.id), "occurrence_date": next_before},
        headers=auth_headers,
    )
    assert linked.status_code == 200
    assert linked.json()["next_occurrence"] > next_before
    await session.refresh(source)
    assert source.recurring_transaction_id == uuid.UUID(recurring["id"])

    other = await client.post(
        "/api/recurring-transactions", json={**payload, "description": "Other"}, headers=auth_headers
    )
    taken = await client.post(
        f"/api/recurring-transactions/{other.json()['id']}/link",
        json={"transaction_id": str(source.id)},
        headers=auth_headers,
    )
    assert taken.status_code == 409
    missing = await client.post(
        f"/api/recurring-transactions/{recurring['id']}/link",
        json={"transaction_id": str(uuid.uuid4())},
        headers=auth_headers,
    )
    assert missing.status_code == 404


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "refund_line",
    ["BOOK APP SAO PAULO BRA", "Estorno BOOK APP"],
)
async def test_a_refund_takes_out_the_charge_it_names_not_an_older_one_of_the_same_amount(session, refund_line):
    user_id, ws, _, _, card = await _workspace(session)
    fuel = _category(user_id, ws, "Fuel")
    apps = _category(user_id, ws, "Apps")
    session.add_all([fuel, apps])
    session.add(_card_tx(user_id, ws, card, "CORNER GAS STATION", "50.00", MONTH, category_id=fuel.id))
    later = MONTH + timedelta(days=4)
    session.add(_card_tx(user_id, ws, card, "BOOK APP SAO PAULO BRA", "50.00", later, category_id=apps.id))
    session.add(_card_tx(user_id, ws, card, refund_line, "50.00", later, type="credit"))
    await session.commit()

    report = await build_budget_report(session, ws.id, reference_date=TODAY)

    [month] = report.months
    assert {line.category_name for line in month.lines} == {"Fuel"}
    assert month.unbudgeted_outflow == Decimal("50.00")


@pytest.mark.asyncio
async def test_a_card_fee_and_its_refund_leave_the_report_together(session):
    user_id, ws, _, _, card = await _workspace(session)
    fee = _category(user_id, ws, "Card fee")
    refund = _category(user_id, ws, "Refund")
    dining = _category(user_id, ws, "Dining")
    session.add_all([fee, refund, dining])
    session.add(_card_tx(user_id, ws, card, "TARIFA ANUIDADE", "98.00", MONTH, category_id=fee.id))
    session.add(_card_tx(user_id, ws, card, "ESTORNO TARIFA ANUIDADE", "98.00", MONTH, type="credit", category_id=refund.id))
    session.add(_card_tx(user_id, ws, card, "PIZZA", "80.00", MONTH, category_id=dining.id))
    await session.commit()

    report = await build_budget_report(session, ws.id, reference_date=TODAY)

    [month] = report.months
    assert {line.category_name for line in month.lines} == {"Dining"}
    assert month.unbudgeted_outflow == Decimal("80.00")
