"""Two card habits the person counts together are one habit (ADR 0203)."""
from datetime import date

import pytest

from app.schemas.forecast import CardRecurringKindEnum
from app.services import card_recurring_merge_service
from app.services.card_recurring_service import detect_card_recurring
from tests.test_card_recurring import _card_workspace, _tx

TODAY = date(2026, 12, 15)
PADARIA = "padaria alfa"


async def _two_machines(session):
    user_id, ws, card, _ = await _card_workspace(session)
    for month in range(7, 13):
        for day in (3, 9, 15, 22):
            session.add(_tx(user_id, ws, card, "PADARIA ALFA", f"{20 + month + day / 10:.2f}", date(2026, month, day)))
            session.add(_tx(user_id, ws, card, "CONFEITARIA BETA", f"{35 + month * 2 + day / 7:.2f}", date(2026, month, day + 2)))
    await session.commit()
    return ws


def _habits(result):
    return {i.brand: i for i in result.items if i.kind == CardRecurringKindEnum.HABIT}


@pytest.mark.asyncio
async def test_without_a_merge_each_seller_is_its_own_habit(session):
    ws = await _two_machines(session)
    habits = _habits(await detect_card_recurring(session, ws.id, reference_date=TODAY))
    assert {PADARIA, "confeitaria"} <= set(habits)
    assert all(not h.merged for h in habits.values())


@pytest.mark.asyncio
async def test_a_merged_habit_counts_every_purchase_of_both(session):
    ws = await _two_machines(session)
    before = _habits(await detect_card_recurring(session, ws.id, reference_date=TODAY))
    await card_recurring_merge_service.set_merge(session, ws.id, "confeitaria", PADARIA)

    after = _habits(await detect_card_recurring(session, ws.id, reference_date=TODAY))

    assert "confeitaria" not in after
    merged = after[PADARIA]
    assert merged.occurrence_count == before[PADARIA].occurrence_count + before["confeitaria"].occurrence_count
    assert merged.annual_cost == before[PADARIA].annual_cost + before["confeitaria"].annual_cost
    assert [m.brand for m in merged.merged] == ["confeitaria"]
    assert merged.key == f"{PADARIA}:habit"


@pytest.mark.asyncio
async def test_undoing_the_merge_gives_the_two_habits_back(session):
    ws = await _two_machines(session)
    await card_recurring_merge_service.set_merge(session, ws.id, "confeitaria", PADARIA)
    await card_recurring_merge_service.set_merge(session, ws.id, "confeitaria", None)

    habits = _habits(await detect_card_recurring(session, ws.id, reference_date=TODAY))

    assert {PADARIA, "confeitaria"} <= set(habits)


@pytest.mark.asyncio
async def test_chains_end_at_the_last_habit_and_loops_do_not_hang(session):
    ws = await _two_machines(session)
    await card_recurring_merge_service.set_merge(session, ws.id, "a", "b")
    await card_recurring_merge_service.set_merge(session, ws.id, "b", "c")
    assert await card_recurring_merge_service.merges_for(session, ws.id) == {"a": "c", "b": "c"}
    await card_recurring_merge_service.set_merge(session, ws.id, "c", "a")
    resolved = await card_recurring_merge_service.merges_for(session, ws.id)
    assert set(resolved) <= {"a", "b", "c"}


@pytest.mark.asyncio
async def test_the_merge_route_needs_write_access(client, auth_headers, viewer_auth_headers):
    body = {"brand": "confeitaria", "into_brand": "padaria alfa"}
    assert (await client.put("/api/forecast/card-recurring/merge", json=body, headers=viewer_auth_headers)).status_code == 403
    r = await client.put("/api/forecast/card-recurring/merge", json=body, headers=auth_headers)
    assert r.status_code == 200 and r.json() == body
    r = await client.put("/api/forecast/card-recurring/merge", json={"brand": "confeitaria"}, headers=auth_headers)
    assert r.json() == {"brand": "confeitaria", "into_brand": None}


# --- subscriptions that changed their name (ADR 0205) -------------------------------


async def _renamed_subscription(session):
    """A plan billed 39.90 under one name until September, then under another."""
    user_id, ws, card, _ = await _card_workspace(session)
    for month in (4, 5, 6, 7, 8, 9):
        session.add(_tx(user_id, ws, card, "VIDEOCLUB BR", "39.90", date(2026, month, 10)))
    for month in (10, 11, 12):
        session.add(_tx(user_id, ws, card, "MOVIEHUB PLUS", "39.90", date(2026, month, 10)))
    await session.commit()
    return ws


def _subscriptions(result):
    return [i for i in result.items if i.kind == CardRecurringKindEnum.SUBSCRIPTION]


@pytest.mark.asyncio
async def test_a_renamed_subscription_looks_like_one_stopped_and_one_started(session):
    ws = await _renamed_subscription(session)
    subs = _subscriptions(await detect_card_recurring(session, ws.id, reference_date=TODAY))
    assert len(subs) == 2
    assert sorted(i.is_active for i in subs) == [False, True]


@pytest.mark.asyncio
async def test_a_subscription_folded_into_the_new_name_is_one_active_subscription(session):
    ws = await _renamed_subscription(session)
    before = _subscriptions(await detect_card_recurring(session, ws.id, reference_date=TODAY))
    old = next(i for i in before if not i.is_active)
    new = next(i for i in before if i.is_active)
    await card_recurring_merge_service.set_merge(session, ws.id, old.brand, new.brand, "subscription")

    subs = _subscriptions(await detect_card_recurring(session, ws.id, reference_date=TODAY))

    assert len(subs) == 1
    one = subs[0]
    assert one.is_active
    assert one.brand == new.brand
    assert one.occurrence_count == old.occurrence_count + new.occurrence_count
    assert [m.brand for m in one.merged] == [old.brand]
    assert one.monthly_cost == new.monthly_cost


@pytest.mark.asyncio
async def test_a_habit_merge_and_a_subscription_merge_do_not_mix(session):
    ws = await _renamed_subscription(session)
    await card_recurring_merge_service.set_merge(session, ws.id, "videoclub", "other", "subscription")
    assert await card_recurring_merge_service.merges_for(session, ws.id) == {}
    assert await card_recurring_merge_service.merges_for(session, ws.id, "subscription") == {"videoclub": "other"}
    # Undoing the habit merge of that brand leaves the subscription one alone.
    await card_recurring_merge_service.set_merge(session, ws.id, "videoclub", None)
    assert await card_recurring_merge_service.merges_for(session, ws.id, "subscription") == {"videoclub": "other"}
