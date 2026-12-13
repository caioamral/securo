"""MCP read tools of the portfolio's Analysis tab (ADR 0133)."""
import uuid
from datetime import date
from decimal import Decimal

import pytest

import mcp_server.tools  # noqa: F401
from app.models.asset import Asset
from app.models.asset_value import AssetValue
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


async def test_registered_as_assets_reads():
    for name in ("get_portfolio_allocation", "get_portfolio_monthly_returns"):
        assert not REGISTRY[name].is_proposal
        assert TOOL_MODULES[name] == ModuleId.ASSETS


async def test_allocation_matches_the_service(session, test_user, test_workspace):
    asset = Asset(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, name="Tesouro Selic 2029",
        type="investment", currency=test_workspace.default_currency, valuation_method="manual", position=0,
    )
    asset.values = [
        AssetValue(asset_id=asset.id, workspace_id=test_workspace.id, amount=Decimal("1200"),
                   date=date(2026, 1, 1), source="manual")
    ]
    session.add(asset)
    await session.commit()
    result = await REGISTRY["get_portfolio_allocation"].handler(session=session, ctx=_ctx(test_user, test_workspace))
    (slice_,) = result["portfolio"]["by_class"]
    assert slice_["key"] == "rf_pos"
    assert float(slice_["value"]) == 1200.0
    assert slice_["share"] == 100.0


async def test_monthly_returns_takes_12_or_24(session, test_user, test_workspace):
    handler = REGISTRY["get_portfolio_monthly_returns"].handler
    result = await handler(session=session, ctx=_ctx(test_user, test_workspace), months=24)
    assert result["months"] == 24 and result["items"] == []
    refused = await handler(session=session, ctx=_ctx(test_user, test_workspace), months=3)
    assert "12 or 24" in refused["error"]
