"""Installment purchases still being paid, what they commit ahead, and loans."""
import uuid
from datetime import date, timedelta
from decimal import Decimal

import pytest
from httpx import AsyncClient

from app.core.app_clock import app_today
from app.services.cash_plan_service import _Card, projected_card_installments
from app.services.installment_overview_service import installment_overview
from app.services.loan_schedule import add_months
from tests.test_card_recurring import _card_workspace, _tx

TODAY = date(2026, 12, 10)


def _parcel(user_id, ws, card, description, amount, number, total, charged_on, bought_on, **kw):
    kw.setdefault("installment_total_amount", Decimal(amount) * total)
    return _tx(
        user_id, ws, card, description, amount, charged_on,
        installment_number=number, total_installments=total, installment_purchase_date=bought_on, **kw,
    )


@pytest.mark.asyncio
async def test_a_synced_purchase_projects_its_remaining_installments(session):
    user_id, ws, card, _ = await _card_workspace(session)
    bought = date(2026, 5, 3)
    # Installments 6, 7 and 8 of 10 seen so far, one a month.
    for n, charged in ((6, date(2026, 10, 3)), (7, date(2026, 11, 3)), (8, date(2026, 12, 3))):
        session.add(_parcel(user_id, ws, card, f"MACBOOK AVAAZ {n:02d}/10", "1358.00", n, 10, charged, bought))
    await session.commit()

    result = await installment_overview(session, ws.id, reference_date=TODAY)

    [purchase] = result.purchases
    assert purchase.description == "MACBOOK AVAAZ"
    assert (purchase.paid_installments, purchase.total_installments) == (8, 10)
    assert purchase.ends_on == date(2027, 2, 3)
    assert purchase.remaining_amount == Decimal("2716.00")
    assert purchase.monthly_amount == Decimal("1358.00")
    committed = {m.month: m.amount for m in result.committed_by_month}
    assert list(committed) == [date(2027, m, 1) for m in range(1, 7)]
    assert committed[date(2027, 1, 1)] == Decimal("1358.00")
    assert committed[date(2027, 2, 1)] == Decimal("1358.00")
    assert committed[date(2027, 3, 1)] == Decimal("0.00")
    assert result.remaining_total == Decimal("2716.00")
    assert result.last_ends_on == date(2027, 2, 3)


@pytest.mark.asyncio
async def test_a_manual_series_uses_its_own_future_rows(session):
    user_id, ws, card, _ = await _card_workspace(session)
    series = uuid.uuid4()
    for n in range(1, 4):
        charged = add_months(date(2026, 11, 20), n - 1)
        session.add(_parcel(
            user_id, ws, card, "SOFA", "300.00", n, 3, charged, date(2026, 11, 20), installment_series_id=series,
        ))
    await session.commit()

    [purchase] = (await installment_overview(session, ws.id, reference_date=TODAY)).purchases

    assert (purchase.paid_installments, purchase.total_installments) == (1, 3)
    assert purchase.ends_on == date(2027, 1, 20)
    assert purchase.remaining_amount == Decimal("600.00")
    # The charged one is not left to bill: the count matches the amount.
    assert purchase.uncharged_amount == Decimal("600.00")
    assert purchase.uncharged_count == 2


@pytest.mark.asyncio
async def test_installments_that_a_bank_describes_differently_stay_one_purchase(session):
    user_id, ws, card, _ = await _card_workspace(session)
    # Nothing but the brand, the count and the charge months tie these rows together:
    # different purchase dates, totals and cents on the first installment.
    session.add(_parcel(user_id, ws, card, "VIVARA LOJAVIVAR", "109.32", 1, 7, date(2026, 11, 8), date(2026, 11, 8)))
    session.add(_parcel(user_id, ws, card, "VIVARA LOJAVIVAR", "109.28", 2, 7, date(2026, 12, 9), date(2026, 10, 30),
                        installment_total_amount=None))
    await session.commit()

    [purchase] = (await installment_overview(session, ws.id, reference_date=TODAY)).purchases

    assert (purchase.paid_installments, purchase.total_installments) == (2, 7)
    assert purchase.ends_on == date(2027, 5, 9)


