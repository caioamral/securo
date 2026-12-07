"""Installment purchases still being paid, what they commit ahead, and loans."""
import uuid
from datetime import date, timedelta
from decimal import Decimal

import pytest
from httpx import AsyncClient

from app.core.app_clock import app_today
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
