"""The month close and the opened budget category, read through MCP, carry
the subscriptions found on the cards with their `key`."""
import uuid

import pytest

import mcp_server.tools  # noqa: F401
from app.models.workspace import WorkspaceMember
from mcp_server.auth import CallContext
from mcp_server.registry import REGISTRY
from tests.test_card_subscriptions_planning import _streaming


async def _ctx(session, user_id, ws) -> CallContext:
    session.add(WorkspaceMember(id=uuid.uuid4(), workspace_id=ws.id, user_id=user_id, role="owner"))
    await session.commit()
    return CallContext(user_id=user_id, workspace_id=ws.id, conversation_id=uuid.uuid4())


@pytest.mark.asyncio
async def test_month_close_tool_lists_a_card_subscription_that_got_dearer(session):
    user_id, ws, _, _ = await _streaming(session)
    ctx = await _ctx(session, user_id, ws)

    out = await REGISTRY["get_month_close"].handler(session=session, ctx=ctx, month="2026-10-01")

    [change] = out["price_changes"]
    assert change["recurring_id"] is None and change["key"]
    assert change["direction"] == "up"


@pytest.mark.asyncio
async def test_category_detail_tool_expects_a_card_subscription(session):
    user_id, ws, fun, _ = await _streaming(session)
    ctx = await _ctx(session, user_id, ws)

    out = await REGISTRY["get_budget_category_detail"].handler(
        session=session, ctx=ctx, category_id=str(fun.id), month="2026-10-01"
    )

    [expected] = out["expected"]
    assert expected["key"] and expected["status"] == "done"