@pytest.mark.asyncio
async def test_a_purchase_the_bank_renamed_midway_is_not_counted_twice(session):
    user_id, ws, card, _ = await _card_workspace(session)
    bought = date(2026, 9, 10)
    # Installments 1 and 2 print the venue, the 3rd the merchant's company name.
    session.add(_parcel(user_id, ws, card, "Punta Caio & Shay ", "1140.76", 1, 12, date(2026, 9, 10), bought))
    session.add(_parcel(user_id, ws, card, "Punta Caio & Shay", "1140.76", 2, 12, date(2026, 10, 13), bought))
    session.add(_parcel(user_id, ws, card, "DECOLAR COM LTDA", "1140.76", 3, 12, date(2026, 11, 10), bought))
    await session.commit()

    overview = await installment_overview(session, ws.id, reference_date=TODAY)

    [purchase] = overview.purchases
    assert (purchase.paid_installments, purchase.total_installments) == (3, 12)
    assert purchase.remaining_amount == Decimal("1140.76") * 9


@pytest.mark.asyncio
async def test_two_shops_with_the_same_count_and_price_on_one_day_stay_two_purchases(session):
    user_id, ws, card, _ = await _card_workspace(session)
    # Both are installment 2 of 12: the same number twice means two purchases.
    session.add(_parcel(user_id, ws, card, "PADARIA CENTRAL", "100.00", 2, 12, date(2026, 12, 1), date(2026, 11, 1)))
    session.add(_parcel(user_id, ws, card, "LIVRARIA CULTURA", "100.00", 2, 12, date(2026, 12, 1), date(2026, 11, 1)))
    await session.commit()

    purchases = (await installment_overview(session, ws.id, reference_date=TODAY)).purchases

    assert len(purchases) == 2


@pytest.mark.asyncio
async def test_the_same_brand_bought_in_two_different_months_stays_two_purchases(session):
    user_id, ws, card, _ = await _card_workspace(session)
    session.add(_parcel(user_id, ws, card, "APPLE.COM/BR", "133.25", 5, 12, date(2026, 12, 5), date(2026, 8, 5)))
    session.add(_parcel(user_id, ws, card, "APPLE.COM/BR", "133.25", 1, 12, date(2026, 12, 5), date(2026, 12, 5)))
    await session.commit()

    purchases = (await installment_overview(session, ws.id, reference_date=TODAY)).purchases

    assert sorted(p.paid_installments for p in purchases) == [1, 5]


@pytest.mark.asyncio
async def test_a_paid_off_purchase_and_other_workspaces_are_left_out(session):
    user_id, ws, card, _ = await _card_workspace(session)
    other_user, other_ws, other_card, _ = await _card_workspace(session)
    session.add(_parcel(user_id, ws, card, "TV 10/10", "100.00", 10, 10, date(2026, 12, 1), date(2026, 3, 1)))
    session.add(_parcel(other_user, other_ws, other_card, "BIKE 1/5", "50.00", 1, 5, date(2026, 12, 1), date(2026, 12, 1)))
    await session.commit()

    result = await installment_overview(session, ws.id, reference_date=TODAY)

    assert result.purchases == []
    assert result.remaining_total == 0
    assert result.last_ends_on is None


@pytest.mark.asyncio
async def test_a_purchase_whose_installments_stopped_coming_was_paid_off(session):
    user_id, ws, card, _ = await _card_workspace(session)
    bought = date(2026, 6, 5)
    # A TV in 10: installments 1 to 3 came, then the bank charged the rest at
    # once and no installment came again, while the card kept being used.
    for n, charged in ((1, date(2026, 6, 5)), (2, date(2026, 7, 5)), (3, date(2026, 8, 5))):
        session.add(_parcel(user_id, ws, card, f"TV LOJA {n:02d}/10", "300.00", n, 10, charged, bought))
    session.add(_tx(user_id, ws, card, "MERCADO", "180.00", date(2026, 12, 2)))
    # A purchase still running next to it stays.
    for n, charged in ((4, date(2026, 11, 8)), (5, date(2026, 12, 8))):
        session.add(_parcel(user_id, ws, card, f"SOFA {n:02d}/6", "500.00", n, 6, charged, date(2026, 8, 8)))
    await session.commit()

    result = await installment_overview(session, ws.id, reference_date=TODAY)

    assert [p.description for p in result.purchases] == ["SOFA"]
    assert result.remaining_total == Decimal("500.00")
    # The card bills ahead (the cash plan) no longer wait for the TV's installments.
    ahead = await projected_card_installments(session, ws.id, {card.id: _Card(card)}, TODAY)
    assert [(i.row.description, i.number) for i in ahead] == [("SOFA 05/6", 6)]


