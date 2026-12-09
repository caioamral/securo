"""Each card bill opened: installments, subscriptions and one-off purchases by category."""
import uuid
from datetime import date
from decimal import Decimal

import pytest
from httpx import AsyncClient

from app.models.account import Account
from app.models.category import Category
from app.models.credit_card_bill import CreditCardBill
from app.models.workspace import Workspace
from app.services.card_bill_report_service import CardNotFound, build_card_bills
from app.services.credit_card_service import compute_effective_date
from tests.test_card_recurring import _tx

CLOSE_DAY, DUE_DAY = 3, 10
# The open bill closes on Dec 3 and is due on Dec 10; it took purchases from Nov 3.
TODAY = date(2026, 11, 20)
OPEN_DUE = date(2026, 12, 10)


async def _workspace(session, cards=("Card",)):
    user_id = uuid.uuid4()
    ws = Workspace(id=uuid.uuid4(), name="Bills WS", default_currency="BRL")
    session.add(ws)
    accounts = [
        Account(
            id=uuid.uuid4(), user_id=user_id, workspace_id=ws.id, name=name, type="credit_card",
            balance=Decimal("0"), currency="BRL", statement_close_day=CLOSE_DAY, payment_due_day=DUE_DAY,
        )
        for name in cards
    ]
    session.add_all(accounts)
    await session.flush()
    return user_id, ws, accounts


def _card_tx(user_id, ws, card, description, amount, charged_on, **kw):
    tx = _tx(user_id, ws, card, description, amount, charged_on, **kw)
    tx.effective_date = compute_effective_date(charged_on, CLOSE_DAY, DUE_DAY)
    return tx


@pytest.mark.asyncio
async def test_the_open_bill_splits_installments_subscriptions_and_one_offs(session):
    user_id, ws, [card] = await _workspace(session)
    food = Category(id=uuid.uuid4(), user_id=user_id, workspace_id=ws.id, name="Food")
    fun = Category(id=uuid.uuid4(), user_id=user_id, workspace_id=ws.id, name="Fun")
    session.add_all([food, fun])
    add = session.add
    # An installment purchase: 1 on the last bill, 2 on this one, 3 on the next.
    add(_card_tx(user_id, ws, card, "MAGAZINE 1/6", "300.00", date(2026, 10, 19)))
    add(_card_tx(user_id, ws, card, "MAGAZINE 2/6", "300.00", date(2026, 11, 19)))
    # A subscription already charged on this bill...
    for month in range(7, 12):
        add(_card_tx(user_id, ws, card, "NETFLIX.COM", "44.90", date(2026, month, 5), category_id=fun.id))
    # ...and one whose next charge (Nov 25) comes before the close.
    for month in range(7, 11):
        add(_card_tx(user_id, ws, card, "EBN*SPOTIFY", "21.90", date(2026, month, 25), category_id=fun.id))
    # A purchase, a refund, and the payment of the last bill, which is no line.
    add(_card_tx(user_id, ws, card, "PADARIA BOM PAO", "50.00", date(2026, 11, 10), category_id=food.id))
    add(_card_tx(user_id, ws, card, "ESTORNO PADARIA", "10.00", date(2026, 11, 15), type="credit", category_id=food.id))
    add(_card_tx(user_id, ws, card, "PAGAMENTO DE FATURA", "500.00", date(2026, 11, 10), type="credit"))
    await session.commit()

    report = await build_card_bills(session, ws.id, reference_date=TODAY)

    bill = report.bill
    assert report.account_id == card.id
    assert bill.due_date == OPEN_DUE and bill.status == "open"
    assert bill.period_start == date(2026, 11, 3) and bill.close_date == date(2026, 12, 3)
    t = bill.totals
    assert t.installments_charged == Decimal("300.00")
    assert t.installments_upcoming == Decimal("0.00")
    assert t.subscriptions_charged == Decimal("44.90")
    assert t.subscriptions_upcoming == Decimal("21.90")
    assert t.one_off == Decimal("50.00")
    assert t.credits == Decimal("-10.00")
    assert bill.charged_total == Decimal("384.90")
    assert bill.upcoming_total == Decimal("21.90")
    assert bill.projected_total == Decimal("406.80")

    [installment] = [ln for ln in bill.lines if ln.kind == "installment"]
    assert (installment.description, installment.installment_number, installment.total_installments) == ("MAGAZINE", 2, 6)

    by_cat = {c.category_id: c for c in bill.categories}
    assert by_cat[fun.id].subscriptions_charged == Decimal("44.90")
    assert by_cat[fun.id].subscriptions_upcoming == Decimal("21.90")
    assert by_cat[food.id].one_off == Decimal("50.00") and by_cat[food.id].total == Decimal("40.00")

    # The next bill already expects installment 3 and the subscriptions.
    [summary] = [b for b in report.cards[0].bills if b.due_date == date(2027, 1, 10)]
    assert summary.status == "future"
    assert summary.charged_total == Decimal("0.00")
    assert summary.upcoming_total == Decimal("300.00") + Decimal("44.90") + Decimal("21.90")

    future = await build_card_bills(session, ws.id, card.id, date(2027, 1, 10), reference_date=TODAY)
    [next_installment] = [ln for ln in future.bill.lines if ln.kind == "installment"]
    assert next_installment.status == "upcoming" and next_installment.installment_number == 3


