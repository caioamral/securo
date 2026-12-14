"""A card statement imported from a file prints a line without the city and
country the bank's sync adds ("AZOS SEGUROS*AZOS SEGU" against
"AZOS SEGUROS*AZOS SEGU RECIFE BRA"). Both are one seller, so the plan still
reads as one subscription (the real lines of a plan that disappeared after an
import of old bills)."""
from datetime import date
from decimal import Decimal

import pytest

from app.models.transaction import Transaction
from app.schemas.forecast import CardRecurringKindEnum
from app.services.card_recurring_service import _sellers, detect_card_recurring
from tests.test_card_recurring import _card_workspace, _tx

TODAY = date(2026, 12, 14)
CITY = "       RECIFE        BRA"


def test_a_line_cut_short_is_the_same_seller():
    def rows(*lines):
        return [(Transaction(description=line), Decimal("1")) for line in lines]

    assert len(_sellers(rows("AZOS SEGUROS*AZOS SEGU RECIFE        BRA", "AZOS SEGUROS*AZOS SEGU"))) == 1
    # Two different sellers of one marketplace stay two.
    assert len(_sellers(rows("MERCADOLIVRE*ACME TOOLS", "MERCADOLIVRE*BETA STORE"))) == 2
    # A name that only begins with another's letters is not that seller.
    assert len(_sellers(rows("MERCADOLIVRE*ACME", "MERCADOLIVRE*ACMEX"))) == 2


@pytest.mark.asyncio
async def test_a_plan_with_imported_lines_among_the_synced_ones_is_still_a_subscription(session):
    user_id, ws, card, _ = await _card_workspace(session)
    months = [(2025, 12), *[(2026, m) for m in range(1, 12)]]
    for year, month in months:
        imported = (year, month) in {(2025, 12), (2026, 9)}
        name = "AZOS SEGUROS*AZOS SEGU" if imported else f"AZOS SEGUROS*AZOS SEGU{CITY}"
        amount = "270.18" if (year, month) == (2026, 11) else "250.40"
        tx = _tx(user_id, ws, card, name, amount, date(year, month, 5))
        tx.source = "import" if imported else "sync"
        session.add(tx)
    await session.commit()

    result = await detect_card_recurring(session, ws.id, reference_date=TODAY)

    azos = [i for i in result.items if i.brand == "azos"]
    assert [i.kind for i in azos] == [CardRecurringKindEnum.SUBSCRIPTION]
    assert azos[0].last_amount == Decimal("270.18")


@pytest.mark.asyncio
async def test_three_plans_of_one_brand_each_with_a_price_change_and_imported_lines(session):
    user_id, ws, card, _ = await _card_workspace(session)
    plans = {
        10: [("43.82", range(3, 8)), ("45.85", range(8, 13))],
        11: [("31.92", range(3, 13))],
        21: [("37.82", range(2, 7)), ("39.60", range(7, 12))],
    }
    for day, steps in plans.items():
        for amount, months in steps:
            for month in months:
                imported = month == 9
                name = "PETLOVE SAUD*PETLOVE S" if imported else "PETLOVE SAUD*PETLOVE S SAO PAULO     BRA"
                tx = _tx(user_id, ws, card, name, amount, date(2026, month, day))
                tx.source = "import" if imported else "sync"
                session.add(tx)
    await session.commit()

    result = await detect_card_recurring(session, ws.id, reference_date=TODAY)

    subs = [i for i in result.items if i.brand == "petlove" and i.kind == CardRecurringKindEnum.SUBSCRIPTION]
    assert sorted(i.last_amount for i in subs) == [Decimal("31.92"), Decimal("39.60"), Decimal("45.85")]
    assert not any(i.brand == "petlove" and i.kind == CardRecurringKindEnum.HABIT for i in result.items)


@pytest.mark.asyncio
async def test_a_plan_that_stepped_up_and_down_with_one_seller_shows_in_the_report(session):
    user_id, ws, card, _ = await _card_workspace(session)
    for amount, when, imported in (
        ("29.00", date(2026, 9, 9), True),
        ("65.00", date(2026, 10, 9), False),
        ("65.00", date(2026, 11, 9), False),
        ("38.00", date(2026, 12, 9), False),
    ):
        name = "EFI*CAIO CESAR OLIVEIR" if imported else "EFI*CAIO CESAR OLIVEIR RIO DE JANEIR BRA"
        tx = _tx(user_id, ws, card, name, amount, when)
        tx.source = "import" if imported else "sync"
        session.add(tx)
    await session.commit()

    result = await detect_card_recurring(session, ws.id, reference_date=TODAY)

    efi = [i for i in result.items if i.brand == "efi"]
    assert [(i.kind, i.last_amount) for i in efi] == [(CardRecurringKindEnum.SUBSCRIPTION, Decimal("38.00"))]