@pytest.mark.asyncio
async def test_a_card_that_stopped_syncing_keeps_its_purchases(session):
    user_id, ws, card, _ = await _card_workspace(session)
    # Nothing at all came from the card since September: the sync stopped,
    # not the purchase, so its installments are still ahead.
    for n, charged in ((1, date(2026, 8, 5)), (2, date(2026, 9, 5))):
        session.add(_parcel(user_id, ws, card, f"TV LOJA {n:02d}/10", "300.00", n, 10, charged, date(2026, 8, 5)))
    await session.commit()

    result = await installment_overview(session, ws.id, reference_date=TODAY)

    [purchase] = result.purchases
    assert purchase.description == "TV LOJA"


@pytest.mark.asyncio
async def test_two_purchases_from_one_store_stay_apart(session):
    user_id, ws, card, _ = await _card_workspace(session)
    session.add(_parcel(user_id, ws, card, "MERCADOLIVRE*A 2/12", "118.00", 2, 12, date(2026, 12, 1), date(2026, 11, 1)))
    session.add(_parcel(user_id, ws, card, "MERCADOLIVRE*B 1/3", "40.00", 1, 3, date(2026, 12, 2), date(2026, 12, 2)))
    await session.commit()

    purchases = (await installment_overview(session, ws.id, reference_date=TODAY)).purchases

    assert sorted((p.paid_installments, p.total_installments) for p in purchases) == [(1, 3), (2, 12)]


@pytest.mark.asyncio
async def test_the_route_lists_a_configured_loan(client: AsyncClient, auth_headers):
    first_payment = add_months(app_today().replace(day=1), -2).replace(day=10)
    created = await client.post("/api/accounts", headers=auth_headers, json={
        "name": "Crédito imobiliário", "type": "loan", "balance": 10000,
        "loan_kind": "mortgage", "loan_original_amount": 10000, "loan_interest_rate": 1,
        "loan_rate_period": "monthly", "loan_term_months": 12, "loan_amortization": "price",
        "loan_first_payment_date": first_payment.isoformat(),
    })
    assert created.status_code == 201, created.text

    response = await client.get("/api/forecast/installments", headers=auth_headers)

    assert response.status_code == 200, response.text
    [loan] = response.json()["loans"]
    assert loan["name"] == "Crédito imobiliário"
    assert loan["total_payments"] == 12
    assert loan["monthly_payment"] > 0
    assert date.fromisoformat(loan["payoff_date"]) > app_today() - timedelta(days=1)


@pytest.mark.asyncio
async def test_a_card_line_with_only_a_text_mark_is_an_installment_purchase(session):
    # Some connectors (C6) send no installment metadata, only "LOJA 03/10".
    user_id, ws, card, _ = await _card_workspace(session)
    for n, charged in ((3, date(2026, 10, 5)), (4, date(2026, 11, 5)), (5, date(2026, 12, 5))):
        session.add(_tx(user_id, ws, card, f"LOJA EXEMPLO {n:02d}/10", "200.00", charged))
    await session.commit()

    result = await installment_overview(session, ws.id, reference_date=TODAY)

    [purchase] = result.purchases
    assert purchase.description == "LOJA EXEMPLO"
    assert (purchase.paid_installments, purchase.total_installments) == (5, 10)
    assert purchase.remaining_amount == Decimal("1000.00")
    assert purchase.ends_on == date(2027, 5, 5)


@pytest.mark.asyncio
async def test_remaining_installments_are_summed_by_category(session):
    from app.models.category import Category

    user_id, ws, card, _ = await _card_workspace(session)
    cat = Category(id=uuid.uuid4(), user_id=user_id, workspace_id=ws.id, name="Casa", icon="home", color="#000000")
    session.add(cat)
    await session.flush()
    for name, amount, category in (("SOFA", "300.00", cat.id), ("TENIS", "100.00", cat.id), ("CURSO", "50.00", None)):
        session.add(_parcel(user_id, ws, card, f"{name} 01/04", amount, 1, 4, date(2026, 12, 3), date(2026, 12, 3), category_id=category))
    await session.commit()

    result = await installment_overview(session, ws.id, reference_date=TODAY)

    by = {c.category_id: c for c in result.by_category}
    assert (by[cat.id].purchase_count, by[cat.id].monthly_amount, by[cat.id].remaining_amount) == (
        2, Decimal("400.00"), Decimal("1200.00"),
    )
    assert (by[None].purchase_count, by[None].remaining_amount) == (1, Decimal("150.00"))
    assert result.by_category[0].category_id == cat.id