@pytest.mark.asyncio
async def test_a_buy_from_a_subscriptions_brand_at_another_price_is_one_off(session):
    user_id, ws, [card] = await _workspace(session)
    for month in range(6, 12):
        session.add(_card_tx(user_id, ws, card, "APPLE.COM/BILL", "19.90", date(2026, month, 8)))
    session.add(_card_tx(user_id, ws, card, "APPLE.COM/BILL", "499.00", date(2026, 11, 12)))
    await session.commit()

    bill = (await build_card_bills(session, ws.id, reference_date=TODAY)).bill

    assert bill.totals.subscriptions_charged == Decimal("19.90")
    assert bill.totals.one_off == Decimal("499.00")


@pytest.mark.asyncio
async def test_closed_bills_are_listed_with_the_banks_total(session):
    user_id, ws, [card] = await _workspace(session)
    session.add(_card_tx(user_id, ws, card, "MERCADO", "120.00", date(2026, 9, 20)))
    session.add(_card_tx(user_id, ws, card, "MERCADO", "80.00", date(2026, 10, 20)))
    session.add(
        CreditCardBill(
            user_id=user_id, workspace_id=ws.id, account_id=card.id, external_id="b1",
            due_date=date(2026, 10, 10), total_amount=Decimal("125.00"),
        )
    )
    await session.commit()

    report = await build_card_bills(session, ws.id, reference_date=TODAY)

    bills = {b.due_date: b for b in report.cards[0].bills}
    assert list(bills) == sorted(bills, reverse=True)
    assert bills[date(2026, 10, 10)].status == "closed"
    assert bills[date(2026, 10, 10)].charged_total == Decimal("120.00")
    assert bills[date(2026, 10, 10)].bank_total == Decimal("125.00")
    assert bills[date(2026, 11, 10)].charged_total == Decimal("80.00")
    assert bills[OPEN_DUE].status == "open"


@pytest.mark.asyncio
async def test_each_card_has_its_own_bills(session):
    user_id, ws, [first, second] = await _workspace(session, cards=("Azul", "Black"))
    session.add(_card_tx(user_id, ws, first, "LOJA A", "10.00", date(2026, 11, 10)))
    session.add(_card_tx(user_id, ws, second, "LOJA B", "70.00", date(2026, 11, 11)))
    await session.commit()

    report = await build_card_bills(session, ws.id, second.id, reference_date=TODAY)

    assert [c.name for c in report.cards] == ["Azul", "Black"]
    assert report.account_id == second.id
    assert [ln.description for ln in report.bill.lines] == ["LOJA B"]
    with pytest.raises(CardNotFound):
        await build_card_bills(session, ws.id, uuid.uuid4(), reference_date=TODAY)


@pytest.mark.asyncio
async def test_the_route_answers_and_refuses_an_unknown_card(client: AsyncClient, auth_headers, test_account):
    response = await client.get("/api/forecast/card-bills", headers=auth_headers)
    assert response.status_code == 200
    assert "cards" in response.json()

    response = await client.get(f"/api/forecast/card-bills?account_id={test_account.id}", headers=auth_headers)
    assert response.status_code == 404
