"""The assistant joins card habits (ADR 0203): proposed, then applied only with `apply`."""
from datetime import date

import pytest

import mcp_server.tools  # noqa: F401
from mcp_server.auth import CallContext
from mcp_server.registry import REGISTRY
from tests.test_card_recurring_merge import PADARIA, _two_machines
from app.services import card_recurring_service


def _ctx(test_user, test_workspace, **extra):
    return CallContext(user_id=test_user.id, workspace_id=test_workspace.id, external=True, **extra)


@pytest.mark.asyncio
async def test_two_habits_are_proposed_then_joined_only_with_apply(session, test_user, test_workspace, monkeypatch):
    ws = await _two_machines(session)
    monkeypatch.setattr("app.services.card_recurring_service.app_today", lambda: date(2026, 12, 15))
    ctx = CallContext(user_id=test_user.id, workspace_id=ws.id, external=True)
    propose = REGISTRY["propose_merge_card_habits"].handler
    assert REGISTRY["propose_merge_card_habits"].is_proposal

    preview = await propose(session=session, ctx=ctx, habit="confeitaria", into=PADARIA)
    assert preview["kind"] == "merge_card_habits"
    assert preview["habit"]["brand"] == "confeitaria" and preview["into"]["brand"] == PADARIA
    assert "applied" not in preview

    habits = [i for i in (await card_recurring_service.detect_card_recurring(session, ws.id)).items if i.kind.value == "habit"]
    assert {h.brand for h in habits} >= {"confeitaria", PADARIA}  # a preview writes nothing
    assert preview["result"]["occurrence_count"] == sum(h.occurrence_count for h in habits if h.brand in {"confeitaria", PADARIA})

    done = await propose(session=session, ctx=ctx, habit="confeitaria:habit", into=f"{PADARIA}:habit", apply=True)
    assert done["applied"] is True
    read = await REGISTRY["get_card_recurring"].handler(session=session, ctx=ctx)
    joined = next(i for i in read["items"] if i["brand"] == PADARIA)
    assert [m["brand"] for m in joined["merged"]] == ["confeitaria"]
    assert all(i["brand"] != "confeitaria" for i in read["items"] if i["kind"] == "habit")

    undone = await propose(session=session, ctx=ctx, habit=PADARIA, into=None, apply=True)
    assert undone["applied"] is True and undone["undo"] is True
    read = await REGISTRY["get_card_recurring"].handler(session=session, ctx=ctx)
    assert {i["brand"] for i in read["items"] if i["kind"] == "habit"} >= {"confeitaria", PADARIA}


@pytest.mark.asyncio
async def test_what_cannot_be_joined_is_refused(session, test_user, test_workspace, monkeypatch):
    ws = await _two_machines(session)
    ctx = CallContext(user_id=test_user.id, workspace_id=ws.id, external=True)
    propose = REGISTRY["propose_merge_card_habits"].handler
    assert "error" in await propose(session=session, ctx=ctx, habit="nobody", into=PADARIA)
    assert "error" in await propose(session=session, ctx=ctx, habit=PADARIA, into="nobody")
    assert "error" in await propose(session=session, ctx=ctx, habit=PADARIA, into=PADARIA)
    assert "error" in await propose(session=session, ctx=ctx, habit=PADARIA, into=None)  # nothing to undo
    viewer = CallContext(user_id=test_user.id, workspace_id=ws.id, external=True, role="viewer")
    refused = await propose(session=session, ctx=viewer, habit="confeitaria", into=PADARIA, apply=True)
    assert "applied" not in refused


@pytest.mark.asyncio
async def test_a_renamed_subscription_is_proposed_then_joined_only_with_apply(session, test_user, test_workspace, monkeypatch):
    from tests.test_card_recurring_merge import _renamed_subscription

    ws = await _renamed_subscription(session)
    monkeypatch.setattr("app.services.card_recurring_service.app_today", lambda: date(2026, 12, 15))
    ctx = CallContext(user_id=test_user.id, workspace_id=ws.id, external=True)
    propose = REGISTRY["propose_merge_card_subscriptions"].handler
    assert REGISTRY["propose_merge_card_subscriptions"].is_proposal

    preview = await propose(session=session, ctx=ctx, subscription="videoclub", into="moviehub")
    assert preview["kind"] == "merge_card_subscriptions"
    assert preview["subscription"]["active"] is False and preview["into"]["active"] is True
    assert preview["result"]["occurrence_count"] == 9 and "applied" not in preview
    assert "warning" not in preview

    done = await propose(session=session, ctx=ctx, subscription="videoclub:monthly", into="moviehub", apply=True)
    assert done["applied"] is True
    read = await REGISTRY["get_card_recurring"].handler(session=session, ctx=ctx)
    subs = [i for i in read["items"] if i["kind"] == "subscription"]
    assert len(subs) == 1 and [m["brand"] for m in subs[0]["merged"]] == ["videoclub"]

    undone = await propose(session=session, ctx=ctx, subscription="moviehub", into=None, apply=True)
    assert undone["applied"] is True
    read = await REGISTRY["get_card_recurring"].handler(session=session, ctx=ctx)
    assert len([i for i in read["items"] if i["kind"] == "subscription"]) == 2


@pytest.mark.asyncio
async def test_subscription_merges_are_refused_for_what_cannot_be_joined(session, test_user, test_workspace, monkeypatch):
    from tests.test_card_recurring_merge import _renamed_subscription

    ws = await _renamed_subscription(session)
    monkeypatch.setattr("app.services.card_recurring_service.app_today", lambda: date(2026, 12, 15))
    ctx = CallContext(user_id=test_user.id, workspace_id=ws.id, external=True)
    propose = REGISTRY["propose_merge_card_subscriptions"].handler
    assert "error" in await propose(session=session, ctx=ctx, subscription="nobody", into="moviehub")
    assert "error" in await propose(session=session, ctx=ctx, subscription="videoclub", into="videoclub")
    assert "error" in await propose(session=session, ctx=ctx, subscription="videoclub", into=None)
    viewer = CallContext(user_id=test_user.id, workspace_id=ws.id, external=True, role="viewer")
    refused = await propose(session=session, ctx=viewer, subscription="videoclub", into="moviehub", apply=True)
    assert "applied" not in refused


@pytest.mark.asyncio
async def test_what_the_person_marked_not_this_is_read_as_hidden(session, test_user, test_workspace, monkeypatch):
    from app.services import card_recurring_hidden_service

    ws = await _two_machines(session)
    monkeypatch.setattr("app.services.card_recurring_service.app_today", lambda: date(2026, 12, 15))
    ctx = CallContext(user_id=test_user.id, workspace_id=ws.id, external=True)
    await card_recurring_hidden_service.set_hidden(session, ws.id, [f"{PADARIA}:habit"], True)

    read = await REGISTRY["get_card_recurring"].handler(session=session, ctx=ctx)

    assert {i["key"] for i in read["items"] if i["hidden"]} == {f"{PADARIA}:habit"}
    assert "hidden" in REGISTRY["get_card_recurring"].description
