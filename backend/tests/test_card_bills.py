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


def _bill(report):
    """The report's open bill, which these tests expect to exist."""
    assert report.bill is not None
    return report.bill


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

    bill = _bill(report)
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
    [next_installment] = [ln for ln in _bill(future).lines if ln.kind == "installment"]
    assert next_installment.status == "upcoming" and next_installment.installment_number == 3


@pytest.mark.asyncio
async def test_a_buy_from_a_subscriptions_brand_at_another_price_is_one_off(session):
    user_id, ws, [card] = await _workspace(session)
    for month in range(6, 12):
        session.add(_card_tx(user_id, ws, card, "APPLE.COM/BILL", "19.90", date(2026, month, 8)))
    session.add(_card_tx(user_id, ws, card, "APPLE.COM/BILL", "499.00", date(2026, 11, 12)))
    await session.commit()

    bill = _bill(await build_card_bills(session, ws.id, reference_date=TODAY))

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
    assert [ln.description for ln in _bill(report).lines] == ["LOJA B"]
    with pytest.raises(CardNotFound):
        await build_card_bills(session, ws.id, uuid.uuid4(), reference_date=TODAY)


@pytest.mark.asyncio
async def test_the_route_answers_and_refuses_an_unknown_card(client: AsyncClient, auth_headers, test_account):
    response = await client.get("/api/forecast/card-bills", headers=auth_headers)
    assert response.status_code == 200
    assert "cards" in response.json()

    response = await client.get(f"/api/forecast/card-bills?account_id={test_account.id}", headers=auth_headers)
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_a_subscription_charged_while_pending_is_not_expected_again(session):
    user_id, ws, [card] = await _workspace(session)
    for month in range(7, 11):
        session.add(_card_tx(user_id, ws, card, "EBN*SPOTIFY", "21.90", date(2026, month, 25)))
    # Charged early this month and not posted yet: its next charge (Nov 25,
    # counted from the last posted one) would land on the same bill.
    pending = _card_tx(user_id, ws, card, "EBN*SPOTIFY", "21.90", date(2026, 11, 19))
    pending.status = "pending"
    session.add(pending)
    await session.commit()

    bill = _bill(await build_card_bills(session, ws.id, reference_date=TODAY))

    assert bill.totals.subscriptions_charged == Decimal("21.90")
    assert bill.totals.subscriptions_upcoming == Decimal("0.00")


@pytest.mark.asyncio
async def test_a_manual_installment_series_counts_each_installment_once(session):
    user_id, ws, [card] = await _workspace(session)
    series = uuid.uuid4()
    # A manual series has a row for every installment, the future ones included.
    for n, charged_on in enumerate([date(2026, 10, 15), date(2026, 11, 15), date(2026, 12, 15)], start=1):
        session.add(
            _card_tx(
                user_id, ws, card, "SOFA", "400.00", charged_on,
                installment_number=n, total_installments=3, installment_series_id=series,
            )
        )
    await session.commit()

    report = await build_card_bills(session, ws.id, reference_date=TODAY)
    bills = {b.due_date: b for b in report.cards[0].bills}

    assert _bill(report).totals.installments_charged == Decimal("400.00")
    nxt = bills[date(2027, 1, 10)]
    assert (nxt.status, nxt.charged_total, nxt.upcoming_total) == ("future", Decimal("0.00"), Decimal("400.00"))
    future = await build_card_bills(session, ws.id, card.id, date(2027, 1, 10), reference_date=TODAY)
    [line] = _bill(future).lines
    assert (line.status, line.installment_number, line.total_installments) == ("upcoming", 3, 3)
    assert line.transaction_id is not None  # the series' own row, not a projection


@pytest.mark.asyncio
async def test_a_foreign_purchase_counts_what_the_card_charged(session):
    user_id, ws, [card] = await _workspace(session)
    tx = _card_tx(user_id, ws, card, "OPENAI *CHATGPT", "20.00", date(2026, 11, 8))
    tx.currency = "USD"
    tx.amount_account = Decimal("118.40")
    session.add(tx)
    await session.commit()

    report = await build_card_bills(session, ws.id, reference_date=TODAY)

    assert _bill(report).totals.one_off == Decimal("118.40")
    assert report.unconverted_currencies == []


@pytest.mark.asyncio
async def test_a_purchase_on_the_close_day_goes_to_the_next_bill(session):
    user_id, ws, [card] = await _workspace(session)
    session.add(_card_tx(user_id, ws, card, "LOJA FECHAMENTO", "90.00", date(2026, 11, 3)))
    session.add(_card_tx(user_id, ws, card, "LOJA VESPERA", "60.00", date(2026, 11, 2)))
    await session.commit()

    report = await build_card_bills(session, ws.id, reference_date=TODAY)
    bills = {b.due_date: b for b in report.cards[0].bills}

    assert [ln.description for ln in _bill(report).lines] == ["LOJA FECHAMENTO"]
    assert bills[date(2026, 11, 10)].charged_total == Decimal("60.00")


