"""MCP: the category agent's waiting list, with confidence, and accepting from it."""
import uuid
from datetime import date
from decimal import Decimal
from unittest.mock import patch

import pytest
import pytest_asyncio
from sqlalchemy import select

import mcp_server.tools  # noqa: F401
from app.models.category import Category
from app.models.category_suggestion import CategoryFallbackSettings, CategorySuggestion
from app.models.transaction import Transaction
from app.services.module_service import ModuleId
from mcp_server.auth import CallContext
from mcp_server.registry import REGISTRY
from mcp_server.tool_modules import TOOL_MODULES

pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def ctx(test_user, test_workspace) -> CallContext:
    return CallContext(user_id=test_user.id, workspace_id=test_workspace.id, conversation_id=uuid.uuid4())


@pytest_asyncio.fixture
async def external(test_user, test_workspace) -> CallContext:
    return CallContext(user_id=test_user.id, workspace_id=test_workspace.id, external=True, role="owner")


@pytest_asyncio.fixture
async def waiting(session, test_user, test_workspace, test_account):
    transport = Category(user_id=test_user.id, workspace_id=test_workspace.id, name="Transporte")
    session.add(transport)
    await session.flush()
    rows = []
    for description, confidence in (("UBER 1", 95), ("UBER 2", 60), ("UBER 3", None)):
        tx = Transaction(
            user_id=test_user.id, workspace_id=test_workspace.id, account_id=test_account.id,
            description=description, amount=Decimal("12.50"), currency="BRL",
            date=date(2026, 12, 1), effective_date=date(2026, 12, 1), type="debit", source="manual",
        )
        session.add(tx)
        await session.flush()
        session.add(CategorySuggestion(
            workspace_id=test_workspace.id, transaction_id=tx.id, category_id=transport.id,
            status="pending", confidence=confidence,
        ))
        rows.append(tx)
    await session.commit()
    return rows, transport


async def test_registered_and_gated_by_the_rules_module():
    assert not REGISTRY["list_category_suggestions"].is_proposal
    assert REGISTRY["propose_accept_category_suggestions"].is_proposal
    for name in ("list_category_suggestions", "propose_accept_category_suggestions"):
        assert TOOL_MODULES[name] == ModuleId.RULES


async def test_list_shows_confidence_settings_and_filters(session, ctx, test_workspace, waiting):
    session.add(CategoryFallbackSettings(
        workspace_id=test_workspace.id, agent_id=uuid.uuid4(), mode="apply", min_confidence=70,
    ))
    await session.commit()
    handler = REGISTRY["list_category_suggestions"].handler

    everything = await handler(session=session, ctx=ctx)
    assert everything["available"] is True and everything["agent_set"] is True
    assert everything["total"] == 3
    assert everything["settings"]["mode"] == "apply" and everything["settings"]["min_confidence"] == 70
    assert {i["confidence"] for i in everything["items"]} == {95, 60, None}
    assert everything["items"][0]["category_name"] == "Transporte"

    sure = await handler(session=session, ctx=ctx, min_confidence=80)
    assert [i["confidence"] for i in sure["items"]] == [95]


async def test_list_without_the_agents_module(session, ctx):
    with patch("app.services.category_fallback_service.available", return_value=False):
        assert await REGISTRY["list_category_suggestions"].handler(session=session, ctx=ctx) == {
            "available": False, "items": [], "total": 0,
        }
        refused = await REGISTRY["propose_accept_category_suggestions"].handler(
            session=session, ctx=ctx, min_confidence=0
        )
    assert "error" in refused


async def test_accept_previews_then_files_the_sure_ones(session, ctx, external, waiting):
    rows, transport = waiting
    row_ids, transport_id = [r.id for r in rows], transport.id
    handler = REGISTRY["propose_accept_category_suggestions"].handler

    assert "error" in await handler(session=session, ctx=ctx)
    preview = await handler(session=session, ctx=ctx, min_confidence=80)
    assert preview["kind"] == "accept_category_suggestions" and preview["affected_count"] == 1
    assert preview["affected"][0]["confidence"] == 95
    await session.refresh(rows[0])
    assert rows[0].category_id is None

    stray = str(uuid.uuid4())
    named = await handler(session=session, ctx=ctx, transaction_ids=[str(rows[1].id), stray])
    assert named["skipped_ids"] == [stray]

    applied = await handler(session=session, ctx=external, apply=True, min_confidence=80)
    assert applied["applied"] is True and applied["changed"] == 1
    session.expire_all()
    filed = {
        t.description: t.category_id
        for t in (await session.execute(select(Transaction).where(Transaction.id.in_(row_ids)))).scalars()
    }
    assert filed == {"UBER 1": transport_id, "UBER 2": None, "UBER 3": None}

    assert "error" in await handler(session=session, ctx=ctx, min_confidence=80)
