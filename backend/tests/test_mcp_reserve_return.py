"""The assistant reads a reserve's gain, or that it is not known (ADR 0202)."""

import uuid
from decimal import Decimal

import pytest
import pytest_asyncio

import mcp_server.tools  # noqa: F401
from app.core.app_clock import app_today
from app.models.asset import Asset
from app.models.asset_value import AssetValue
from app.services.reserve_contribution_service import MEASURED_KEY
from mcp_server.auth import CallContext
from mcp_server.registry import REGISTRY

pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def ctx(test_user, test_workspace) -> CallContext:
    return CallContext(
        user_id=test_user.id, workspace_id=test_workspace.id, conversation_id=uuid.uuid4()
    )


async def _reserve(session, user, workspace, name, contributed, measured):
    asset = Asset(
        id=uuid.uuid4(),
        user_id=user.id,
        workspace_id=workspace.id,
        name=name,
        type="investment",
        currency="BRL",
        valuation_method="manual",
        source="pluggy",
        external_id=f"reserve:acc:{name}:BRL",
        external_metadata={"type": "FIXED_INCOME", "subtype": "RESERVE", MEASURED_KEY: measured},
        contributed_amount=Decimal(contributed),
        position=0,
    )
    session.add(asset)
    await session.flush()
    session.add(
        AssetValue(
            asset_id=asset.id,
            workspace_id=workspace.id,
            amount=Decimal("1000.00"),
            date=app_today(),
            source="pluggy",
        )
    )
    await session.commit()
    return asset


async def test_list_assets_gives_a_reserve_gain_or_says_it_is_unknown(
    session, ctx, test_user, test_workspace
):
    measured = await _reserve(session, test_user, test_workspace, "Casamento", "990.00", True)
    unknown = await _reserve(session, test_user, test_workspace, "Macbook", "300.00", False)

    result = await REGISTRY["list_assets"].handler(session=session, ctx=ctx)
    items = {item["id"]: item for item in result["items"]}

    assert items[str(measured.id)]["gain_loss"] == pytest.approx(10.0)
    assert items[str(measured.id)]["total_invested"] == pytest.approx(990.0)
    assert items[str(measured.id)]["return_unmeasured"] is False
    assert items[str(unknown.id)]["gain_loss"] is None
    assert items[str(unknown.id)]["total_invested"] is None
    assert items[str(unknown.id)]["contributed_amount"] == pytest.approx(300.0)
    assert items[str(unknown.id)]["return_unmeasured"] is True


async def test_the_descriptions_explain_how_a_reserve_is_measured():
    assert "return_unmeasured" in REGISTRY["list_assets"].description
    assert "ADR 0202" in REGISTRY["get_portfolio_monthly_returns"].description
