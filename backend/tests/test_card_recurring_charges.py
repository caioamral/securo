"""Opening a habit lists the purchases it was read from (the Habits screen
shows them only on click)."""
from datetime import date
from decimal import Decimal

import pytest

from app.services.card_recurring_service import detect_card_recurring, item_charges
from tests.test_card_recurring import _card_workspace, _tx

TODAY = date(2026, 12, 14)


@pytest.mark.asyncio
async def test_an_item_lists_its_purchases_newest_first(session):
    user_id, ws, card, _ = await _card_workspace(session)
    for month, amount in ((8, "20.00"), (9, "35.50"), (10, "12.00"), (11, "40.00")):
        session.add(_tx(user_id, ws, card, "PADARIA CENTRAL", amount, date(2026, month, 3 + month)))
    session.add(_tx(user_id, ws, card, "OUTRA COISA", "99.00", date(2026, 11, 2)))
    await session.commit()

    found = await detect_card_recurring(session, ws.id, reference_date=TODAY)
    item = next(i for i in found.items if "PADARIA" in i.merchant_names[0])

    loaded = await item_charges(session, ws.id, item.key)
    assert loaded is not None
    currency, charges = loaded

    assert currency == found.currency
    assert [tx.description for tx, _ in charges] == ["PADARIA CENTRAL"] * 4
    assert [tx.date for tx, _ in charges] == sorted((tx.date for tx, _ in charges), reverse=True)
    assert sum(value for _, value in charges) == Decimal("107.50")


@pytest.mark.asyncio
async def test_an_unknown_key_is_none(session):
    _, ws, _, _ = await _card_workspace(session)
    assert await item_charges(session, ws.id, "nothing:habit") is None
