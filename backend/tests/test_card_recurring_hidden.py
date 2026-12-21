"""A habit or subscription marked "not this" is kept on the server and stays listed (ADR 0210)."""
from datetime import date

import pytest

from app.services import card_recurring_hidden_service
from app.services.card_recurring_service import detect_card_recurring
from tests.test_card_recurring import _card_workspace, _tx

TODAY = date(2026, 12, 15)


async def _habit_workspace(session):
    user_id, ws, card, _ = await _card_workspace(session)
    for month in range(7, 13):
        for day in (3, 9, 15, 22):
            session.add(_tx(user_id, ws, card, "PADARIA ALFA", f"{20 + month + day / 10:.2f}", date(2026, month, day)))
    await session.commit()
    return ws


@pytest.mark.asyncio
async def test_nothing_is_hidden_until_the_person_says_so(session):
    ws = await _habit_workspace(session)
    found = await detect_card_recurring(session, ws.id, reference_date=TODAY)
    assert found.items and not any(i.hidden for i in found.items)


@pytest.mark.asyncio
async def test_a_hidden_item_stays_in_the_list_flagged(session):
    ws = await _habit_workspace(session)
    before = await detect_card_recurring(session, ws.id, reference_date=TODAY)
    key = before.items[0].key
    await card_recurring_hidden_service.set_hidden(session, ws.id, [key, key], True)

    after = await detect_card_recurring(session, ws.id, reference_date=TODAY)

    assert [i.key for i in after.items] == [i.key for i in before.items]
    assert {i.key for i in after.items if i.hidden} == {key}
    # The server's numbers do not move: hiding is a view of the list.
    assert [i.annual_cost for i in after.items] == [i.annual_cost for i in before.items]


@pytest.mark.asyncio
async def test_undoing_it_takes_the_mark_off(session):
    ws = await _habit_workspace(session)
    key = (await detect_card_recurring(session, ws.id, reference_date=TODAY)).items[0].key
    await card_recurring_hidden_service.set_hidden(session, ws.id, [key], True)
    await card_recurring_hidden_service.set_hidden(session, ws.id, [key], False)

    assert await card_recurring_hidden_service.hidden_keys(session, ws.id) == set()


@pytest.mark.asyncio
async def test_the_mark_is_per_workspace(session):
    ws = await _habit_workspace(session)
    other = await _habit_workspace(session)
    key = (await detect_card_recurring(session, ws.id, reference_date=TODAY)).items[0].key
    await card_recurring_hidden_service.set_hidden(session, ws.id, [key], True)

    assert await card_recurring_hidden_service.hidden_keys(session, other.id) == set()


@pytest.mark.asyncio
async def test_api_marks_and_unmarks_and_the_viewer_cannot(client, auth_headers, viewer_auth_headers):
    body = {"keys": ["padaria alfa:habit"], "hidden": True}
    r = await client.put("/api/forecast/card-recurring/hidden", json=body, headers=auth_headers)
    assert r.status_code == 200
    assert r.json() == {"keys": ["padaria alfa:habit"], "hidden": True}

    r = await client.put("/api/forecast/card-recurring/hidden", json={**body, "hidden": False}, headers=auth_headers)
    assert r.status_code == 200 and r.json()["hidden"] is False

    r = await client.put("/api/forecast/card-recurring/hidden", json=body, headers=viewer_auth_headers)
    assert r.status_code == 403

    r = await client.put("/api/forecast/card-recurring/hidden", json={"keys": []}, headers=auth_headers)
    assert r.status_code == 422
