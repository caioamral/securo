"""A subscription that got dearer says what it cost before; each item carries its category."""
from datetime import date

import pytest

from app.models.category import Category
from app.services.card_recurring_service import detect_card_recurring
from tests.test_card_recurring import _card_workspace, _tx


@pytest.mark.asyncio
async def test_a_recent_rise_reports_the_old_price_and_a_drop_or_old_rise_does_not(session):
    user_id, ws, card, _ = await _card_workspace(session)
    for m in range(1, 9):
        # Up in June (two months ago), up in August (this month), down in May,
        # and up back in January (too long ago to be news).
        session.add(_tx(user_id, ws, card, "NETFLIX.COM", "39.90" if m < 6 else "55.90", date(2026, m, 17)))
        session.add(_tx(user_id, ws, card, "EBN*SPOTIFY", "21.90" if m < 8 else "34.90", date(2026, m, 2)))
        session.add(_tx(user_id, ws, card, "SMART FIT", "149.90" if m < 5 else "74.90", date(2026, m, 5)))
        session.add(_tx(user_id, ws, card, "MP*MELIMAIS", "19.90" if m < 2 else "24.90", date(2026, m, 14)))
    await session.commit()

    result = await detect_card_recurring(session, ws.id, reference_date=date(2026, 8, 20))

    rises = {i.key: (i.previous_amount and str(i.previous_amount), i.price_changed_on) for i in result.items}
    assert rises == {
        "netflix:monthly": ("39.90", date(2026, 6, 17)),
        "spotify:monthly": ("21.90", date(2026, 8, 2)),
        "smart:monthly": (None, None),
        "melimais:monthly": (None, None),
    }


@pytest.mark.asyncio
async def test_an_item_carries_the_category_of_its_latest_charge(session):
    user_id, ws, card, _ = await _card_workspace(session)
    old = Category(user_id=user_id, workspace_id=ws.id, name="Old")
    streaming = Category(user_id=user_id, workspace_id=ws.id, name="Streaming")
    session.add_all([old, streaming])
    await session.flush()
    for m in range(1, 6):
        category = streaming if m == 5 else old
        session.add(_tx(user_id, ws, card, "NETFLIX.COM", "55.90", date(2026, m, 17), category_id=category.id))
    await session.commit()

    result = await detect_card_recurring(session, ws.id, reference_date=date(2026, 5, 20))

    assert [i.category_id for i in result.items] == [streaming.id]