@pytest.mark.asyncio
async def test_two_purchases_of_one_shop_and_count_stay_two(session):
    # Two pharmacy buys in 2x on the same day, and a price off by a cent between installments.
    user_id, ws, card, _ = await _card_workspace(session)
    bought = date(2026, 12, 3)
    session.add(_parcel(user_id, ws, card, "FARMACIA UBATUBA", "76.48", 1, 2, bought, bought))
    session.add(_parcel(user_id, ws, card, "FARMACIA UBATUBA", "84.42", 1, 2, bought, bought))
    for n, charged, amount in ((1, date(2026, 10, 6), "115.79"), (2, date(2026, 11, 6), "115.78")):
        session.add(_parcel(user_id, ws, card, "GIBA SERV INTELIGENTES", amount, n, 5, charged, date(2026, 10, 6)))
    await session.commit()

    result = await installment_overview(session, ws.id, reference_date=TODAY)

    by_name = sorted((p.description, p.installment_amount) for p in result.purchases)
    assert by_name == [
        ("FARMACIA UBATUBA", Decimal("76.48")),
        ("FARMACIA UBATUBA", Decimal("84.42")),
        ("GIBA SERV INTELIGENTES", Decimal("115.78")),
    ]


@pytest.mark.asyncio
async def test_a_renamed_purchase_carries_its_display_name(session):
    from app.services import display_name_service

    user_id, ws, card, _ = await _card_workspace(session)
    session.add(_parcel(user_id, ws, card, "MP*MERCADOLIVRE 05/10", "1358.00", 5, 10, date(2026, 12, 3), date(2026, 8, 3)))
    await session.commit()
    [purchase] = (await installment_overview(session, ws.id, reference_date=TODAY)).purchases
    assert purchase.display_name is None

    await display_name_service.set_name(session, ws.id, "installment", purchase.key, "  Macbook   da Ana ")
    [renamed] = (await installment_overview(session, ws.id, reference_date=TODAY)).purchases
    assert renamed.display_name == "Macbook da Ana"

    await display_name_service.set_name(session, ws.id, "installment", purchase.key, "  ")
    [cleared] = (await installment_overview(session, ws.id, reference_date=TODAY)).purchases
    assert cleared.display_name is None


@pytest.mark.asyncio
async def test_purchases_alike_in_brand_count_and_day_get_keys_of_their_own(session):
    # Three dresses from one shop, in 12x, bought on one day: a shared key made
    # the list repeat one row and lose the others when the order changed.
    user_id, ws, card, _ = await _card_workspace(session)
    bought = date(2026, 12, 3)
    for amount in ("416.66", "250.00", "166.66"):
        session.add(_parcel(user_id, ws, card, "VESTIDO SHAY", amount, 1, 12, bought, bought))
    await session.commit()

    result = await installment_overview(session, ws.id, reference_date=TODAY)

    assert len(result.purchases) == 3
    keys = [p.key for p in result.purchases]
    assert len(set(keys)) == 3
    # The first keeps the plain key, so a name already given to it stays.
    assert sum("#" not in k for k in keys) == 1


@pytest.mark.asyncio
async def test_an_installment_charged_in_december_that_is_due_in_january_is_still_owed(session):
    user_id, ws, card, _ = await _card_workspace(session)
    bought = date(2026, 1, 7)
    # Installments 10 and 11 were paid on their bills; the 12th, charged on Dec 7,
    # closes into the bill due in January.
    for n, charged, due in (
        (10, date(2026, 10, 7), date(2026, 11, 7)),
        (11, date(2026, 11, 7), date(2026, 12, 7)),
        (12, date(2026, 12, 7), date(2027, 1, 7)),
    ):
        tx = _parcel(user_id, ws, card, "ALEXANDRINA BRIDAL BOU", "416.66", n, 12, charged, bought)
        tx.effective_date = due
        session.add(tx)
    await session.commit()

    result = await installment_overview(session, ws.id, reference_date=TODAY)

    [purchase] = result.purchases  # not finished: the last bill is still to be paid
    assert (purchase.paid_installments, purchase.total_installments) == (11, 12)
    assert purchase.ends_on == date(2027, 1, 7)
    assert purchase.remaining_amount == Decimal("416.66")
    committed = {m.month: m.amount for m in result.committed_by_month}
    assert committed[date(2027, 1, 1)] == Decimal("416.66")
    assert result.last_ends_on == date(2027, 1, 7)


