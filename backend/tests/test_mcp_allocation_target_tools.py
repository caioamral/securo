"""MCP: the target allocation set by proposal and read with the allocation (ADR 0135)."""
import uuid
from datetime import date
from decimal import Decimal

import pytest

import mcp_server.tools  # noqa: F401
from app.models.asset import Asset
from app.models.asset_value import AssetValue
from app.services import allocation_target_service
from app.services.module_service import ModuleId
from mcp_server.auth import CallContext
from mcp_server.registry import REGISTRY
from mcp_server.tool_modules import TOOL_MODULES

pytestmark = pytest.mark.asyncio


def _ctx(test_user, test_workspace, *, external=False) -> CallContext:
    return CallContext(
        user_id=test_user.id, workspace_id=test_workspace.id, conversation_id=uuid.uuid4(),
        external=external, role="owner",
    )


async def _holding(session, test_user, test_workspace, name: str, value: str) -> None:
    asset = Asset(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, name=name,
        type="investment", currency=test_workspace.default_currency, valuation_method="manual", position=0,
    )
    asset.values = [
        AssetValue(asset_id=asset.id, workspace_id=test_workspace.id, amount=Decimal(value),
                   date=date(2026, 1, 1), source="manual")
    ]
    session.add(asset)
    await session.commit()


async def test_registered():
    assert REGISTRY["propose_set_allocation_targets"].is_proposal
    assert TOOL_MODULES["propose_set_allocation_targets"] == ModuleId.ASSETS


async def test_preview_then_apply_then_read(session, test_user, test_workspace):
    await _holding(session, test_user, test_workspace, "Tesouro Selic 2029", "8000")
    await _holding(session, test_user, test_workspace, "BBAS3", "2000")
    propose = REGISTRY["propose_set_allocation_targets"].handler
    targets = [{"asset_class": "rf_pos", "target_pct": 50}, {"asset_class": "stocks_br", "target_pct": 50}]

    preview = await propose(session=session, ctx=_ctx(test_user, test_workspace), targets=targets)
    assert preview["kind"] == "set_allocation_targets" and "applied" not in preview
    assert preview["out_of_plan_count"] == 2
    assert await allocation_target_service.get_targets(session, test_workspace.id) == []

    applied = await propose(session=session, ctx=_ctx(test_user, test_workspace, external=True), targets=targets, apply=True)
    assert applied["applied"] is True

    read = await REGISTRY["get_portfolio_allocation"].handler(session=session, ctx=_ctx(test_user, test_workspace))
    rows = {r["asset_class"]: r for r in read["plan"]["rows"]}
    assert rows["rf_pos"]["deviation_pp"] == 30.0
    assert float(rows["stocks_br"]["deviation_value"]) == -3000.0


async def test_refused(session, test_user, test_workspace):
    propose = REGISTRY["propose_set_allocation_targets"].handler
    result = await propose(
        session=session, ctx=_ctx(test_user, test_workspace),
        targets=[{"asset_class": "rf_pos", "target_pct": 60}],
    )
    assert "add up to 100" in result["error"]
    read = await REGISTRY["get_portfolio_allocation"].handler(session=session, ctx=_ctx(test_user, test_workspace))
    assert read["plan"] is None
