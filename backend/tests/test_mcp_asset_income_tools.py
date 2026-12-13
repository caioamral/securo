"""MCP read tool of what the holdings paid out (ADR 0138)."""
import uuid
from datetime import date
from decimal import Decimal

import pytest

import mcp_server.tools  # noqa: F401
from app.models.account import Account
from app.models.asset import Asset
from app.models.transaction import Transaction
from app.services import asset_income_service
from app.services.module_service import ModuleId
from mcp_server.auth import CallContext
from mcp_server.registry import REGISTRY
from mcp_server.tool_modules import TOOL_MODULES

pytestmark = pytest.mark.asyncio


def _ctx(test_user, test_workspace) -> CallContext:
    return CallContext(
        user_id=test_user.id, workspace_id=test_workspace.id, conversation_id=uuid.uuid4(),
        external=False, role="owner",
    )


async def test_registered_as_an_assets_read():
    assert not REGISTRY["list_asset_incomes"].is_proposal
    assert TOOL_MODULES["list_asset_incomes"] == ModuleId.ASSETS


async def test_lists_what_the_service_reads(session, test_user, test_workspace):
    account = Account(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, name="BTG",
        type="checking", balance=Decimal("0"), currency="BRL",
    )
    asset = Asset(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, name="PETR4", ticker="PETR4",
        type="stock", currency="BRL", valuation_method="manual", position=0,
    )
    rows = [
        Transaction(
            id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, account_id=account.id,
            description=f"JUROS S/ CAPITAL - PETROBRAS PN N2 - PETR4 #{n}", amount=Decimal(amount),
            amount_primary=Decimal(amount), currency="BRL", date=when, effective_date=when,
            type="credit", source="sync", status="posted",
        )
        for n, (amount, when) in enumerate([("11.56", date(2026, 9, 21)), ("22.25", date(2026, 11, 23))])
    ]
    session.add_all([account, asset, *rows])
    await session.commit()
    await asset_income_service.match(session, test_workspace.id)
    await session.commit()

    handler = REGISTRY["list_asset_incomes"].handler
    ctx = _ctx(test_user, test_workspace)
    result = await handler(session=session, ctx=ctx, start_date="2026-01-01", end_date="2026-12-31")
    assert [(item["kind"], item["amount"]) for item in result["items"]] == [("jcp", "22.25"), ("jcp", "11.56")]
    assert result["total"] == "33.81"
    assert result["by_asset"][0]["ticker"] == "PETR4"
    assert result["has_more"] is False

    limited = await handler(session=session, ctx=ctx, start_date="2026-01-01", end_date="2026-12-31", limit=1)
    assert len(limited["items"]) == 1 and limited["has_more"] is True

    assert "error" in await handler(session=session, ctx=ctx, start_date="2026-12-01", end_date="2026-01-01")
    assert "error" in await handler(session=session, ctx=ctx, asset_id="not-a-uuid")