def _closing_on_28(card):
    card.statement_close_day = 28
    card.payment_due_day = 10
    return {card.id: _Card(card)}


def _on_bill(tx, due):
    tx.effective_date = due
    return tx


@pytest.mark.asyncio
async def test_a_late_installment_stays_on_the_open_bill_and_the_rest_follow(session):
    user_id, ws, card, _ = await _card_workspace(session)
    cards = _closing_on_28(card)
    bought = date(2026, 7, 11)
    # Vivara 2/7 billed on 11/10 (bill due 10/11); 3/7 should have come on
    # 11/11 for the bill due 10/12, which is closed, and did not. The card kept
    # charging, so it was not paid off.
    for n, charged, due in ((1, date(2026, 9, 11), date(2026, 10, 10)), (2, date(2026, 10, 11), date(2026, 11, 10))):
        session.add(_on_bill(_parcel(user_id, ws, card, f"VIVARA {n:02d}/7", "109.28", n, 7, charged, bought), due))
    session.add(_tx(user_id, ws, card, "MERCADO", "50.00", date(2026, 12, 5)))
    await session.commit()

    ahead = await projected_card_installments(session, ws.id, cards, TODAY)

    # TODAY is 10/12 with close 28: the open bill is due 10/01. 3/7 is late
    # and waits there; the next ones take one bill each after it.
    assert [(i.number, i.bill_due, i.late) for i in ahead] == [
        (3, date(2027, 1, 10), True),
        (4, date(2027, 2, 10), False),
        (5, date(2027, 3, 10), False),
        (6, date(2027, 4, 10), False),
        (7, date(2027, 5, 10), False),
    ]
    assert len({i.bill_due for i in ahead}) == len(ahead)


@pytest.mark.asyncio
async def test_the_next_installment_follows_the_bill_of_the_previous_one(session):
    user_id, ws, card, _ = await _card_workspace(session)
    cards = _closing_on_28(card)
    # Chronos 7/12 was billed on 30/11, past the close, so the bank put it on
    # the bill due 10/01. 8/12 follows on the bill due 10/02, not on the same
    # one the purchase date would give.
    session.add(_on_bill(
        _parcel(user_id, ws, card, "CHRONOS 07/12", "1118.86", 7, 12, date(2026, 11, 30), date(2026, 5, 30)),
        date(2027, 1, 10),
    ))
    session.add(_tx(user_id, ws, card, "MERCADO", "50.00", date(2026, 12, 5)))
    await session.commit()

    ahead = await projected_card_installments(session, ws.id, cards, TODAY)

    assert [(i.number, i.bill_due) for i in ahead[:3]] == [
        (8, date(2027, 2, 10)),
        (9, date(2027, 3, 10)),
        (10, date(2027, 4, 10)),
    ]
    assert not any(i.late for i in ahead)


@pytest.mark.asyncio
async def test_a_refunded_purchase_stops_projecting(session):
    user_id, ws, card, _ = await _card_workspace(session)
    cards = _closing_on_28(card)
    session.add(_on_bill(
        _parcel(user_id, ws, card, "FONE LOJA 02/6", "200.00", 2, 6, date(2026, 11, 11), date(2026, 10, 11)),
        date(2026, 12, 10),
    ))
    session.add(_tx(user_id, ws, card, "ESTORNO FONE LOJA", "200.00", date(2026, 12, 2), type="credit"))
    await session.commit()

    assert await projected_card_installments(session, ws.id, cards, TODAY) == []


@pytest.mark.asyncio
async def test_a_credit_smaller_than_the_installment_does_not_cancel_it(session):
    user_id, ws, card, _ = await _card_workspace(session)
    cards = _closing_on_28(card)
    session.add(_on_bill(
        _parcel(user_id, ws, card, "FONE LOJA 02/6", "200.00", 2, 6, date(2026, 11, 11), date(2026, 10, 11)),
        date(2026, 12, 10),
    ))
    session.add(_tx(user_id, ws, card, "DESCONTO FONE LOJA", "20.00", date(2026, 12, 2), type="credit"))
    await session.commit()

    assert len(await projected_card_installments(session, ws.id, cards, TODAY)) == 4