@pytest.mark.asyncio
async def test_ignored_rows_are_left_out(session):
    user_id, ws, [card] = await _workspace(session)
    session.add(_card_tx(user_id, ws, card, "LOJA", "50.00", date(2026, 11, 10)))
    session.add(_card_tx(user_id, ws, card, "DUPLICADA", "50.00", date(2026, 11, 10), is_ignored=True))
    await session.commit()

    bill = _bill(await build_card_bills(session, ws.id, reference_date=TODAY))

    assert [ln.description for ln in bill.lines] == ["LOJA"]


@pytest.mark.asyncio
async def test_a_card_without_cycle_days_follows_the_assumed_cycle(session):
    user_id, ws, [card] = await _workspace(session)
    card.statement_close_day = card.payment_due_day = None
    # Stored as the purchase date, as for any card without cycle days.
    session.add(_tx(user_id, ws, card, "LOJA", "70.00", date(2026, 11, 10)))
    await session.commit()

    report = await build_card_bills(session, ws.id, reference_date=TODAY)

    assert report.cards[0].assumed_cycle is True
    # Closes on the 1st, due on the 10th of the next month.
    assert _bill(report).due_date == date(2026, 12, 10)
    assert _bill(report).close_date == date(2026, 12, 1)
    assert _bill(report).period_start == date(2026, 11, 1)
    assert _bill(report).charged_total == Decimal("70.00")


@pytest.mark.asyncio
async def test_closed_cards_and_other_workspaces_cards_are_not_shown(session):
    user_id, ws, [card, closed] = await _workspace(session, cards=("Ativo", "Encerrado"))
    closed.is_closed = True
    _, other_ws, [foreign] = await _workspace(session, cards=("Alheio",))
    await session.commit()

    report = await build_card_bills(session, ws.id, reference_date=TODAY)

    assert [c.name for c in report.cards] == ["Ativo"]
    for not_ours in (closed.id, foreign.id):
        with pytest.raises(CardNotFound):
            await build_card_bills(session, ws.id, not_ours, reference_date=TODAY)


@pytest.mark.asyncio
async def test_categories_add_up_to_the_bill(session):
    user_id, ws, [card] = await _workspace(session)
    cats = [Category(id=uuid.uuid4(), user_id=user_id, workspace_id=ws.id, name=n) for n in ("A", "B")]
    session.add_all(cats)
    session.add(_card_tx(user_id, ws, card, "LOJA 1/3", "100.00", date(2026, 11, 5), category_id=cats[0].id))
    session.add(_card_tx(user_id, ws, card, "MERCADO", "80.00", date(2026, 11, 6), category_id=cats[1].id))
    session.add(_card_tx(user_id, ws, card, "SEM CATEGORIA", "15.00", date(2026, 11, 7)))
    session.add(_card_tx(user_id, ws, card, "ESTORNO", "5.00", date(2026, 11, 8), type="credit", category_id=cats[1].id))
    await session.commit()

    bill = _bill(await build_card_bills(session, ws.id, reference_date=TODAY))

    for field in ("installments_charged", "one_off", "credits", "total"):
        assert sum(getattr(c, field) for c in bill.categories) == getattr(bill.totals, field)
    assert bill.totals.total == bill.projected_total == Decimal("190.00")
    assert None in {c.category_id for c in bill.categories}


@pytest.mark.asyncio
async def test_a_viewer_reads_a_cards_bills(client: AsyncClient, viewer_auth_headers, test_user, test_workspace, session):
    card = Account(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, name="Cartão", type="credit_card",
        balance=Decimal("0"), currency="BRL", statement_close_day=CLOSE_DAY, payment_due_day=DUE_DAY,
    )
    session.add(card)
    await session.commit()

    response = await client.get(f"/api/forecast/card-bills?account_id={card.id}", headers=viewer_auth_headers)

    assert response.status_code == 200
    body = response.json()
    assert body["account_id"] == str(card.id)
    assert [c["name"] for c in body["cards"]] == ["Cartão"]
    assert body["bill"]["status"] == "open"


@pytest.mark.asyncio
async def test_move_to_next_bill_takes_the_purchase_and_the_later_unlinked_ones(session, client: AsyncClient, auth_headers):
    from sqlalchemy import select

    from app.models.transaction import Transaction

    user_id, ws, [card] = await _workspace(session)
    ws_id = ws.id
    # Close day 3: all four purchases are on the bill due Nov 10, cycle Oct 3 to Nov 2.
    before = _card_tx(user_id, ws, card, "ANTES", "10.00", date(2026, 10, 30))
    first = _card_tx(user_id, ws, card, "CORTE", "20.00", date(2026, 10, 31))
    later = _card_tx(user_id, ws, card, "DEPOIS", "30.00", date(2026, 11, 1))
    linked = _card_tx(user_id, ws, card, "DO BANCO", "40.00", date(2026, 11, 1))
    bank = CreditCardBill(
        user_id=user_id, workspace_id=ws_id, account_id=card.id, external_id="b1",
        due_date=date(2026, 11, 10), total_amount=Decimal("50.00"),
    )
    session.add_all([before, first, later, linked, bank])
    await session.flush()
    linked.bill_id = bank.id
    await session.commit()
    ids = {name: tx.id for name, tx in {"before": before, "first": first, "later": later, "linked": linked}.items()}

    session.expire_all()
    response = await client.post(
        "/api/forecast/card-bills/move-to-next", json={"transaction_id": str(ids["first"])}, headers=auth_headers
    )
    # The caller's own workspace is not the seeded one.
    assert response.status_code == 404

    from app.services.card_bill_report_service import move_to_next_bill

    moved, due = await move_to_next_bill(session, ws_id, ids["first"])
    assert (moved, due) == (2, date(2026, 12, 10))
    rows = {
        r.id: r for r in (await session.execute(select(Transaction).where(Transaction.account_id == card.id))).scalars()
    }
    assert rows[ids["first"]].effective_date == rows[ids["later"]].effective_date == date(2026, 12, 10)
    assert rows[ids["first"]].effective_bill_date == date(2026, 12, 10)
    assert rows[ids["before"]].effective_date == date(2026, 11, 10)
    assert rows[ids["linked"]].effective_date == date(2026, 11, 10) and rows[ids["linked"]].effective_bill_date is None

    report = await build_card_bills(session, ws_id, card.id, date(2026, 12, 10), reference_date=date(2026, 11, 20))
    assert {ln.description for ln in _bill(report).lines} == {"CORTE", "DEPOIS"}


@pytest.mark.asyncio
async def test_move_to_next_bill_refuses_what_is_not_a_card_purchase(session):
    from app.services.card_bill_report_service import NotACardPurchase, move_to_next_bill

    _, ws, _ = await _workspace(session)
    with pytest.raises(NotACardPurchase):
        await move_to_next_bill(session, ws.id, uuid.uuid4())


@pytest.mark.asyncio
async def test_a_fee_and_its_reversal_both_stay_on_the_bill_even_when_the_refund_category_is_left_out_of_reports(session):
    user_id, ws, [card] = await _workspace(session)
    fee = Category(id=uuid.uuid4(), user_id=user_id, workspace_id=ws.id, name="Anuidade")
    refund = Category(
        id=uuid.uuid4(), user_id=user_id, workspace_id=ws.id, name="Estorno", treat_as_transfer=True
    )
    session.add_all([fee, refund])
    session.add(_card_tx(user_id, ws, card, "Tarifa Anuidade Diferenciada", "98.00", date(2026, 11, 10), category_id=fee.id))
    session.add(
        _card_tx(
            user_id, ws, card, "Estorno Tarifa Anuidade Diferenciada", "98.00", date(2026, 11, 10),
            type="credit", category_id=refund.id,
        )
    )
    # A credit that undoes nothing and is left out of reports is still not on the bill.
    session.add(_card_tx(user_id, ws, card, "AJUSTE", "33.00", date(2026, 11, 11), type="credit", category_id=refund.id))
    await session.commit()

    report = await build_card_bills(session, ws.id, reference_date=TODAY)

    amounts = sorted(ln.amount for ln in _bill(report).lines)
    assert amounts == [Decimal("-98.00"), Decimal("98.00")]


@pytest.mark.asyncio
async def test_a_late_installment_waits_on_the_open_bill_and_the_next_follows_it(session):
    user_id, ws, [card] = await _workspace(session)
    # 3/4 should have been charged on Oct 19, for the Nov bill, and did not come.
    session.add(_card_tx(user_id, ws, card, "FONE LOJA 1/4", "200.00", date(2026, 8, 19)))
    session.add(_card_tx(user_id, ws, card, "FONE LOJA 2/4", "200.00", date(2026, 9, 19)))
    await session.commit()

    report = await build_card_bills(session, ws.id, reference_date=TODAY)

    [late] = [ln for ln in _bill(report).lines if ln.kind == "installment"]
    assert (late.status, late.installment_number, late.total_installments) == ("upcoming", 3, 4)
    assert late.date > TODAY and late.amount == Decimal("200.00")
    [next_bill] = [b for b in report.cards[0].bills if b.due_date == date(2027, 1, 10)]
    assert next_bill.upcoming_total == Decimal("200.00")
    future = await build_card_bills(session, ws.id, card.id, date(2027, 1, 10), reference_date=TODAY)
    [last] = [ln for ln in _bill(future).lines if ln.kind == "installment"]
    assert last.installment_number == 4
